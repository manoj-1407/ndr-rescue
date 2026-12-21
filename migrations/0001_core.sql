-- core internal state. nothing here mirrors a tms schema; tms fields arrive later via the adapter.

CREATE TABLE tenants (
    id           bigserial PRIMARY KEY,
    -- the tms api key identifies the tenant (evaluators bring their own). only its hash is stored
    -- here; where the raw key lives is decided with the tms adapter.
    key_hash     text NOT NULL UNIQUE,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE cases (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           bigint NOT NULL REFERENCES tenants(id),
    awb                 text NOT NULL,
    ndr_id              text,
    reason_code         text NOT NULL,
    payment_mode        text NOT NULL,
    attempt_no          int  NOT NULL,
    state               text NOT NULL DEFAULT 'detected' CHECK (state IN (
        'detected','contacted','reminded','collecting','confirming','write_pending',
        'uncertain','resolved','rto_confirmed','escalated','closed','opted_out')),
    opted_out           boolean NOT NULL DEFAULT false,
    clarify_count       int NOT NULL DEFAULT 0,
    pincode_rejections  int NOT NULL DEFAULT 0,
    reminder_count      int NOT NULL DEFAULT 0,
    -- the action we restated and are waiting for a yes on: {"kind": ..., "data": {...}}
    proposal            jsonb,
    last_outbound_at    timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, awb)
);
CREATE INDEX cases_tenant_state ON cases (tenant_id, state);

-- raw contact data lives apart from the case so it can be locked down separately.
CREATE TABLE case_contact (
    case_id   uuid PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    name      text,
    phone     text,
    line1     text,
    city      text,
    pincode   text
);

-- append-only. three kinds of fact stay separate: what the customer said and the model read
-- (customer_message, interpretation), what policy decided (decision, state_change), and what
-- the tms confirmed (tms_*). actor says who produced the row.
CREATE TABLE events (
    id         bigserial PRIMARY KEY,
    case_id    uuid NOT NULL REFERENCES cases(id),
    tenant_id  bigint NOT NULL REFERENCES tenants(id),
    at         timestamptz NOT NULL DEFAULT clock_timestamp(),
    kind       text NOT NULL,
    actor      text NOT NULL CHECK (actor IN ('customer','model','policy','agent','tms','operator','system')),
    data       jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX events_case ON events (case_id, id);

CREATE FUNCTION events_are_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'events is append-only';
END $$;
CREATE TRIGGER events_no_update_delete BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_are_append_only();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION events_are_append_only();

-- one row per intended tms write. the id is created once and reused as the tms idempotency key,
-- never regenerated on retry.
CREATE TABLE intents (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id     uuid NOT NULL REFERENCES cases(id),
    tenant_id   bigint NOT NULL REFERENCES tenants(id),
    kind        text NOT NULL CHECK (kind IN ('reschedule','address_update','prepaid','rto')),
    payload     jsonb NOT NULL,
    status      text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending','sent','unknown','confirmed','failed','superseded','cancelled')),
    supersedes  uuid REFERENCES intents(id),
    attempts    int NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    sent_at     timestamptz,
    closed_at   timestamptz
);
-- at most one open write per case. stricter than one per kind on purpose: two writes for the same
-- awb must never race each other at the courier.
CREATE UNIQUE INDEX one_open_intent_per_case ON intents (case_id)
    WHERE status IN ('pending','sent','unknown');
CREATE INDEX intents_pending ON intents (created_at) WHERE status = 'pending';
