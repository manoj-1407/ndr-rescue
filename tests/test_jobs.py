import random
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app import jobs, repo
from app.jobs import BadJob, JobNotFound, LeaseLost, RetryPolicy
from tests.test_repo import PAYLOAD, in_threads, new_case

T0 = datetime.now(timezone.utc) + timedelta(minutes=1)   # relative: jobs are created at the real now()
LEASE = timedelta(seconds=30)
POLICY = RetryPolicy(base=timedelta(seconds=10), cap=timedelta(minutes=5))


@pytest.fixture
def tenant(conn):
    t = repo.ensure_tenant(conn, "ka")
    other = repo.ensure_tenant(conn, "kb")
    conn.commit()
    return t, other


def enq(conn, t, key="k", kind="purge_pii", max_attempts=3, **kw):
    j = jobs.enqueue(conn, t, kind, kw.pop("payload", {}), dedupe_key=key, max_attempts=max_attempts, **kw)
    conn.commit()
    return j


def row(conn, t, j):
    conn.commit()
    return jobs.get(conn, t, j)


# ---- enqueue -------------------------------------------------------------------------------------

def test_enqueue_is_idempotent_per_tenant(conn, tenant):
    a, b = tenant
    j1, j2 = enq(conn, a, "same"), enq(conn, a, "same")
    assert j1 == j2
    assert enq(conn, b, "same") != j1  # another tenant's key space is separate
    assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 2


@pytest.mark.parametrize("payload", [
    {"phone": "9876543210"}, {"note": "call ramesh"}, {"intent_id": "not-a-uuid"}, {"n": 5},
    {"intent id": str(uuid.uuid4())},
])
def test_payloads_can_only_hold_uuid_references(conn, tenant, payload):
    with pytest.raises(BadJob):
        jobs.enqueue(conn, tenant[0], "execute_intent", payload, dedupe_key="x", max_attempts=1)


def test_unknown_kind_and_zero_attempts_are_refused(conn, tenant):
    with pytest.raises(BadJob):
        jobs.enqueue(conn, tenant[0], "mystery", {}, dedupe_key="x", max_attempts=1)
    with pytest.raises(BadJob):
        jobs.enqueue(conn, tenant[0], "purge_pii", {}, dedupe_key="x", max_attempts=0)


