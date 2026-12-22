-- durable jobs. a row is claimed with a lease; a worker that dies simply lets the lease run out.
-- payloads hold references only (ids), validated in app/jobs.py, never customer data.
CREATE TABLE jobs (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        bigint NOT NULL REFERENCES tenants(id),
    case_id          uuid,
    kind             text NOT NULL,
    payload          jsonb NOT NULL DEFAULT '{}',
    dedupe_key       text NOT NULL,
    status           text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','dead')),
    attempts         int  NOT NULL DEFAULT 0,
    max_attempts     int  NOT NULL CHECK (max_attempts >= 1),
    available_at     timestamptz NOT NULL DEFAULT now(),
    lease_token      uuid,
    lease_expires_at timestamptz,
    locked_by        text,
    last_error_code  text,                      -- a short code, never a message
    created_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz,
    UNIQUE (tenant_id, dedupe_key),
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id),
    CHECK ((status = 'running') = (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL))
);
CREATE INDEX jobs_runnable ON jobs (available_at) WHERE status = 'queued';
CREATE INDEX jobs_leases ON jobs (lease_expires_at) WHERE status = 'running';
CREATE INDEX jobs_dead ON jobs (tenant_id, finished_at) WHERE status = 'dead';
