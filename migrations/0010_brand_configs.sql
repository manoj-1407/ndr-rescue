-- G2: per-brand configuration (tone, allowed actions, supported languages), scoped per tenant.
CREATE TABLE brand_configs (
    tenant_id       bigint NOT NULL REFERENCES tenants(id),
    brand           text   NOT NULL,
    tone            text   NOT NULL DEFAULT 'friendly' CHECK (tone IN ('friendly', 'formal', 'concise')),
    allowed_actions text[] NOT NULL DEFAULT ARRAY['reattempt', 'address_update', 'prepaid', 'rto'],
    languages       text[] NOT NULL DEFAULT ARRAY['en', 'hinglish', 'hi', 'ta'],
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, brand)
);
