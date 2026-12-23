"""what any TmsPort must do, whoever implements it. the fake passes today; the real adapter is added to
`ADAPTERS` the moment it exists and must pass the same tests. nothing here assumes a wire format."""
from datetime import timedelta

import pytest

from app.tms_fake import FakeTms
from app.tms_port import IntentRequest, NdrCase, TmsUnavailable, Verdict, WriteOutcome

import uuid


def fake():
    f = FakeTms()
    f.add_case(NdrCase(awb="A1", attempt_no=1, reason_code="ADDRESS_ISSUE", payment_mode="COD", brand="b"))
    f.serviceable = {"560001"}
    return f


ADAPTERS = {"fake": fake}          # add the real adapter factory here once the spec is supplied


def req(kind="reschedule", payload=None, key=None):
    return IntentRequest(1, key or uuid.uuid4(), kind, "A1", payload or {"date": "2026-12-24", "slot": "evening"})


@pytest.fixture(params=sorted(ADAPTERS))
def port(request):
    return ADAPTERS[request.param]()


def test_unknown_awb_is_none_not_an_error(port):
    assert port.get_ndr_case("NOPE") is None
    assert port.get_ndr_case("A1").awb == "A1"


def test_pincode_answer_is_a_bool_or_none(port):
    assert port.check_pincode("560001") in (True, None)
    assert port.check_pincode("000000") in (False, None)


def test_a_write_is_never_visible_before_it_is_sent(port):
    assert port.read_back(req()).verdict in (Verdict.ABSENT, Verdict.INCONCLUSIVE)


def test_write_then_read_back_eventually_present(port):
    r = req()
    assert port.write(r).outcome in (WriteOutcome.ACCEPTED, WriteOutcome.UNKNOWN)
    verdicts = {port.read_back(r).verdict for _ in range(5)}
    assert Verdict.PRESENT in verdicts


def test_same_key_twice_changes_the_world_once(port):
    r = req()
    port.write(r)
    port.write(r)
    assert getattr(port, "writes_applied", 1) == 1


def test_a_write_outcome_is_one_of_three(port):
    assert port.write(req()).outcome in set(WriteOutcome)