def test_a_job_exists_if_and_only_if_its_intent_committed(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.rollback()
    assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 0
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    j = conn.execute("SELECT * FROM jobs").fetchall()
    assert len(j) == 1 and j[0]["payload"] == {"intent_id": str(iid)} and j[0]["tenant_id"] == t
    assert j[0]["kind"] == "execute_intent" and j[0]["case_id"] == cid


def test_the_database_refuses_a_running_job_without_a_lease(conn, tenant):
    j = enq(conn, tenant[0])
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", (j,))


# ---- claiming ------------------------------------------------------------------------------------

def test_claim_returns_the_job_with_its_tenant_and_a_lease(conn, tenant):
    a, b = tenant
    ja = enq(conn, a, "a")
    job = jobs.claim(conn, "w1", LEASE)
    conn.commit()
    assert (job.id, job.tenant_id, job.attempts) == (ja, a, 1)
    r = row(conn, a, ja)
    assert r["status"] == "running" and r["locked_by"] == "w1" and r["lease_expires_at"] > r["created_at"]
    assert jobs.claim(conn, "w2", LEASE) is None


def test_oldest_due_job_first_and_future_jobs_wait(conn, tenant):
    a, _ = tenant
    later = enq(conn, a, "later", available_at=T0 + timedelta(hours=1))
    early = enq(conn, a, "early", available_at=T0 - timedelta(minutes=5))
    mid = enq(conn, a, "mid", available_at=T0 - timedelta(minutes=1))
    for want in (early, mid):
        job = jobs.claim(conn, "w", LEASE, now=T0)
        assert job.id == want
        jobs.complete(conn, a, job.id, job.lease_token)
    assert jobs.claim(conn, "w", LEASE, now=T0) is None
    assert jobs.claim(conn, "w", LEASE, now=T0 + timedelta(hours=1)).id == later


def test_parallel_workers_claim_each_job_exactly_once(conn, tenant):
    a, b = tenant
    ids = {enq(conn, a if i % 2 else b, f"k{i}") for i in range(30)}

    def worker(c):
        mine = []
        while (j := jobs.claim(c, "w", LEASE)) is not None:
            mine.append(j.id)
            c.commit()
        return mine

    res = in_threads([worker] * 6)
    claimed = [i for r in res for i in r]
    assert sorted(claimed) == sorted(ids), "every job claimed, none twice"


def test_claim_boundary_each_job_carries_only_its_own_tenant(conn, tenant):
    a, b = tenant
    ja, jb = enq(conn, a, "a"), enq(conn, b, "b")
    got = {}
    while (j := jobs.claim(conn, "w", LEASE)) is not None:
        got[j.id] = j.tenant_id
    conn.commit()
    assert got == {ja: a, jb: b}
    with pytest.raises(JobNotFound):                       # the other tenant cannot touch it
        jobs.get(conn, b, ja)


# ---- leases and fencing --------------------------------------------------------------------------

def test_expired_lease_is_reclaimed_and_a_live_one_is_not(conn, tenant):
    a, _ = tenant
    j = enq(conn, a)
    first = jobs.claim(conn, "w1", LEASE, now=T0)
    conn.commit()
    assert jobs.claim(conn, "w2", LEASE, now=T0 + LEASE - timedelta(seconds=1)) is None
    second = jobs.claim(conn, "w2", LEASE, now=T0 + LEASE + timedelta(seconds=1))
    conn.commit()
    assert second.id == j and second.attempts == 2 and second.lease_token != first.lease_token
    assert row(conn, a, j)["locked_by"] == "w2"


def test_a_worker_that_lost_its_lease_cannot_finish_or_fail_the_job(conn, tenant):
    a, _ = tenant
    j = enq(conn, a)
    old = jobs.claim(conn, "w1", LEASE, now=T0)
    new = jobs.claim(conn, "w2", LEASE, now=T0 + timedelta(minutes=5))
    conn.commit()
    with pytest.raises(LeaseLost):
        jobs.complete(conn, a, j, old.lease_token)
    with pytest.raises(LeaseLost):
        jobs.fail(conn, a, j, old.lease_token, "x", retryable=True, policy=POLICY, rng=random.Random(1))
    with pytest.raises(LeaseLost):
        jobs.heartbeat(conn, a, j, old.lease_token, LEASE)
    conn.rollback()
    jobs.complete(conn, a, j, new.lease_token)
    assert row(conn, a, j)["status"] == "succeeded"
    with pytest.raises(LeaseLost):                         # a finished job cannot be finished again
        jobs.complete(conn, a, j, new.lease_token)


def test_heartbeat_extends_the_lease(conn, tenant):
    a, _ = tenant
    j = enq(conn, a)
    job = jobs.claim(conn, "w1", LEASE, now=T0)
    jobs.heartbeat(conn, a, j, job.lease_token, LEASE, now=T0 + timedelta(seconds=25))
    conn.commit()
    assert jobs.claim(conn, "w2", LEASE, now=T0 + timedelta(seconds=40)) is None
    assert jobs.claim(conn, "w2", LEASE, now=T0 + timedelta(seconds=56)) is not None


# ---- retry ---------------------------------------------------------------------------------------

def test_retryable_failure_requeues_with_backoff_and_jitter(conn, tenant):
    a, _ = tenant
    j = enq(conn, a, max_attempts=5)
    waits = []
    now = T0
    for attempt in range(1, 5):
        job = jobs.claim(conn, "w", LEASE, now=now)
        assert job.attempts == attempt
        assert jobs.fail(conn, a, j, job.lease_token, "Boom", retryable=True, policy=POLICY,
                         rng=random.Random(attempt), now=now) == "queued"
        r = row(conn, a, j)
        waits.append(r["available_at"] - now)
        assert r["status"] == "queued" and r["last_error_code"] == "Boom" and r["lease_token"] is None
        now = r["available_at"]
    ceilings = [POLICY.base * 2 ** i for i in range(4)]
    for w, c in zip(waits, ceilings):
        assert c * 0.5 <= w <= c
    assert waits[3] > waits[0]


def test_backoff_is_capped_and_jitter_actually_varies():
    rng = random.Random(7)
    big = [POLICY.delay(30, rng) for _ in range(50)]
    assert max(big) <= POLICY.cap and min(big) >= POLICY.cap * 0.5
    assert len({d for d in big}) > 40


def test_retries_are_bounded_and_exhaustion_is_visible_to_operators(conn):
    t, cid = new_case(conn)
    j = enq(conn, t, case_id=cid, max_attempts=2)
    now = T0
    for n in (1, 2):
        job = jobs.claim(conn, "w", LEASE, now=now)
        outcome = jobs.fail(conn, t, j, job.lease_token, "Timeout", retryable=True, policy=POLICY,
                            rng=random.Random(0), now=now)
        now += timedelta(hours=1)
    assert outcome == "dead"
    assert jobs.claim(conn, "w", LEASE, now=now) is None
    conn.commit()
    dead = jobs.dead_jobs(conn, t)
    assert [(d["id"], d["attempts"], d["last_error_code"]) for d in dead] == [(j, 2, "Timeout")]
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "job_dead"]
    assert len(ev) == 1 and ev[0]["data"]["job_id"] == str(j) and ev[0]["data"]["error_code"] == "Timeout"


