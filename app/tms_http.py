"""HTTP adapter for the Dellivery TMS sandbox API, satisfying app.tms_port.TmsPort.

Docs (GET https://d2fx6o52qv8n2b.cloudfront.net/):
  Auth: Authorization: Bearer <key>
  Limits: 30 req/min per key (429 + Retry-After); service is flaky (retry 5xx)
  GET  /v1/ndr?status=open|closed&page=1&per_page=50   (?awb= for one)
  GET  /v1/shipments/{awb}
  POST /v1/shipments/{awb}/reattempt     {"date","slot","note"}
  POST /v1/shipments/{awb}/address       {"line1","landmark","city","pincode"}
  POST /v1/shipments/{awb}/payment-mode  {"mode":"prepaid"}
  POST /v1/shipments/{awb}/rto           {"reason"}
  POST /v1/shipments/{awb}/opt-out       {}
  GET  /v1/pincodes/{pincode}
  Writes accept an Idempotency-Key header.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

import httpx

from .crypto import Secret
from .tms_port import IntentRequest, NdrCase, ReadResult, TmsUnavailable, Verdict, WriteOutcome, WriteResult

DEFAULT_BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
log = logging.getLogger("ndr.tms_http")


class HttpTms:
    """Real TMS client over httpx. One instance per tenant key."""

    def __init__(
        self,
        api_key: Secret,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=self._base,
            timeout=timeout,
            transport=transport,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    def close(self) -> None:
        self._client.close()

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self._key.reveal()}", "Accept": "application/json"}
        if extra:
            h.update(extra)
        return h

    def _get_with_retry(self, path: str, params: dict | None = None, retries: int = 2) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                r = self._client.get(path, params=params, headers=self._headers())
            except httpx.HTTPError as e:
                last_exc = e
                if attempt < retries:
                    self._sleep(0.2 * (attempt + 1))
                    continue
                raise TmsUnavailable(type(e).__name__) from None
            if r.status_code >= 500 and attempt < retries:
                self._sleep(0.2 * (attempt + 1))
                continue
            return r
        raise TmsUnavailable(type(last_exc).__name__ if last_exc else "tms_error")

    def get_ndr_case(self, awb: str) -> NdrCase | None:
        r = self._get_with_retry("/v1/ndr", params={"awb": awb})
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            raise TmsUnavailable(f"http_{r.status_code}")
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise TmsUnavailable(f"http_{r.status_code}")
        try:
            items = r.json().get("data") or []
        except ValueError:
            raise TmsUnavailable("bad_json") from None
        if not items:
            return None
        # Prefer an open NDR entry if multiple exist
        row = next((it for it in items if it.get("status") != "closed"), items[0])
        cust = row.get("customer") or {}
        addr = row.get("address") or {}
        return NdrCase(
            awb=row.get("awb") or awb,
            attempt_no=int(row.get("attempt_no") or 1),
            reason_code=str(row.get("reason_code") or "UNKNOWN"),
            payment_mode=str(row.get("payment_mode") or "COD"),
            brand=row.get("brand"),
            preferred_language=cust.get("preferred_language"),
            customer_name=cust.get("name"),
            phone=cust.get("phone"),
            line1=addr.get("line1"),
            city=addr.get("city"),
            pincode=addr.get("pincode"),
        )

    def check_pincode(self, pincode: str) -> bool | None:
        try:
            r = self._get_with_retry(f"/v1/pincodes/{pincode}", retries=1)
        except TmsUnavailable:
            return None
        if r.status_code in (429,) or r.status_code >= 500:
            return None
        if 400 <= r.status_code < 500:
            return False
        try:
            data = r.json()
        except ValueError:
            return None
        return bool(data.get("valid", True) and data.get("serviceable", False))

    def write(self, request: IntentRequest) -> WriteResult:
        p = request.payload
        if request.kind == "reschedule":
            path = f"/v1/shipments/{request.awb}/reattempt"
            body = {"date": p["date"], "slot": p["slot"], "note": "customer_confirmed"}
        elif request.kind == "address_update":
            path = f"/v1/shipments/{request.awb}/address"
            body = {
                "line1": p["line1"],
                "landmark": p.get("landmark") or "",
                "city": p.get("city") or "",
                "pincode": p["pincode"],
            }
        elif request.kind == "prepaid":
            path = f"/v1/shipments/{request.awb}/payment-mode"
            body = {"mode": "prepaid"}
        elif request.kind == "rto":
            path = f"/v1/shipments/{request.awb}/rto"
            body = {"reason": "customer_confirmed"}
        else:
            return WriteResult(WriteOutcome.REJECTED, None, "unknown_kind")

        headers = self._headers({"Idempotency-Key": request.idempotency_key})
        try:
            r = self._client.post(path, json=body, headers=headers)
        except httpx.HTTPError as e:
            return WriteResult(WriteOutcome.UNKNOWN, None, type(e).__name__)

        if 200 <= r.status_code < 300:
            return WriteResult(WriteOutcome.ACCEPTED, r.status_code)
        if r.status_code in (408, 429) or r.status_code >= 500:
            return WriteResult(WriteOutcome.UNKNOWN, r.status_code, f"http_{r.status_code}")
        err = f"http_{r.status_code}"
        try:
            err = str((r.json().get("error") or {}).get("code") or err)
        except ValueError:
            pass
        return WriteResult(WriteOutcome.REJECTED, r.status_code, err)

    def read_back(self, request: IntentRequest) -> ReadResult:
        try:
            r = self._get_with_retry(f"/v1/shipments/{request.awb}", retries=1)
        except TmsUnavailable as e:
            return ReadResult(Verdict.INCONCLUSIVE, str(e) or "tms_unavailable")
        if r.status_code == 404:
            return ReadResult(Verdict.ABSENT, "not_found")
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            return ReadResult(Verdict.INCONCLUSIVE, f"http_{r.status_code}")
        if r.status_code >= 400:
            return ReadResult(Verdict.INCONCLUSIVE, f"http_{r.status_code}")
        try:
            data = r.json()
        except ValueError:
            return ReadResult(Verdict.INCONCLUSIVE, "bad_json")

        p = request.payload
        if request.kind == "reschedule":
            nxt = data.get("next_attempt") or {}
            ok = (
                data.get("status") == "REATTEMPT_SCHEDULED"
                and nxt.get("date") == p.get("date")
                and nxt.get("slot") == p.get("slot")
            )
            return ReadResult(Verdict.PRESENT if ok else Verdict.ABSENT)
        if request.kind == "address_update":
            addr = data.get("address") or {}
            ok = addr.get("line1") == p.get("line1") and addr.get("pincode") == p.get("pincode")
            if ok and p.get("landmark"):
                ok = addr.get("landmark") == p.get("landmark")
            return ReadResult(Verdict.PRESENT if ok else Verdict.ABSENT)
        if request.kind == "prepaid":
            tl = data.get("timeline") or []
            ok = data.get("payment_mode") in ("PREPAID", "PREPAID_PENDING") or any(
                ev.get("event") == "PAYMENT_LINK_SENT" for ev in tl
            )
            return ReadResult(Verdict.PRESENT if ok else Verdict.ABSENT)
        if request.kind == "rto":
            ok = data.get("status") == "RTO_CONFIRMED"
            return ReadResult(Verdict.PRESENT if ok else Verdict.ABSENT)
        return ReadResult(Verdict.INCONCLUSIVE, "unknown_kind")

    def notify_opt_out(self, awb: str) -> bool:
        """Best-effort sync of customer STOP opt-out to the TMS."""
        try:
            r = self._client.post(f"/v1/shipments/{awb}/opt-out", json={}, headers=self._headers())
            return 200 <= r.status_code < 300
        except httpx.HTTPError:
            return False

    def list_open_ndr(self, page: int = 1, per_page: int = 50) -> dict:
        """Paginated NDR feed helper (GET /v1/ndr?status=open)."""
        r = self._get_with_retry("/v1/ndr", params={"status": "open", "page": page, "per_page": per_page})
        if r.status_code >= 400:
            raise TmsUnavailable(f"http_{r.status_code}")
        return r.json()
