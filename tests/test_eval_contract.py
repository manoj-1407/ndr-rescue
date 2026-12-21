import logging

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_ENDPOINTS", "1")
    from app.main import create_app
    return TestClient(create_app())


def start(client, awb="DLVSAMPLE100000", key="secret-key-123"):
    return client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})


def test_start_matches_the_documented_shape_exactly(client):
    r = start(client)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert isinstance(body["conversation_id"], str) and body["conversation_id"]
    assert isinstance(body["messages"], list) and body["messages"]
    assert all(set(m) == {"text"} and isinstance(m["text"], str) for m in body["messages"])


def test_reply_matches_the_documented_shape_exactly(client):
    cid = start(client).json()["conversation_id"]
    r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "kal subah aa jao"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"messages"}
    assert all(set(m) == {"text"} for m in body["messages"])


def test_conversation_ids_are_unique(client):
    assert start(client).json()["conversation_id"] != start(client).json()["conversation_id"]


@pytest.mark.parametrize("body", [{}, {"awb": "X"}, {"tms_api_key": "k"}, {"awb": "", "tms_api_key": "k"}])
def test_bad_start_bodies_are_rejected(client, body):
    assert client.post("/api/eval/conversations", json=body).status_code == 422


def test_missing_text_is_rejected_and_unknown_conversation_is_404(client):
    cid = start(client).json()["conversation_id"]
    assert client.post(f"/api/eval/conversations/{cid}/messages", json={}).status_code == 422
    assert client.post("/api/eval/conversations/nope/messages", json={"text": "hi"}).status_code == 404


def test_stop_opts_out_once_then_nothing_is_ever_sent(client):
    cid = start(client).json()["conversation_id"]
    url = f"/api/eval/conversations/{cid}/messages"
    first = client.post(url, json={"text": "STOP"}).json()
    assert len(first["messages"]) == 1
    for text in ("hello?", "STOP", "deliver tomorrow morning"):
        assert client.post(url, json={"text": text}).json() == {"messages": []}


def test_the_api_key_never_reaches_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    cid = start(client, key="super-secret-tms-key").json()["conversation_id"]
    client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "call me 9876543210"})
    assert "super-secret-tms-key" not in caplog.text


def test_routes_do_not_exist_when_the_flag_is_off(monkeypatch):
    monkeypatch.delenv("ENABLE_EVAL_ENDPOINTS", raising=False)
    from app.main import create_app
    c = TestClient(create_app())
    assert c.post("/api/eval/conversations", json={"awb": "A", "tms_api_key": "k"}).status_code == 404
    assert c.get("/healthz").json() == {"ok": True}