def test_permanent_failure_is_dead_at_once(conn, tenant):
    a, _ = tenant
    j = enq(conn, a, max_attempts=9)
    job = jobs.claim(conn, "w", LEASE)
    assert jobs.fail(conn, a, j, job.lease_token, "Permanent", retryable=False, policy=POLICY, rng=random.Random(0)) == "dead"


def test_error_codes_cannot_smuggle_data(conn, tenant):
    a, _ = tenant
    j = enq(conn, a)
    job = jobs.claim(conn, "w", LEASE)
    jobs.fail(conn, a, j, job.lease_token, "failed for 9876543210 ramesh", retryable=False, policy=POLICY, rng=random.Random(0))
    assert row(conn, a, j)["last_error_code"] == "handler_error"


def test_a_crashing_worker_cannot_loop_a_job_forever(conn):
    t, cid = new_case(conn)
    j = enq(conn, t, case_id=cid, max_attempts=2)
    now = T0
    for _ in range(2):                                      # two workers claim it and die
        assert jobs.claim(conn, "w", LEASE, now=now).id == j
        conn.commit()
        now += timedelta(minutes=10)
    assert jobs.claim(conn, "w", LEASE, now=now) is None    # lease expired after the last attempt: not run again
    conn.commit()
    r = row(conn, t, j)
    assert r["status"] == "dead" and r["last_error_code"] == "lease_expired"
    assert [e for e in repo.timeline(conn, t, cid) if e["kind"] == "job_dead"]


# ---- tenancy -------------------------------------------------------------------------------------

@pytest.mark.parametrize("call", [
    lambda c, b, j, tok: jobs.get(c, b, j),
    lambda c, b, j, tok: jobs.complete(c, b, j, tok),
    lambda c, b, j, tok: jobs.fail(c, b, j, tok, "x", retryable=False, policy=POLICY, rng=random.Random(0)),
    lambda c, b, j, tok: jobs.heartbeat(c, b, j, tok, LEASE),
])
def test_foreign_tenant_cannot_see_or_settle_a_job(conn, tenant, call):
    a, b = tenant
    j = enq(conn, a)
    job = jobs.claim(conn, "w", LEASE)
    conn.commit()
    with pytest.raises(JobNotFound):
        call(conn, b, j, job.lease_token)
    conn.rollback()
    assert row(conn, a, j)["status"] == "running"
    assert jobs.dead_jobs(conn, b) == []


def test_follow_up_calls_use_the_claimed_tenant_and_reject_the_other(conn):
    ta, ca = new_case(conn, "A", tenant_key="ka")
    tb, cb = new_case(conn, "B", tenant_key="kb")
    ia = repo.confirm_and_create_intent(conn, ta, ca, "reschedule", PAYLOAD)
    repo.confirm_and_create_intent(conn, tb, cb, "rto", {})
    conn.commit()
    seen = {}
    while (j := jobs.claim(conn, "w", LEASE)) is not None:
        seen[j.payload["intent_id"]] = j.tenant_id
    conn.commit()
    assert seen[str(ia)] == ta
    assert repo.begin_send(conn, seen[str(ia)], ia) is True
    with pytest.raises(repo.IntentNotFound):
        repo.begin_send(conn, tb, ia)


# ---- write idempotency ---------------------------------------------------------------------------

def test_begin_send_moves_once_and_a_rerun_is_told_to_read_back(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    assert repo.begin_send(conn, t, iid) is True
    assert repo.begin_send(conn, t, iid) is False         # second run: never write again before a read-back
    conn.commit()
    r = conn.execute("SELECT status, attempts, sent_at FROM intents WHERE id = %s", (iid,)).fetchone()
    assert r["status"] == "sent" and r["attempts"] == 1 and r["sent_at"] is not None
    assert len([e for e in repo.timeline(conn, t, cid) if e["kind"] == "intent_sent"]) == 1


def test_every_job_function_takes_the_tenant_second_except_claim():
    import inspect
    for name, f in inspect.getmembers(jobs, inspect.isfunction):
        if name.startswith("_") or f.__module__ != jobs.__name__ or name == "claim":
            continue
        assert list(inspect.signature(f).parameters)[1] == "tenant_id", name
