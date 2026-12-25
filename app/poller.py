"""Paginated TMS NDR feed poller (GET /v1/ndr?status=open&page=N&per_page=50).

The kick-off call noted that webhooks sometimes drop events, so polling complements webhooks.
Each ingested NDR goes through repo.create_case, which is idempotent on (tenant_id, awb, attempt_no).
"""
from __future__ import annotations

import logging

from . import repo

log = logging.getLogger("ndr.poller")


def poll_open_ndrs(conn, tenant_id: int, port, *, max_pages: int = 2, per_page: int = 50) -> dict:
    """Fetch up to `max_pages` of open NDR events and upsert them into `cases` for `tenant_id`."""
    list_fn = getattr(port, "list_open_ndr", None)
    if not callable(list_fn):
        return {"pages": 0, "seen": 0, "ingested": 0, "has_more": False}

    page = 1
    pages = 0
    seen = 0
    ingested = 0
    has_more = False

    while pages < max_pages:
        payload = list_fn(page=page, per_page=per_page)
        items = payload.get("data") or []
        pages += 1
        for row in items:
            awb = row.get("awb")
            if not awb:
                continue
            seen += 1
            cust = row.get("customer") or {}
            addr = row.get("address") or {}
            existed = conn.execute(
                "SELECT 1 FROM cases WHERE tenant_id = %s AND awb = %s AND attempt_no = %s",
                (tenant_id, awb, int(row.get("attempt_no") or 1)),
            ).fetchone()
            repo.create_case(
                conn,
                tenant_id,
                str(awb),
                str(row.get("reason_code") or "UNKNOWN"),
                str(row.get("payment_mode") or "COD"),
                int(row.get("attempt_no") or 1),
                contact={
                    "name": cust.get("name"),
                    "phone": cust.get("phone"),
                    "line1": addr.get("line1"),
                    "city": addr.get("city"),
                    "pincode": addr.get("pincode"),
                },
                brand=row.get("brand"),
                language=cust.get("preferred_language"),
            )
            if existed is None:
                ingested += 1
        nxt = payload.get("next_page")
        if nxt is None or not items:
            has_more = False
            break
        page = int(nxt)
        has_more = True

    conn.commit()
    log.info("polled ndr feed tenant=%s pages=%s seen=%s ingested=%s", tenant_id, pages, seen, ingested)
    return {"pages": pages, "seen": seen, "ingested": ingested, "has_more": has_more}
