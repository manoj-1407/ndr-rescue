-- tenant isolation at the database level. every child row must belong to the same tenant as the
-- case it points at, so a bug or a leaked id cannot attach one tenant's rows to another's case.

ALTER TABLE cases ADD CONSTRAINT cases_id_tenant_unique UNIQUE (id, tenant_id);
ALTER TABLE intents ADD CONSTRAINT intents_id_tenant_unique UNIQUE (id, tenant_id);

-- case_contact had no tenant column
ALTER TABLE case_contact ADD COLUMN tenant_id bigint;
UPDATE case_contact cc SET tenant_id = c.tenant_id FROM cases c WHERE c.id = cc.case_id;
ALTER TABLE case_contact ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE case_contact DROP CONSTRAINT case_contact_case_id_fkey;
ALTER TABLE case_contact ADD CONSTRAINT case_contact_case_tenant_fk
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id) ON DELETE CASCADE;

ALTER TABLE events DROP CONSTRAINT events_case_id_fkey;
ALTER TABLE events ADD CONSTRAINT events_case_tenant_fk
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id);

ALTER TABLE intents DROP CONSTRAINT intents_case_id_fkey;
ALTER TABLE intents ADD CONSTRAINT intents_case_tenant_fk
    FOREIGN KEY (case_id, tenant_id) REFERENCES cases (id, tenant_id);

-- an intent may only supersede an intent of the same tenant
ALTER TABLE intents DROP CONSTRAINT intents_supersedes_fkey;
ALTER TABLE intents ADD CONSTRAINT intents_supersedes_tenant_fk
    FOREIGN KEY (supersedes, tenant_id) REFERENCES intents (id, tenant_id);
