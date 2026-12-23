import logging
import random
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app import jobs, metrics, repo
from app.executor import Executor, escalate_orphans
from app.jobs import RetryPolicy
from app.states import State
from app.tms_fake import FakeTms
from app.tms_port import IntentRequest
from app.worker import Retryable, Worker
from tests.test_repo import in_threads, new_case

WINDOW = timedelta(minutes=30)
ADDRESS = {"line1": "flat 12 shivaji nagar", "pincode": "411021"}


def make(conn, fake, window=WINDOW, max_reconcile=3, shift=timedelta(0), awb="AWB1", kind="address_update"):
    t, cid = new_case(conn, awb=awb)
    iid = repo.confirm_and_create_intent(conn, t, cid, kind, ADDRESS)
    conn.commit()
    ex = Executor(lambda tenant: fake, window, max_reconcile, now=lambda: datetime.now(timezone.utc) + shift)
    return ex, t, cid, iid


def intent(conn, t, iid):
    conn.commit()
    return repo.get_intent(conn, t, iid)


def case_state(conn, cid):
    conn.commit()
    return conn.execute("SELECT state FROM cases WHERE id = %s", (cid,)).fetchone()["state"]


def kinds(conn, t, cid):
    conn.commit()
    return [e["kind"] for e in repo.timeline(conn, t, cid)]


# ---- the happy path and the lost-response family ------------------------------------------------

def test_write_then_read_back_confirms(conn):
    fake = FakeTms()
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "confirmed"
    it = intent(conn, t, iid)
    assert it["confirmed_via"] == "readback" and it["attempts"] == 1
    assert case_state(conn, cid) == "resolved"
    assert fake.write_calls == [str(iid)] and fake.writes_applied == 1
    ks = kinds(conn, t, cid)
    assert ks[ks.index("intent_sent"):] == ["intent_sent", "intent_write_acked", "intent_readback", "intent_confirmed", "state_change"]
    assert metrics.intent_outcomes(conn, t)["rescued"] == 1


def test_a_2xx_alone_never_confirms(conn):
    fake = FakeTms(visible_after_reads=99)               # accepted, never visible
    ex, t, cid, iid = make(conn, fake, max_reconcile=2)
    with pytest.raises(Retryable):
        ex.run(conn, t, iid)
    assert intent(conn, t, iid)["status"] == "sent" and intent(conn, t, iid)["write_ack_at"] is not None
    assert metrics.intent_outcomes(conn, t)["rescued"] == 0


def test_lost_response_after_a_successful_write_is_confirmed_without_writing_again(conn):
    fake = FakeTms(write_plan=["lost_response"])
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "confirmed"
    assert len(fake.write_calls) == 1 and fake.writes_applied == 1
    assert "intent_unknown" in kinds(conn, t, cid)


def test_http_500_after_the_write_is_not_a_failure(conn):
    fake = FakeTms(write_plan=["error_after"])
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "confirmed"
    assert len(fake.write_calls) == 1 and fake.writes_applied == 1
    assert intent(conn, t, iid)["status"] != "failed"


def test_http_500_before_the_write_is_retried_with_the_same_key_inside_the_window(conn):
    fake = FakeTms(write_plan=["error_before", "ok"])
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "confirmed"
    assert fake.write_calls == [str(iid), str(iid)]       # same idempotency key both times
    assert fake.writes_applied == 1
    assert intent(conn, t, iid)["attempts"] == 2


def test_throttling_is_treated_like_any_unknown(conn):
    fake = FakeTms(write_plan=["throttled", "ok"])
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "confirmed"


def test_a_definitive_rejection_fails_the_intent_and_returns_to_the_customer(conn):
    fake = FakeTms(write_plan=["reject"])
    ex, t, cid, iid = make(conn, fake)
    assert ex.run(conn, t, iid) == "failed"
    assert case_state(conn, cid) == "collecting"
    assert len(fake.write_calls) == 1 and fake.read_calls == []
    assert metrics.intent_outcomes(conn, t)["failed"] == 1 and metrics.intent_outcomes(conn, t)["rescued"] == 0


# ---- read-back failures ------------------------------------------------------------------------

