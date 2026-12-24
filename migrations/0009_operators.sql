-- operator accounts and sessions for the console. email + password (argon2id), one tenant per operator.
CREATE TABLE operators (
    id            bigserial PRIMARY KEY,
    tenant_id     bigint NOT NULL REFERENCES tenants(id),
    email         text NOT NULL,
    password_hash text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    disabled_at   timestamptz
);
CREATE UNIQUE INDEX operators_email ON operators (lower(email));

-- the cookie holds a random token; only its sha256 is stored, so a leaked table is not a set of sessions.
CREATE TABLE operator_sessions (
    token_hash  text PRIMARY KEY,
    operator_id bigint NOT NULL REFERENCES operators(id),
    tenant_id   bigint NOT NULL REFERENCES tenants(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL
);
CREATE TABLE login_attempts (
    id bigserial PRIMARY KEY,
    email_hash text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    ok boolean NOT NULL
);
CREATE INDEX login_attempts_recent ON login_attempts (email_hash, at);
