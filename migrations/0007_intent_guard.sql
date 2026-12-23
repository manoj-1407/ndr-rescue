-- write intents are immutable where it matters, enforced by the database. a retry must be byte
-- identical to the first attempt (the id is the idempotency key), so nothing that defines the write
-- may change, and the lifecycle may only move along its legal edges.

ALTER TABLE intents DROP CONSTRAINT intents_status_check;
ALTER TABLE intents ADD CONSTRAINT intents_status_check CHECK (status IN (
    'pending','sent','unknown','confirmed','failed','superseded','cancelled','needs_review'));

ALTER TABLE intents
    ADD COLUMN reconcile_attempts int NOT NULL DEFAULT 0 CHECK (reconcile_attempts >= 0),
    ADD COLUMN write_ack_at       timestamptz,     -- the tms said it accepted the write (never proof on its own)
    ADD COLUMN confirmed_via      text CHECK (confirmed_via IN ('readback','operator')),
    ADD COLUMN review_reason      text,
    ADD CONSTRAINT confirmed_has_a_source CHECK ((status = 'confirmed') = (confirmed_via IS NOT NULL)),
    ADD CONSTRAINT review_has_a_reason CHECK ((status = 'needs_review') OR review_reason IS NULL OR status IN ('confirmed','failed'));

-- backfill: rows confirmed before this migration came from a read-back by the old contract
UPDATE intents SET confirmed_via = 'readback' WHERE status = 'confirmed';

CREATE FUNCTION intents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    closed text[] := ARRAY['confirmed','failed','superseded','cancelled'];
BEGIN
    IF TG_OP IN ('DELETE','TRUNCATE') THEN
        RAISE EXCEPTION 'intents are never deleted';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NEW.attempts <> 0 OR NEW.sent_at IS NOT NULL OR NEW.closed_at IS NOT NULL
           OR NEW.reconcile_attempts <> 0 OR NEW.write_ack_at IS NOT NULL THEN
            RAISE EXCEPTION 'an intent starts pending and untouched';
        END IF;
        RETURN NEW;
    END IF;

    -- identity and definition of the write
    IF NEW.id <> OLD.id OR NEW.tenant_id <> OLD.tenant_id OR NEW.case_id <> OLD.case_id
       OR NEW.kind <> OLD.kind OR NEW.supersedes IS DISTINCT FROM OLD.supersedes OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'intent identity is immutable';
    END IF;

    -- payload: frozen, except that a finished intent may be redacted (personal data purge)
    IF NEW.payload IS DISTINCT FROM OLD.payload THEN
        IF NOT (OLD.status = ANY(closed) AND NEW.status = OLD.status AND NEW.payload = '{"redacted": true}'::jsonb) THEN
            RAISE EXCEPTION 'intent payload is immutable';
        END IF;
    END IF;

    -- lifecycle edges
    IF NEW.status <> OLD.status THEN
        IF NOT (
               (OLD.status = 'pending'      AND NEW.status IN ('sent','superseded','cancelled'))
            OR (OLD.status = 'sent'         AND NEW.status IN ('confirmed','failed','unknown'))
            OR (OLD.status = 'unknown'      AND NEW.status IN ('confirmed','failed','sent','needs_review'))
            OR (OLD.status = 'needs_review' AND NEW.status IN ('confirmed','failed'))
        ) THEN
            RAISE EXCEPTION 'illegal intent move % -> %', OLD.status, NEW.status;
        END IF;
    END IF;

    -- timestamps and counters only move forward, once
    IF OLD.sent_at IS NOT NULL AND NEW.sent_at IS DISTINCT FROM OLD.sent_at THEN
        RAISE EXCEPTION 'sent_at is set once';
    END IF;
    IF OLD.sent_at IS NULL AND NEW.sent_at IS NOT NULL AND NEW.status <> 'sent' THEN
        RAISE EXCEPTION 'sent_at is set by the first send';
    END IF;
    IF OLD.closed_at IS NOT NULL AND NEW.closed_at IS DISTINCT FROM OLD.closed_at THEN
        RAISE EXCEPTION 'closed_at is set once';
    END IF;
    IF (NEW.closed_at IS NOT NULL) <> (NEW.status = ANY(closed)) THEN
        RAISE EXCEPTION 'closed_at is set exactly when the intent is closed';
    END IF;
    IF OLD.write_ack_at IS NOT NULL AND NEW.write_ack_at IS DISTINCT FROM OLD.write_ack_at THEN
        RAISE EXCEPTION 'write_ack_at is set once';
    END IF;
    IF NEW.attempts < OLD.attempts OR NEW.attempts > OLD.attempts + 1
       OR (NEW.attempts = OLD.attempts + 1 AND NOT (NEW.status = 'sent' AND OLD.status <> 'sent')) THEN
        RAISE EXCEPTION 'attempts count sends';
    END IF;
    IF NEW.reconcile_attempts < OLD.reconcile_attempts OR NEW.reconcile_attempts > OLD.reconcile_attempts + 1 THEN
        RAISE EXCEPTION 'reconcile_attempts only counts up';
    END IF;
    IF OLD.confirmed_via IS NOT NULL AND NEW.confirmed_via IS DISTINCT FROM OLD.confirmed_via THEN
        RAISE EXCEPTION 'confirmed_via is set once';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER intents_guard_row BEFORE INSERT OR UPDATE OR DELETE ON intents
    FOR EACH ROW EXECUTE FUNCTION intents_guard();
CREATE TRIGGER intents_no_truncate BEFORE TRUNCATE ON intents
    FOR EACH STATEMENT EXECUTE FUNCTION intents_guard();
