-- tenant credentials, encrypted. see app/crypto.py. the plaintext is never stored; key_hash stays
-- as the lookup handle and the ciphertext is the only way to get the key back.
ALTER TABLE tenants
    ADD COLUMN credential_ciphertext bytea,
    ADD COLUMN credential_key_id     text,
    ADD COLUMN credential_stored_at  timestamptz,
    ADD COLUMN credential_used_at    timestamptz,
    ADD CONSTRAINT credential_all_or_nothing CHECK (
        (credential_ciphertext IS NULL) = (credential_key_id IS NULL)
        AND (credential_ciphertext IS NULL) = (credential_stored_at IS NULL));
