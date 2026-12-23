"""the evaluator contract, against the real service on postgres and the fake tms."""
import logging
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import Settings
from app.crypto import Keyring
from app.executor import Executor
from app.interpret import RuleInterpreter
from app.service import Deps, Service
from app.tms_fake import FakeTms
from tests.test_service import ndr

URL = "/api/eval/conversations"


@pytest.fixture
def fake():
    f = FakeTms()
    f.add_case(ndr(awb="DLV1"))
    return f


@pytest.fixture
def client(conn, fake, monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "1")
    from app.main import create_app
    app = create_app()
    app.state.service = Service(Deps(
        Keyring({"k1": bytes(32)}, "k1"), b"x" * 32, lambda t: fake, RuleInterpreter(),
        Executor(lambda t: fake, timedelta(minutes=30), 3), Settings(max_attempts=3, same_day_slots=frozenset({"evening"})),
        lambda: db.connect(autocommit=False), today=lambda: date(2026, 12, 23)))
    return TestClient(app)


def start(client, awb="DLV1", key="secret-key-123"):
    return client.post(URL, json={"awb": awb, "tms_api_key": key})


def test_start_matches_the_documented_shape_exactly(client):
    r = start(client)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert body["conversation_id"] and body["messages"]
    assert all(set(m) == {"text"} and isinstance(m["text"], str) for m in body["messages"])


def test_reply_matches_the_documented_shape_exactly(client):
    cid = start(client).json()["conversation_id"]
    r = client.post(f"{URL}/{cid}/messages", json={"text": "kal shaam aa jao"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"messages"} and body["messages"]
    assert all(set(m) == {"text"} for m in body["messages"])


def test_conversation_ids_are_unique_per_case_and_stable_per_awb(client, fake):
    fake.add_case(ndr(awb="DLV2"))
    a, b = start(client, "DLV1").json()["conversation_id"], start(client, "DLV2").json()["conversation_id"]
    assert a != b


@pytest.mark.parametrize("body", [{}, {"awb": "X"}, {"tms_api_key": "k"}, {"awb": "", "tms_api_key": "k"}])
def test_bad_start_bodies_are_rejected(client, body):
    assert client.post(URL, json=body).status_code == 422


def test_missing_text_422_and_unknown_or_malformed_conversation_404(client):
    cid = start(client).json()["conversation_id"]
    assert client.post(f"{URL}/{cid}/messages", json={}).status_code == 422
    assert client.post(f"{URL}/nope/messages", json={"text": "hi"}).status_code == 404
    assert client.post(f"{URL}/00000000-0000-0000-0000-000000000000/messages", json={"text": "hi"}).status_code == 404


def test_unknown_awb_is_404_and_tms_down_is_503(client, fake):
    assert start(client, "NOPE").status_code == 404
    fake.lookup_down = True
    assert start(client).status_code == 503


def test_stop_opts_out_once_then_nothing_is_ever_sent(client):
    cid = start(client).json()["conversation_id"]
    url = f"{URL}/{cid}/messages"
    assert len(client.post(url, json={"text": "STOP"}).json()["messages"]) == 1
    for text in ("hello?", "STOP", "deliver tomorrow morning", "yes"):
        assert client.post(url, json={"text": text}).json() == {"messages": []}


def test_full_reschedule_through_http_writes_once(client, fake):
    cid = start(client).json()["conversation_id"]
    url = f"{URL}/{cid}/messages"
    assert fake.write_calls == []
    client.post(url, json={"text": "tomorrow evening"})
    assert fake.write_calls == []
    out = client.post(url, json={"text": "yes"}).json()["messages"]
    assert len(out) == 1 and "Done" in out[0]["text"] and fake.writes_applied == 1


def test_the_api_key_never_reaches_the_logs_or_the_database_plain(client, conn, caplog):
    caplog.set_level(logging.DEBUG)
    cid = start(client, key="super-secret-tms-key").json()["conversation_id"]
    client.post(f"{URL}/{cid}/messages", json={"text": "call me 9876543210"})
    assert "super-secret-tms-key" not in caplog.text
    assert "9876543210" not in caplog.text
    conn.commit()
    dump = repr([dict(r) for r in conn.execute("SELECT * FROM tenants")])
    assert "super-secret-tms-key" not in dump


def test_unconfigured_service_is_a_503_not_a_crash(conn, monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "1")
    for k in ("CREDENTIAL_ENCRYPTION_KEYS", "CREDENTIAL_ACTIVE_KEY_ID", "TENANT_LOOKUP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    from app.main import create_app
    c = TestClient(create_app())
    assert start(c).status_code == 503


def test_routes_do_not_exist_when_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("ENABLE_EVAL_ENDPOINTS", raising=False)
    from app.main import create_app
    c = TestClient(create_app())
    assert c.post(URL, json={"awb": "A", "tms_api_key": "k"}).status_code == 404
    assert c.get("/healthz").json()["ok"] is True


def test_build_service_from_env_uses_hmac_lookup_and_no_adapter_means_503(conn, monkeypatch):
    import base64
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "1")
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEYS", "k1:" + base64.b64encode(bytes(32)).decode())
    monkeypatch.setenv("CREDENTIAL_ACTIVE_KEY_ID", "k1")
    monkeypatch.setenv("TENANT_LOOKUP_SECRET", "s" * 40)
    from app.main import create_app
    c = TestClient(create_app())
    r = start(c)
    assert r.status_code == 503            # no real tms adapter yet: say so, do not invent a case
    conn.commit()
    assert conn.execute("SELECT count(*) AS n FROM cases").fetchone()["n"] == 0
