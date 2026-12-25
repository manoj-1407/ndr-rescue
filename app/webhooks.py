"""TMS webhook receiver (`POST /api/webhooks/tms`) for `ndr.created` events.

Complements the paginated poller in app/poller.py. Verifies optional HMAC-SHA256 signature via
TMS_WEBHOOK_SECRET, resolves tenant via X-TMS-Tenant-Key HMAC lookup (never stores plain keys),
and idempotently creates the case via repo.create_case.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

from fastapi import APIRouter, Header, HTTPException, Request

from . import crypto, db, repo

log = logging.getLogger("ndr.webhook")
router = APIRouter(prefix="/api/webhooks")


def _verify_signature(body: bytes, sig_header: str | None) -> None:
    secret = (os.environ.get("TMS_WEBHOOK_SECRET") or "").strip()
    if not secret:
        return
    if not sig_header:
        raise HTTPException(401, "missing webhook signature")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    provided = sig_header.removeprefix("sha256=").strip()
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(401, "invalid webhook signature")


@router.post("/tms")
async def receive_tms_webhook(
    request: Request,
    x_tms_tenant_key: str | None = Header(default=None, alias="X-TMS-Tenant-Key"),
    x_webhook_signature: str | None = Header(default=None, alias="X-Webhook-Signature"),
):
    raw = await request.body()
    _verify_signature(raw, x_webhook_signature)
    if not x_tms_tenant_key:
        raise HTTPException(400, "missing X-TMS-Tenant-Key header")

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "invalid json")

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    awb = data.get("awb")
    if not awb:
        raise HTTPException(422, "missing awb")

    try:
        lookup_key = crypto.lookup_key_from_env(os.environ)
        keyring = crypto.Keyring.from_env(os.environ)
    except crypto.CryptoConfigError:
        raise HTTPException(503, "crypto not configured")

    secret = crypto.Secret(x_tms_tenant_key)
    cust = data.get("customer") or {}
    addr = data.get("address") or {}

    with db.connect(autocommit=False) as conn:
        tenant_id = repo.ensure_tenant(conn, crypto.lookup_hash(secret, lookup_key))
        repo.store_credential(conn, tenant_id, secret, keyring)
        case_id = repo.create_case(
            conn,
            tenant_id,
            str(awb),
            str(data.get("reason_code") or "UNKNOWN"),
            str(data.get("payment_mode") or "COD"),
            int(data.get("attempt_no") or 1),
            contact={
                "name": cust.get("name"),
                "phone": cust.get("phone"),
                "line1": addr.get("line1"),
                "city": addr.get("city"),
                "pincode": addr.get("pincode"),
            },
            brand=data.get("brand"),
            language=cust.get("preferred_language"),
        )
        conn.commit()
    log.info("webhook ingested event=%s case=%s", payload.get("event") or "ndr.created", case_id)
    return {"ok": True, "case_id": str(case_id)}
