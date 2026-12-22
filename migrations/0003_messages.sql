-- conversations and messages. raw customer text lives here and nowhere else, so it can be purged.
-- the audit log (events) refers to messages by id and never holds the words.

CREATE TABLE conversations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- the evaluator's conversation_id
    tenant_id   bigint NOT NULL REFERENCES tenants(id),
    case_id     uuid NOT NULL,
    channel     text NOT NULL CHECK (channel IN ('web_chat','eval')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, tenant_id),
    -- one conversation per case in the pilot
    UNIQUE (case_id),
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id)
);

CREATE TABLE messages (
    id               bigserial PRIMARY KEY,
    tenant_id        bigint NOT NULL REFERENCES tenants(id),
    conversation_id  uuid NOT NULL,
    seq              int  NOT NULL,
    direction        text NOT NULL CHECK (direction IN ('inbound','outbound')),
    author           text NOT NULL CHECK (author IN ('customer','agent','operator')),
    text             text,                    -- null once purged
    text_purged_at   timestamptz,
    language         text,
    reply_key        text,
    released_at      timestamptz,             -- outbound only: when the customer could first see it
    withheld_at      timestamptz,             -- outbound only: created, never shown (opt-out)
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, seq),
    UNIQUE (id, tenant_id),
    FOREIGN KEY (conversation_id, tenant_id) REFERENCES conversations (id, tenant_id),
    CHECK ((text IS NULL) = (text_purged_at IS NOT NULL)),
    CHECK (released_at IS NULL OR withheld_at IS NULL),
    CHECK ((direction = 'inbound' AND author = 'customer')
        OR (direction = 'outbound' AND author IN ('agent','operator')))
);

ALTER TABLE cases ADD COLUMN pii_purged_at timestamptz;
