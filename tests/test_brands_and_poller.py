"""Tests for G2 brand configs, paginated NDR poller, and webhook ingestion."""
import base64
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import brands, ops_auth, poller, repo
from app.main import create_app


def test_brand_configs_crud_and_tenant_isolation(conn):
    a = repo.ensure_tenant(conn, "tenant-a")
    b = repo.ensure_tenant(conn, "tenant-b")
    saved = brands.upsert_brand(conn, a, "Wakefit", "formal", ["reattempt", "prepaid"], ["en", "hi"])
    conn.commit()
    assert saved["brand"] == "Wakefit" and saved["tone"] == "formal"
    assert brands.get_brand(conn, a, "wakefit").allowed_actions == frozenset({"reattempt", "prepaid"})
    assert brands.get_brand(conn, b, "wakefit") is None
    assert brands.list_brands(conn, b) == []
    assert brands.delete_brand(conn, b, "Wakefit") is False
    assert brands.delete_brand(conn, a, "Wakefit") is True
    assert brands.get_brand(conn, a, "Wakefit") is None


def test_brand_config_validation():
    with pytest.raises(ValueError):
        brands.upsert_brand(None, 1, "  ", "friendly", ["reattempt"], ["en"])
    with pytest.raises(ValueError):
        brands.upsert_brand(None, 1, "Plum", "sarcastic", ["reattempt"], ["en"])
    with pytest.raises(ValueError):
        brands.upsert_brand(None, 1, "Plum", "friendly", ["reattempt"], [])


def test_paginated_poller_follows_next_page_and_is_idempotent(conn):
    t = repo.ensure_tenant(conn, "poll-tenant")
    conn.commit()

    class PagedPort:
        def __init__(self):
            self.calls = []

        def list_open_ndr(self, page=1, per_page=50):
            self.calls.append((page, per_page))
            if page == 1:
                return {
                    "data": [{
                        "awb": "DLV100", "brand": "Wakefit", "reason_code": "ADDRESS_ISSUE",
                        "payment_mode": "COD", "attempt_no": 1,
                        "customer": {"name": "A", "phone": "9000000001", "preferred_language": "en"},
                        "address": {"line1": "1 Road", "city": "Mumbai", "pincode": "400013"},
                    }],
                    "next_page": 2,
                }
            return {
                "data": [{
                    "awb": "DLV101", "brand": "boAt", "reason_code": "CUSTOMER_NOT_REACHABLE",
                    "payment_mode": "COD", "attempt_no": 1,
                    "customer": {"name": "B", "phone": "9000000002", "preferred_language": "hi"},
                    "address": {"line1": "2 Road", "city": "Delhi", "pincode": "110033"},
                }],
                "next_page": None,
            }

    port = PagedPort()
    r1 = poller.poll_open_ndrs(conn, t, port, max_pages=5, per_page=1)
    assert r1 == {"pages": 2, "seen": 2, "ingested": 2, "has_more": False}
    assert port.calls == [(1, 1), (2, 1)]
    r2 = poller.poll_open_ndrs(conn, t, port, max_pages=5, per_page=1)
    assert r2 == {"pages": 2, "seen": 2, "ingested": 0, "has_more": False}


def test_webhook_ingests_case_and_checks_hmac_signature(conn, monkeypatch):
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEYS", "k1:" + base64.b64encode(bytes(32)).decode())
    monkeypatch.setenv("CREDENTIAL_ACTIVE_KEY_ID", "k1")
    monkeypatch.setenv("TENANT_LOOKUP_SECRET", "s" * 40)
    monkeypatch.setenv("TMS_WEBHOOK_SECRET", "whsec-test-123")
    c = TestClient(create_app())
    body = json.dumps({
        "event": "ndr.created",
        "data": {
            "awb": "DLVWH1", "brand": "Plum", "reason_code": "COD_NOT_READY",
            "payment_mode": "COD", "attempt_no": 1,
            "customer": {"name": "Priya", "phone": "9876543210", "preferred_language": "hinglish"},
            "address": {"line1": "10 Main St", "city": "Pune", "pincode": "411001"},
        },
    }).encode()
    # Missing signature rejected
    r_bad = c.post("/api/webhooks/tms", content=body, headers={"Content-Type": "application/json", "X-TMS-Tenant-Key": "wh-tenant-key"})
    assert r_bad.status_code == 401
    sig = hmac.new(b"whsec-test-123", body, hashlib.sha256).hexdigest()
    r_ok = c.post(
        "/api/webhooks/tms",
        content=body,
        headers={"Content-Type": "application/json", "X-TMS-Tenant-Key": "wh-tenant-key", "X-Webhook-Signature": f"sha256={sig}"},
    )
    assert r_ok.status_code == 200 and r_ok.json()["ok"] is True


def test_ops_brands_api_roundtrip(conn):
    t = repo.ensure_tenant(conn, "ops-brand-tenant")
    ops_auth.create_operator(conn, t, "brands@demo.example", "correct horse battery")
    conn.commit()
    c = TestClient(create_app())
    assert c.post("/api/ops/login", json={"email": "brands@demo.example", "password": "correct horse battery"}).status_code == 200
    r = c.put("/api/ops/brands", json={"brand": "Wakefit", "tone": "concise", "allowed_actions": ["reattempt"], "languages": ["en", "ta"]})
    assert r.status_code == 200 and r.json()["tone"] == "concise"
    listed = c.get("/api/ops/brands").json()["brands"]
    assert len(listed) == 1 and listed[0]["brand"] == "Wakefit"
    assert c.delete("/api/ops/brands/Wakefit").status_code == 200
    assert c.get("/api/ops/brands").json()["brands"] == []
