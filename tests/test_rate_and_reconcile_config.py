import random
from datetime import timedelta

import pytest

from app.config import load_reconcile
from app.jobs import RetryPolicy
from app.rate_limit import Bucket, RateLimited
from app.tms_fake import FakeTms
from app.tms_port import IntentRequest, NdrCase, TmsUnavailable, Verdict, WriteOutcome
import uuid


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def req():
    return IntentRequest(1, uuid.uuid4(), "reschedule", "AWB", {"date": "2026-12-24"})


def test_provisional_reconcile_settings_are_the_ones_the_owner_set():
    r = load_reconcile({})
    assert (r.max_attempts, r.backoff_base, r.backoff_cap) == (5, timedelta(seconds=5), timedelta(seconds=60))
    assert r.tms_requests_per_minute == 30 and r.issues == ()


def test_reconcile_settings_are_configurable_and_validated():
    r = load_reconcile({"RECONCILE_MAX_ATTEMPTS": "8", "RECONCILE_BACKOFF_BASE_SECONDS": "2",
                        "RECONCILE_BACKOFF_CAP_SECONDS": "30", "TMS_REQUESTS_PER_MINUTE": "10"})
    assert (r.max_attempts, r.backoff_base.total_seconds(), r.backoff_cap.total_seconds(), r.tms_requests_per_minute) == (8, 2, 30, 10)
    bad = load_reconcile({"RECONCILE_MAX_ATTEMPTS": "0", "RECONCILE_BACKOFF_BASE_SECONDS": "x",
                          "RECONCILE_BACKOFF_CAP_SECONDS": "1", "TMS_REQUESTS_PER_MINUTE": "-3"})
    assert {i.name for i in bad.issues} >= {"RECONCILE_MAX_ATTEMPTS", "RECONCILE_BACKOFF_BASE_SECONDS", "TMS_REQUESTS_PER_MINUTE"}
    assert bad.max_attempts == 5                         # a bad value falls back to the provisional one, visibly
    swapped = load_reconcile({"RECONCILE_BACKOFF_BASE_SECONDS": "90", "RECONCILE_BACKOFF_CAP_SECONDS": "10"})
    assert [i.name for i in swapped.issues] == ["RECONCILE_BACKOFF_CAP_SECONDS"]


def test_backoff_follows_the_provisional_shape():
    policy = RetryPolicy(base=timedelta(seconds=5), cap=timedelta(seconds=60))
    rng = random.Random(3)
    for attempt, ceiling in [(1, 5), (2, 10), (3, 20), (4, 40), (5, 60), (9, 60)]:
        for _ in range(100):
            w = policy.delay(attempt, rng).total_seconds()
            assert ceiling * 0.5 <= w <= ceiling


def test_bucket_allows_the_budget_then_waits_for_refill():
    c = Clock()
    b = Bucket(30, c.now, c.sleep)
    assert all(b.acquire(0) for _ in range(30))
    assert b.acquire(0) is False
    assert b.acquire(5) is True and c.slept and 1.9 < c.slept[0] < 2.1     # 30/min is one token per 2s


def test_a_burst_never_exceeds_the_rate_over_a_minute():
    c = Clock()
    b = Bucket(30, c.now, c.sleep)
    done = 0
    while c.t < 60:
        if b.acquire(60):
            done += 1
        if done > 200:
            break
    assert done <= 30 + 30 + 1


def test_buckets_are_per_tenant():
    c = Clock()
    fake = FakeTms()
    limited = RateLimited(lambda t: fake, 2, max_wait=0, clock=c.now, sleep=c.sleep)
    a, b = limited(1), limited(2)
    assert [a.write(req()).outcome for _ in range(3)] == [WriteOutcome.ACCEPTED] * 2 + [WriteOutcome.UNKNOWN]
    assert b.write(req()).outcome is WriteOutcome.ACCEPTED


def test_a_throttled_write_is_unknown_and_never_sent():
    c = Clock()
    fake = FakeTms()
    p = RateLimited(lambda t: fake, 1, max_wait=0, clock=c.now, sleep=c.sleep)(1)
    p.write(req())
    res = p.write(req())
    assert res.outcome is WriteOutcome.UNKNOWN and res.status_code == 429 and res.error_code == "rate_limited_local"
    assert len(fake.write_calls) == 1                    # the second one never left


def test_a_throttled_read_is_inconclusive_not_absent():
    c = Clock()
    p = RateLimited(lambda t: FakeTms(), 1, max_wait=0, clock=c.now, sleep=c.sleep)(1)
    p.read_back(req())
    assert p.read_back(req()).verdict is Verdict.INCONCLUSIVE


def test_get_ndr_case_and_check_pincode_share_the_bucket():
    c = Clock()
    fake = FakeTms()
    fake.add_case(NdrCase(awb="A1", attempt_no=1, reason_code="ADDRESS_ISSUE", payment_mode="COD"))
    fake.serviceable = {"560001"}
    p = RateLimited(lambda t: fake, 2, max_wait=0, clock=c.now, sleep=c.sleep)(1)
    assert p.get_ndr_case("A1").awb == "A1"
    assert p.check_pincode("560001") is True
    with pytest.raises(TmsUnavailable):
        p.get_ndr_case("A1")
    assert p.check_pincode("560001") is None
    assert fake.pincode_calls == ["560001"]