def test_read_back_timeout_preserves_the_unknown_state_and_can_resume(conn):
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout"])
    ex, t, cid, iid = make(conn, fake)
    with pytest.raises(Retryable):
        ex.run(conn, t, iid)
    assert intent(conn, t, iid)["status"] == "unknown" and case_state(conn, cid) == "uncertain"
    assert intent(conn, t, iid)["reconcile_attempts"] == 1
    assert metrics.intent_outcomes(conn, t) | {} == metrics.intent_outcomes(conn, t)
    assert metrics.intent_outcomes(conn, t)["rescued"] == 0 and metrics.intent_outcomes(conn, t)["unconfirmed"] == 1
    assert ex.run(conn, t, iid) == "confirmed"            # the next run resumes, it does not start over
    assert len(fake.write_calls) == 1


def test_eventual_consistency_waits_instead_of_rewriting(conn):
    fake = FakeTms(visible_after_reads=2)
    ex, t, cid, iid = make(conn, fake, max_reconcile=5)
    for _ in range(2):
        with pytest.raises(Retryable):
            ex.run(conn, t, iid)
    assert ex.run(conn, t, iid) == "confirmed"
    assert len(fake.write_calls) == 1 and fake.writes_applied == 1


def test_exhausted_reconciliation_goes_to_a_person_and_is_visible(conn):
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout"] * 10)
    ex, t, cid, iid = make(conn, fake, max_reconcile=3)
    for _ in range(2):
        with pytest.raises(Retryable):
            ex.run(conn, t, iid)
    assert ex.run(conn, t, iid) == "needs_review"
    assert case_state(conn, cid) == "escalated"
    assert "intent_needs_review" in kinds(conn, t, cid)
    out = metrics.intent_outcomes(conn, t)
    assert out["needs_review"] == 1 and out["rescued"] == 0
    assert len(fake.write_calls) == 1 and fake.writes_applied == 1     # no blind retry on the way


def test_the_last_job_attempt_escalates_instead_of_dying_with_an_unknown_intent(conn):
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout"] * 3)
    ex, t, cid, iid = make(conn, fake, max_reconcile=50)
    assert ex.run(conn, t, iid, last_attempt=True) == "needs_review"


# ---- the idempotency window ----------------------------------------------------------------------

def test_expired_window_means_no_retry_and_a_person_decides(conn):
    fake = FakeTms(write_plan=["error_before"])
    ex, t, cid, iid = make(conn, fake, shift=timedelta(hours=2))       # the clock has moved past the window
    assert ex.run(conn, t, iid) == "needs_review"
    assert len(fake.write_calls) == 1
    assert intent(conn, t, iid)["review_reason"] == "window_expired"


def test_unknown_window_means_no_automatic_retry_after_absent(conn):
    fake = FakeTms(write_plan=["error_before"])
    ex, t, cid, iid = make(conn, fake, window=None)
    assert ex.run(conn, t, iid) == "needs_review"
    assert len(fake.write_calls) == 1 and intent(conn, t, iid)["review_reason"] == "window_unknown"


def test_a_forgotten_key_would_duplicate_so_the_executor_must_not_retry(conn):
    fake = FakeTms(write_plan=["error_before"])
    fake.expire_keys()
    ex, t, cid, iid = make(conn, fake, shift=timedelta(hours=2))
    ex.run(conn, t, iid)
    assert fake.writes_applied == 0 and len(fake.write_calls) == 1


# ---- duplicates and concurrency ------------------------------------------------------------------

def test_rerunning_a_finished_intent_does_nothing(conn):
    fake = FakeTms()
    ex, t, cid, iid = make(conn, fake)
    ex.run(conn, t, iid)
    before = kinds(conn, t, cid)
    for _ in range(3):
        assert ex.run(conn, t, iid) == "confirmed"
    assert kinds(conn, t, cid) == before and len(fake.write_calls) == 1


def test_a_crash_after_sent_resumes_with_a_read_back_not_a_second_write(conn):
    fake = FakeTms()
    ex, t, cid, iid = make(conn, fake)
    repo.begin_send(conn, t, iid)                        # the previous worker got this far, then died
    fake._apply(str(iid))                                # and the write did reach the tms
    conn.commit()
    assert ex.run(conn, t, iid) == "confirmed"
    assert fake.write_calls == [] and fake.writes_applied == 1


def test_concurrent_workers_on_one_intent_confirm_once(conn):
    for i in range(15):
        fake = FakeTms(write_plan=["lost_response"])
        ex, t, cid, iid = make(conn, fake, awb=f"C{i}")

        def go(c):
            try:
                return ex.run(c, t, iid)
            except Retryable:
                return "retry"

        res = in_threads([go, go, go])
        assert not [r for r in res if isinstance(r, Exception)], res
        final = ex.run(conn, t, iid)
        assert final == "confirmed"
        assert fake.writes_applied == 1
        assert kinds(conn, t, cid).count("intent_confirmed") == 1


