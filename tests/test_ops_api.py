import pytest
from fastapi.testclient import TestClient

from app import db, ops_auth, repo
from tests.test_service import KEY, ndr
from tests.test_handlers import build
from app.tms_fake import FakeTms

PW = "correct horse battery"


@pytest.fixture
def world(conn, monkeypatch):
    from app.main import create_app
    fake = FakeTms(); fake.add_case(ndr())
    svc, h = build(fake)
    cid, _ = svc.start("AWB1", KEY)
    tenant, case_id = repo.resolve_conversation(conn, cid)
    other = repo.ensure_tenant(conn, "other-tenant")
    ops_auth.create_operator(conn, tenant, "ops@a.example", PW)
    ops_auth.create_operator(conn, other, "ops@b.example", PW)
    conn.commit()
    c = TestClient(create_app())
    return c, svc, fake, cid, str(case_id), tenant


def signin(c, email="ops@a.example", pw=PW):
    return c.post("/api/ops/login", json={"email": email, "password": pw})


def test_everything_needs_a_session(world):
    c, *_ = world
    for path in ("/api/ops/me", "/api/ops/cases", "/api/ops/metrics"):
        assert c.get(path).status_code == 401


def test_login_logout_and_wrong_password(world):
    c, *_ = world
    assert signin(c, pw="nope-nope-nope").status_code == 401
    r = signin(c)
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert c.get("/api/ops/me").status_code == 200
    c.post("/api/ops/logout")
    assert c.get("/api/ops/me").status_code == 401


def test_lockout_after_repeated_failures(world):
    c, *_ = world
    for _ in range(5):
        assert signin(c, pw="wrong-wrong-wrong").status_code == 401
    assert signin(c).status_code == 429


def test_password_stored_as_argon2id_and_short_ones_refused(conn, world):
    c, *_ = world
    h = conn.execute("SELECT password_hash FROM operators").fetchone()["password_hash"]
    assert h.startswith("$argon2id$") and PW not in h
    with pytest.raises(ops_auth.WeakPassword):
        ops_auth.create_operator(conn, 1, "x@y.example", "short")


def test_operator_sees_only_their_tenants_cases(world):
    c, svc, fake, cid, case_id, tenant = world
    signin(c)
    assert [x["id"] for x in c.get("/api/ops/cases").json()["cases"]] == [case_id]
    c.post("/api/ops/logout")
    signin(c, "ops@b.example")
    assert c.get("/api/ops/cases").json()["cases"] == []
    assert c.get(f"/api/ops/cases/{case_id}").status_code == 404
    assert c.post(f"/api/ops/cases/{case_id}/takeover").status_code == 404


def test_case_detail_has_timeline_messages_and_intents(world):
    c, svc, fake, cid, case_id, tenant = world
    svc.message(cid, "tomorrow evening"); svc.message(cid, "yes")
    signin(c)
    d = c.get(f"/api/ops/cases/{case_id}").json()
    assert d["case"]["state"] == "resolved" and d["intents"][0]["status"] == "confirmed"
    assert any(e["kind"] == "intent_confirmed" for e in d["timeline"])
    assert [m["direction"] for m in d["messages"]][:2] == ["outbound", "inbound"]
    m = c.get("/api/ops/metrics").json()
    assert m["intents"]["rescued"] == 1 and m["cases_by_state"] == {"resolved": 1}


def test_filters(world):
    c, *_, case_id, tenant = world
    signin(c)
    assert len(c.get("/api/ops/cases?state=contacted").json()["cases"]) == 1
    assert c.get("/api/ops/cases?state=resolved").json()["cases"] == []
    assert len(c.get("/api/ops/cases?awb=AWB").json()["cases"]) == 1
    assert c.get("/api/ops/cases?state=bogus").status_code == 422


def test_takeover_then_message_is_released_once_and_never_after_stop(world):
    c, svc, fake, cid, case_id, tenant = world
    signin(c)
    assert c.post(f"/api/ops/cases/{case_id}/message", json={"text": "hi"}).status_code == 409   # not taken over
    assert c.post(f"/api/ops/cases/{case_id}/takeover").status_code == 200
    assert c.post(f"/api/ops/cases/{case_id}/message", json={"text": "we will call you"}).status_code == 200
    assert svc.message(cid, "ok please") == ["we will call you"]        # agent silent, human message released
    assert svc.message(cid, "again") == []                              # shown once
    c.post(f"/api/ops/cases/{case_id}/message", json={"text": "second"})
    svc.message(cid, "STOP")
    assert c.post(f"/api/ops/cases/{case_id}/message", json={"text": "third"}).status_code == 409
    assert svc.message(cid, "hello") == []


def test_resolve_needs_review_by_hand_counts_separately(world, conn):
    c, svc, fake, cid, case_id, tenant = world
    fake.visible_after_reads = 99
    svc.message(cid, "tomorrow evening")
    svc.message(cid, "yes")
    conn.commit()
    iid = str(conn.execute("SELECT id FROM intents").fetchone()["id"])
    signin(c)
    assert c.post(f"/api/ops/intents/{iid}/resolve", json={"outcome": "confirmed"}).status_code == 409   # not in review yet
    from app.executor import Executor
    from datetime import timedelta
    ex = Executor(lambda t: fake, timedelta(minutes=30), 1)
    from app.worker import Retryable
    try:
        ex.run(conn, tenant, iid, last_attempt=True)
    except Retryable:
        pass
    conn.commit()
    assert c.post(f"/api/ops/intents/{iid}/resolve", json={"outcome": "confirmed"}).status_code == 200
    m = c.get("/api/ops/metrics").json()["intents"]
    assert m["operator_resolved"] == 1 and m["rescued"] == 0
    assert c.post("/api/ops/intents/not-a-uuid/resolve", json={"outcome": "confirmed"}).status_code == 404


def test_close_only_from_a_state_that_allows_it(world):
    c, svc, fake, cid, case_id, tenant = world
    signin(c)
    svc.message(cid, "tomorrow evening"); svc.message(cid, "yes")
    assert c.post(f"/api/ops/cases/{case_id}/close").status_code == 409


def test_self_serve_signup_creates_isolated_tenant_and_rejects_duplicates(conn):
    from app.main import create_app

    c = TestClient(create_app())
    r = c.post("/api/ops/signup", json={"email": "new@visitor.example", "password": "a-strong-password-1"})
    assert r.status_code == 201 and r.json()["ok"] is True
    assert c.get("/api/ops/me").status_code == 200
    assert c.get("/api/ops/cases").json()["cases"] == []
    dup = c.post("/api/ops/signup", json={"email": "new@visitor.example", "password": "a-strong-password-2"})
    assert dup.status_code == 409
