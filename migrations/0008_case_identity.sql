-- a case is one failed attempt of one shipment: (tenant, awb, attempt_no). a later failed attempt
-- of the same awb is a new case instead of overwriting the old one.
ALTER TABLE cases DROP CONSTRAINT cases_tenant_id_awb_key;
ALTER TABLE cases ADD CONSTRAINT cases_tenant_awb_attempt_key UNIQUE (tenant_id, awb, attempt_no);
ALTER TABLE cases ADD COLUMN brand text, ADD COLUMN language text;
