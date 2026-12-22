import base64
import logging
import os
import pickle

import pytest

from app import crypto, repo
from app.crypto import CryptoConfigError, DecryptionFailed, Keyring, Secret, UnknownKeyId

PLAIN = "tms-key-SUPERSECRET-0123456789"


def k():
    return os.urandom(32)


@pytest.fixture
def ring():
    return Keyring({"k1": k()}, "k1")


@pytest.fixture
def tenants(conn):
    a, b = repo.ensure_tenant(conn, "ha"), repo.ensure_tenant(conn, "hb")
    conn.commit()
    return a, b


def raw_row(conn, t):
    conn.commit()
    return conn.execute("SELECT * FROM tenants WHERE id = %s", (t,)).fetchone()


# ---- primitive ---------------------------------------------------------------------------------

def test_round_trip(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    assert ring.decrypt(kid, blob, 1).reveal() == PLAIN


def test_nonce_is_fresh_every_time(ring):
    blobs = {ring.encrypt(Secret(PLAIN), 1)[1] for _ in range(200)}
    assert len(blobs) == 200
    assert len({b[:crypto.NONCE_BYTES] for b in blobs}) == 200


def test_ciphertext_does_not_contain_plaintext(ring):
    _, blob = ring.encrypt(Secret(PLAIN), 1)
    assert PLAIN.encode() not in blob and b"SUPERSECRET" not in blob


def test_every_single_bit_flip_is_detected(ring):
    kid, blob = ring.encrypt(Secret("short"), 1)
    for i in range(len(blob)):
        bad = bytearray(blob)
        bad[i] ^= 1
        with pytest.raises(DecryptionFailed):
            ring.decrypt(kid, bytes(bad), 1)


def test_truncated_ciphertext_is_detected(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    for n in (0, 5, 12, 20, len(blob) - 1):
        with pytest.raises(DecryptionFailed):
            ring.decrypt(kid, blob[:n], 1)


def test_wrong_key_fails(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    other = Keyring({"k1": k()}, "k1")
    with pytest.raises(DecryptionFailed):
        other.decrypt(kid, blob, 1)


def test_wrong_tenant_fails(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    with pytest.raises(DecryptionFailed):
        ring.decrypt(kid, blob, 2)


def test_unknown_key_id_fails_closed(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    with pytest.raises(UnknownKeyId):
        Keyring({"k2": k()}, "k2").decrypt(kid, blob, 1)


def test_errors_carry_no_secret_material(ring):
    kid, blob = ring.encrypt(Secret(PLAIN), 1)
    for call in (lambda: ring.decrypt(kid, blob[:-1], 1), lambda: ring.decrypt(kid, blob, 9)):
        with pytest.raises(DecryptionFailed) as e:
            call()
        text = repr(e.value) + str(e.value)
        assert "SUPERSECRET" not in text and blob.hex() not in text


# ---- Secret wrapper ----------------------------------------------------------------------------

def test_secret_never_prints(caplog):
    s = Secret(PLAIN)
    assert PLAIN not in repr(s) and PLAIN not in str(s) and PLAIN not in f"{s}" and PLAIN not in "%s" % s
    assert PLAIN not in repr({"k": s}) and PLAIN not in repr([s])
    with caplog.at_level(logging.INFO):
        logging.getLogger("t").info("calling tms with %s and %r", s, s)
        logging.getLogger("t").info(f"key={s}")
    assert PLAIN not in caplog.text and "****" in caplog.text


def test_secret_cannot_be_pickled_or_mutated_or_hashed():
    s = Secret(PLAIN)
    with pytest.raises(TypeError):
        pickle.dumps(s)
    with pytest.raises(AttributeError):
        s._v = "x"
    with pytest.raises(TypeError):
        hash(s)


def test_secret_in_a_traceback_is_masked():
    s = Secret(PLAIN)
    try:
        raise RuntimeError(f"failed for {s}")
    except RuntimeError as e:
        assert PLAIN not in str(e)


# ---- keyring from the environment --------------------------------------------------------------

def b64(n=32):
    return base64.b64encode(os.urandom(n)).decode()


def test_env_loading_has_no_defaults():
    with pytest.raises(CryptoConfigError, match="CFG_MISSING CREDENTIAL_ENCRYPTION_KEYS"):
        Keyring.from_env({})
    with pytest.raises(CryptoConfigError, match="CFG_MISSING CREDENTIAL_ACTIVE_KEY_ID"):
        Keyring.from_env({"CREDENTIAL_ENCRYPTION_KEYS": f"k1:{b64()}"})


@pytest.mark.parametrize("keys,active,why", [
    (f"k1:{b64(16)}", "k1", "not 32 bytes"),
    ("k1:not base64!!", "k1", "not base64"),
    ("k1", "k1", "expected id:base64"),
    (f"k1:{b64()}", "k2", "not in CREDENTIAL_ENCRYPTION_KEYS"),
    (f"bad id:{b64()}", "bad id", "bad key id"),
])
def test_bad_env_is_refused_with_an_identifier(keys, active, why):
    with pytest.raises(CryptoConfigError, match=why) as e:
        Keyring.from_env({"CREDENTIAL_ENCRYPTION_KEYS": keys, "CREDENTIAL_ACTIVE_KEY_ID": active})


def test_keyring_repr_shows_ids_not_keys():
    kr = Keyring({"k1": b"\x01" * 32, "k2": b"\x02" * 32}, "k2")
    assert "k1" in repr(kr) and "AQEB" not in repr(kr) and "\\x01" not in repr(kr)


def test_lookup_secret_rules():
    with pytest.raises(CryptoConfigError, match="CFG_MISSING"):
        crypto.lookup_key_from_env({})
    with pytest.raises(CryptoConfigError, match="CFG_INVALID"):
        crypto.lookup_key_from_env({"TENANT_LOOKUP_SECRET": "short"})
    assert crypto.lookup_key_from_env({"TENANT_LOOKUP_SECRET": "x" * 32}) == b"x" * 32


def test_lookup_hash_depends_on_the_server_secret():
    a = crypto.lookup_hash(Secret(PLAIN), b"a" * 32)
    assert a == crypto.lookup_hash(Secret(PLAIN), b"a" * 32)
    assert a != crypto.lookup_hash(Secret(PLAIN), b"b" * 32)
    assert PLAIN not in a


def test_production_startup_requires_keys(monkeypatch):
    from app.main import create_app
    for n in ("CREDENTIAL_ENCRYPTION_KEYS", "CREDENTIAL_ACTIVE_KEY_ID", "TENANT_LOOKUP_SECRET"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    create_app()
    monkeypatch.setenv("APP_ENV", "production")
    for n, v in {"MESSAGE_RETENTION_DAYS": "30", "CREDENTIAL_RETENTION_DAYS": "7"}.items():
        monkeypatch.setenv(n, v)
    with pytest.raises(CryptoConfigError):
        create_app()
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEYS", f"k1:{b64()}")
    monkeypatch.setenv("CREDENTIAL_ACTIVE_KEY_ID", "k1")
    monkeypatch.setenv("TENANT_LOOKUP_SECRET", "y" * 32)
    create_app()


# ---- stored in postgres ------------------------------------------------------------------------

def test_store_and_load_round_trip_and_nothing_plain_in_the_database(conn, ring, tenants):
    a, _ = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    conn.commit()
    assert repo.load_credential(conn, a, ring).reveal() == PLAIN
    conn.commit()
    row = raw_row(conn, a)
    assert row["credential_key_id"] == "k1" and PLAIN.encode() not in bytes(row["credential_ciphertext"])
    dump = conn.execute("SELECT t::text AS x FROM tenants t").fetchall()
    assert all(PLAIN not in r["x"] and "SUPERSECRET" not in r["x"] for r in dump)


def test_second_store_replaces_with_a_new_nonce(conn, ring, tenants):
    a, _ = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    first = bytes(raw_row(conn, a)["credential_ciphertext"])
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    second = bytes(raw_row(conn, a)["credential_ciphertext"])
    assert first != second and repo.load_credential(conn, a, ring).reveal() == PLAIN


def test_load_without_a_credential_is_a_clean_error(conn, ring, tenants):
    with pytest.raises(repo.NoCredential):
        repo.load_credential(conn, tenants[0], ring)


def test_tenants_only_get_their_own_credential(conn, ring, tenants):
    a, b = tenants
    repo.store_credential(conn, a, Secret("key-of-a-0000000000"), ring)
    repo.store_credential(conn, b, Secret("key-of-b-1111111111"), ring)
    assert repo.load_credential(conn, a, ring).reveal() == "key-of-a-0000000000"
    assert repo.load_credential(conn, b, ring).reveal() == "key-of-b-1111111111"
    with pytest.raises(repo.NoCredential):
        repo.load_credential(conn, 999999, ring)


def test_storing_for_a_missing_tenant_changes_nothing(conn, ring, tenants):
    with pytest.raises(repo.CaseNotFound):
        repo.store_credential(conn, 999999, Secret(PLAIN), ring)


def test_a_ciphertext_moved_to_another_tenant_will_not_decrypt(conn, ring, tenants):
    a, b = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    conn.execute("UPDATE tenants SET credential_ciphertext = (SELECT credential_ciphertext FROM tenants WHERE id = %s),"
                 " credential_key_id = 'k1', credential_stored_at = now() WHERE id = %s", (a, b))
    conn.commit()
    with pytest.raises(DecryptionFailed):
        repo.load_credential(conn, b, ring)
    assert repo.load_credential(conn, a, ring).reveal() == PLAIN


def test_tampered_row_in_postgres_is_detected(conn, ring, tenants):
    a, _ = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    conn.execute("UPDATE tenants SET credential_ciphertext = set_byte(credential_ciphertext, 20,"
                 " get_byte(credential_ciphertext, 20) # 1) WHERE id = %s", (a,))
    conn.commit()
    with pytest.raises(DecryptionFailed):
        repo.load_credential(conn, a, ring)


def test_half_written_credential_columns_are_refused_by_the_database(conn, tenants):
    import psycopg
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE tenants SET credential_key_id = 'k1' WHERE id = %s", (tenants[0],))


# ---- rotation ----------------------------------------------------------------------------------

def test_rotation_reencrypts_under_the_active_key_and_old_key_can_be_retired(conn, tenants):
    a, b = tenants
    old, new = k(), k()
    r1 = Keyring({"k1": old}, "k1")
    repo.store_credential(conn, a, Secret("secret-a-000000000"), r1)
    repo.store_credential(conn, b, Secret("secret-b-111111111"), r1)
    conn.commit()
    r2 = Keyring({"k1": old, "k2": new}, "k2")
    assert repo.load_credential(conn, a, r2).reveal() == "secret-a-000000000"  # old rows still read
    assert raw_row(conn, a)["credential_key_id"] == "k1"
    assert repo.rotate_credentials(conn, r2) == 2
    conn.commit()
    assert raw_row(conn, a)["credential_key_id"] == "k2" and raw_row(conn, b)["credential_key_id"] == "k2"
    assert repo.rotate_credentials(conn, r2) == 0
    retired = Keyring({"k2": new}, "k2")  # old key removed from the environment
    assert repo.load_credential(conn, a, retired).reveal() == "secret-a-000000000"
    assert repo.load_credential(conn, b, retired).reveal() == "secret-b-111111111"


def test_new_writes_use_the_new_key_id(conn, tenants):
    a, _ = tenants
    r2 = Keyring({"k1": k(), "k2": k()}, "k2")
    repo.store_credential(conn, a, Secret(PLAIN), r2)
    assert raw_row(conn, a)["credential_key_id"] == "k2"


def test_rotation_fails_closed_and_changes_nothing_if_an_old_key_is_missing(conn, tenants):
    a, b = tenants
    r1 = Keyring({"k1": k()}, "k1")
    repo.store_credential(conn, a, Secret(PLAIN), r1)
    conn.commit()
    before = bytes(raw_row(conn, a)["credential_ciphertext"])
    lost = Keyring({"k2": k()}, "k2")
    with pytest.raises(UnknownKeyId):
        repo.rotate_credentials(conn, lost)
    conn.rollback()
    assert bytes(raw_row(conn, a)["credential_ciphertext"]) == before


def test_rotation_never_moves_a_row_to_another_tenant(conn, tenants):
    a, b = tenants
    old = k()
    r1 = Keyring({"k1": old}, "k1")
    repo.store_credential(conn, a, Secret(PLAIN), r1)
    conn.execute("UPDATE tenants SET credential_ciphertext = (SELECT credential_ciphertext FROM tenants WHERE id = %s),"
                 " credential_key_id = 'k1', credential_stored_at = now() WHERE id = %s", (a, b))
    conn.commit()
    with pytest.raises(DecryptionFailed):  # b's copy is bound to a's tenant id, so rotation refuses it
        repo.rotate_credentials(conn, Keyring({"k1": old, "k2": k()}, "k2"))


def test_concurrent_rotation_rotates_each_row_once(conn, tenants):
    from tests.test_repo import in_threads
    old, new = k(), k()
    ids = [repo.ensure_tenant(conn, f"h{i}") for i in range(10)]
    r1 = Keyring({"k1": old}, "k1")
    for t in ids:
        repo.store_credential(conn, t, Secret(f"secret-{t}-xxxxxxxx"), r1)
    conn.commit()
    r2 = Keyring({"k1": old, "k2": new}, "k2")
    out = in_threads([lambda c: repo.rotate_credentials(c, r2, 100) for _ in range(4)])
    assert not [o for o in out if isinstance(o, Exception)], out
    assert sum(out) == len(ids)  # every row exactly once across workers
    for t in ids:
        assert repo.load_credential(conn, t, r2).reveal() == f"secret-{t}-xxxxxxxx"
        assert raw_row(conn, t)["credential_key_id"] == "k2"


# ---- retention ---------------------------------------------------------------------------------

def test_idle_credentials_are_cleared_at_the_boundary(conn, ring, tenants):
    a, b = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    repo.store_credential(conn, b, Secret(PLAIN), ring)
    conn.execute("UPDATE tenants SET credential_used_at = now() - interval '7 days' WHERE id = %s", (a,))
    conn.execute("UPDATE tenants SET credential_used_at = now() - interval '6 days 23 hours' WHERE id = %s", (b,))
    conn.commit()
    assert repo.clear_idle_credentials(conn, 7) == 1
    conn.commit()
    with pytest.raises(repo.NoCredential):
        repo.load_credential(conn, a, ring)
    assert repo.load_credential(conn, b, ring).reveal() == PLAIN
    assert raw_row(conn, a)["credential_stored_at"] is None


def test_using_a_credential_resets_its_idle_clock(conn, ring, tenants):
    a, _ = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    conn.execute("UPDATE tenants SET credential_used_at = now() - interval '30 days' WHERE id = %s", (a,))
    conn.commit()
    repo.load_credential(conn, a, ring)
    conn.commit()
    assert repo.clear_idle_credentials(conn, 7) == 0


def test_unset_retention_clears_nothing(conn, ring, tenants):
    a, _ = tenants
    repo.store_credential(conn, a, Secret(PLAIN), ring)
    conn.execute("UPDATE tenants SET credential_used_at = now() - interval '900 days' WHERE id = %s", (a,))
    conn.commit()
    assert repo.clear_idle_credentials(conn, None) == 0
    assert repo.load_credential(conn, a, ring).reveal() == PLAIN


def test_credential_functions_are_in_the_isolation_guard():
    import inspect
    for n in ("store_credential", "load_credential"):
        assert list(inspect.signature(getattr(repo, n)).parameters)[:2] == ["conn", "tenant_id"]


def test_config_errors_never_echo_key_material():
    good = b64()
    with pytest.raises(CryptoConfigError) as e:
        Keyring.from_env({"CREDENTIAL_ENCRYPTION_KEYS": f"k1:{good}", "CREDENTIAL_ACTIVE_KEY_ID": "nope"})
    assert good not in str(e.value)
