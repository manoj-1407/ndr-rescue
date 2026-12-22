-- the release door and stop. see docs/design.md section 7.
ALTER TABLE cases ADD COLUMN opted_out_at timestamptz;
UPDATE cases SET opted_out_at = updated_at WHERE opted_out;

-- initiated sends (first contact, reminder, operator message). no text here, the rendered text is a
-- messages row once the channel has accepted it.
CREATE TABLE outbound_messages (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             bigint NOT NULL REFERENCES tenants(id),
    case_id               uuid NOT NULL,
    kind                  text NOT NULL CHECK (kind IN ('first_contact','reminder','operator')),
    reply_key             text NOT NULL,
    status                text NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued','dispatching','accepted','released','withheld','failed','cancelled')),
    attempts              int  NOT NULL DEFAULT 0,
    last_error_code       text,
    queued_at             timestamptz NOT NULL DEFAULT clock_timestamp(),
    dispatch_started_at   timestamptz,
    accepted_at           timestamptz,
    released_at           timestamptz,
    failed_at             timestamptz,
    cancelled_at          timestamptz,
    UNIQUE (id, tenant_id),
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id)
);
CREATE INDEX outbound_case ON outbound_messages (case_id, status);

ALTER TABLE messages ADD COLUMN outbound_message_id uuid;
ALTER TABLE messages ADD FOREIGN KEY (outbound_message_id, tenant_id) REFERENCES outbound_messages (id, tenant_id);
-- inbound messages are never "released" or "withheld"
ALTER TABLE messages ADD CONSTRAINT release_is_outbound_only
    CHECK (direction = 'outbound' OR (released_at IS NULL AND withheld_at IS NULL));
-- at most one opt-out acknowledgement per conversation, however often the customer says stop
CREATE UNIQUE INDEX one_opt_out_ack ON messages (conversation_id) WHERE reply_key = 'opt_out_ack';