def test_concurrent_workers_after_an_early_500_still_apply_the_write_once(conn):
    for i in range(10):
        fake = FakeTms(write_plan=["error_before"])
        ex, t, cid, iid = make(conn, fake, awb=f"D{i}")
        in_threads([lambda c: _safe(ex, c, t, iid)] * 3)
        assert ex.run(conn, t, iid) == "confirmed"
        assert fake.writes_applied == 1, fake.write_calls
        assert set(fake.write_calls) == {str(iid)}


def _safe(ex, c, t, iid):
    try:
        return ex.run(c, t, iid)
    except Retryable:
        return "retry"


# ---- through the real worker and queue -----------------------------------------------------------

FAST = RetryPolicy(base=timedelta(milliseconds=1), cap=timedelta(milliseconds=5))


def test_the_job_queue_drives_an_intent_to_confirmation_across_retries(conn):
    import time
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout", "timeout"])
    ex, t, cid, iid = make(conn, fake, max_reconcile=10)
    w = Worker("w", {"execute_intent": ex.handle}, FAST, timedelta(seconds=30), rng=random.Random(0))
    for _ in range(20):
        w.run_once()
        time.sleep(0.01)
    assert intent(conn, t, iid)["status"] == "confirmed"
    j = conn.execute("SELECT status, attempts FROM jobs WHERE dedupe_key = %s", (f"execute_intent:{iid}",)).fetchone()
    assert j == {"status": "succeeded", "attempts": 3}
    assert fake.writes_applied == 1


def test_a_job_on_its_last_attempt_ends_in_needs_review_not_dead(conn):
    import time
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout"] * 30)
    ex, t, cid, iid = make(conn, fake, max_reconcile=100)
    w = Worker("w", {"execute_intent": ex.handle}, FAST, timedelta(seconds=30), rng=random.Random(0))
    for _ in range(12):
        w.run_once()
        time.sleep(0.01)
    assert intent(conn, t, iid)["status"] == "needs_review"
    assert conn.execute("SELECT status FROM jobs WHERE dedupe_key = %s", (f"execute_intent:{iid}",)).fetchone()["status"] == "succeeded"
    assert not jobs.dead_jobs(conn, t)


def test_a_dead_job_cannot_leave_its_intent_unresolved(conn):
    fake = FakeTms()
    ex, t, cid, iid = make(conn, fake)
    repo.begin_send(conn, t, iid)
    conn.execute("UPDATE jobs SET status = 'dead', finished_at = now(), last_error_code = 'lease_expired' WHERE tenant_id = %s", (t,))
    conn.commit()
    assert escalate_orphans(conn) == 1
    conn.commit()
    assert intent(conn, t, iid)["status"] == "needs_review" and intent(conn, t, iid)["review_reason"] == "job_dead"
    assert escalate_orphans(conn) == 0


# ---- privacy -------------------------------------------------------------------------------------

def test_requests_hide_their_payload_and_nothing_personal_reaches_logs_or_events(conn, caplog):
    req = IntentRequest(1, __import__("uuid").uuid4(), "address_update", "AWB1", ADDRESS)
    assert "shivaji" not in repr(req) and "411021" not in repr(req) and "shivaji" not in str(req)
    fake = FakeTms(write_plan=["lost_response"], read_plan=["timeout"])
    ex, t, cid, iid = make(conn, fake)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(Retryable):
            ex.run(conn, t, iid)
        ex.run(conn, t, iid)
    blob = caplog.text + repr(repo.timeline(conn, t, cid))
    for needle in ("shivaji", "411021", "flat 12"):
        assert needle not in blob
    assert caplog.records


def test_an_adapter_that_raises_is_treated_as_unknown_never_as_failed(conn):
    class Boom(FakeTms):
        def write(self, request):
            raise ConnectionError("flat 12 shivaji nagar 411021")

    fake = Boom()
    ex, t, cid, iid = make(conn, fake, window=None)
    assert ex.run(conn, t, iid) == "needs_review"
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "intent_unknown"][0]["data"]
    assert ev["error_code"] == "ConnectionError" and "shivaji" not in repr(ev)
