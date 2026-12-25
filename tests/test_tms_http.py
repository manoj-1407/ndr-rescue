"""Unit tests for the real HttpTms adapter using httpx.MockTransport."""
import json
import uuid

import httpx
import pytest

from app.crypto import Secret
from app.tms_http import HttpTms
from app.tms_port import IntentRequest, TmsUnavailable, Verdict, WriteOutcome


def make_client(handler):
    return HttpTms(Secret("test-key"), base_url="https://tms.example", transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_get_ndr_case_parses_open_case_and_handles_empty():
    def h(req: httpx.Request):
        assert req.headers["authorization"] == "Bearer test-key"
        if req.url.params.get("awb") == "NOPE":
            return httpx.Response(200, json={"data": [], "total": 0, "next_page": None})
        return httpx.Response(200, json={
            "data": [{
                "ndr_id": "N1", "awb": "DLV1", "brand": "Wakefit", "reason_code": "ADDRESS_ISSUE",
                "attempt_no": 2, "payment_mode": "COD",
                "customer": {"name": "Asha", "phone": "9876543210", "preferred_language": "hi"},
                "address": {"line1": "108 Civil Lines", "city": "Mumbai", "pincode": "400013"},
                "status": "open",
            }]
        })

    c = make_client(h)
    assert c.get_ndr_case("NOPE") is None
    case = c.get_ndr_case("DLV1")
    assert case.awb == "DLV1" and case.attempt_no == 2 and case.preferred_language == "hi"
    assert case.pincode == "400013"


def test_get_ndr_case_retries_5xx_then_raises_unavailable():
    calls = 0

    def h(req: httpx.Request):
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"error": "flaky"})

    c = make_client(h)
    with pytest.raises(TmsUnavailable):
        c.get_ndr_case("DLV1")
    assert calls == 3


def test_check_pincode_maps_valid_serviceable_and_errors():
    def h(req: httpx.Request):
        if req.url.path.endswith("/400013"):
            return httpx.Response(200, json={"pincode": "400013", "valid": True, "serviceable": True})
        if req.url.path.endswith("/560001"):
            return httpx.Response(200, json={"pincode": "560001", "valid": True, "serviceable": False})
        return httpx.Response(503)

    c = make_client(h)
    assert c.check_pincode("400013") is True
    assert c.check_pincode("560001") is False
    assert c.check_pincode("999999") is None


def test_write_sends_idempotency_key_and_maps_outcomes():
    seen = {}

    def h(req: httpx.Request):
        seen["key"] = req.headers.get("idempotency-key")
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content)
        if req.url.path.endswith("/reattempt"):
            return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED"})
        if req.url.path.endswith("/address"):
            return httpx.Response(422, json={"error": {"code": "UNSERVICEABLE"}})
        return httpx.Response(500)

    c = make_client(h)
    iid = uuid.uuid4()
    res = c.write(IntentRequest(1, iid, "reschedule", "DLV1", {"date": "2026-12-26", "slot": "evening"}))
    assert res.outcome is WriteOutcome.ACCEPTED
    assert seen["key"] == str(iid) and seen["body"]["slot"] == "evening"

    rej = c.write(IntentRequest(1, iid, "address_update", "DLV1", {"line1": "1 Road", "landmark": "ATM", "pincode": "560001"}))
    assert rej.outcome is WriteOutcome.REJECTED and rej.error_code == "UNSERVICEABLE"

    unk = c.write(IntentRequest(1, iid, "rto", "DLV1", {}))
    assert unk.outcome is WriteOutcome.UNKNOWN and unk.status_code == 500


def test_read_back_verifies_all_four_kinds():
    def h(req: httpx.Request):
        awb = req.url.path.rsplit("/", 1)[-1]
        if awb == "R1":
            return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "evening"}})
        if awb == "A1":
            return httpx.Response(200, json={"status": "NDR", "address": {"line1": "Flat 302", "landmark": "SBI ATM", "pincode": "400013"}})
        if awb == "P1":
            return httpx.Response(200, json={"status": "NDR", "payment_mode": "PREPAID_PENDING", "timeline": [{"event": "PAYMENT_LINK_SENT"}]})
        if awb == "T1":
            return httpx.Response(200, json={"status": "RTO_CONFIRMED"})
        return httpx.Response(502)

    c = make_client(h)
    iid = uuid.uuid4()
    assert c.read_back(IntentRequest(1, iid, "reschedule", "R1", {"date": "2026-12-26", "slot": "evening"})).verdict is Verdict.PRESENT
    assert c.read_back(IntentRequest(1, iid, "reschedule", "R1", {"date": "2026-12-27", "slot": "evening"})).verdict is Verdict.ABSENT
    assert c.read_back(IntentRequest(1, iid, "address_update", "A1", {"line1": "Flat 302", "landmark": "SBI ATM", "pincode": "400013"})).verdict is Verdict.PRESENT
    assert c.read_back(IntentRequest(1, iid, "prepaid", "P1", {})).verdict is Verdict.PRESENT
    assert c.read_back(IntentRequest(1, iid, "rto", "T1", {})).verdict is Verdict.PRESENT
    assert c.read_back(IntentRequest(1, iid, "rto", "ERR", {})).verdict is Verdict.INCONCLUSIVE
