import logging
import random
import threading
import time
from datetime import timedelta

import pytest

from app import db, jobs, repo
from app.jobs import RetryPolicy
from app.states import State
from app.worker import Permanent, Retryable, Worker, purge_pii_handler
from tests.test_repo import in_threads
from tests.test_messages import LINE1, NAME, PHONE, full_case

FAST = RetryPolicy(base=timedelta(milliseconds=1), cap=timedelta(milliseconds=5))
LEASE = timedelta(seconds=30)


def worker(handlers, lease=LEASE, wid="w1"):
    return Worker(wid, handlers, FAST, lease, rng=random.Random(1))


@pytest.fixture
def t(conn):
    x = repo.ensure_tenant(conn, "ka")
    conn.commit()
    return x


def enq(conn, t, key="k", kind="purge_pii", n=3, **kw):
    j = jobs.enqueue(conn, t, kind, {}, dedupe_key=key, max_attempts=n, **kw)
    conn.commit()
    return j


def fc(conn):
    """full_case also queues the execute_intent job its write created; these tests are about other jobs."""
    out = full_case(conn)
    conn.execute("UPDATE jobs SET status = 'succeeded', finished_at = now() WHERE kind = 'execute_intent'")
    conn.commit()
    return out


def status(conn, t, j):
    conn.commit()
    return jobs.get(conn, t, j)


def test_success_commits_the_handlers_effects_with_the_completion(conn, t):
    j = enq(conn, t)

    def h(c, job):
        c.execute("INSERT INTO tenants (key_hash) VALUES ('made-by-handler')")

    assert worker({"purge_pii": h}).run_once() is True
    assert status(conn, t, j)["status"] == "succeeded"
    assert conn.execute("SELECT count(*) AS n FROM tenants WHERE key_hash = 'made-by-handler'").fetchone()["n"] == 1
    assert worker({"purge_pii": h}).run_once() is False


def test_a_handler_that_fails_leaves_none_of_its_effects(conn, t):
    j = enq(conn, t)

    def h(c, job):
        c.execute("INSERT INTO tenants (key_hash) VALUES ('half-done')")
        raise Retryable("temporary")

    worker({"purge_pii": h}).run_once()
    r = status(conn, t, j)
    assert r["status"] == "queued" and r["attempts"] == 1 and r["last_error_code"] == "Retryable"
    assert conn.execute("SELECT count(*) AS n FROM tenants WHERE key_hash = 'half-done'").fetchone()["n"] == 0


def test_retry_exhaustion_ends_dead_and_visible(conn):
    tt, cid, _, _ = fc(conn)
    j = enq(conn, tt, n=3, case_id=cid)

    def h(c, job):
        raise Retryable()

    w = worker({"purge_pii": h})
    for _ in range(20):
        w.run_once()
        time.sleep(0.01)
    r = status(conn, tt, j)
    assert (r["status"], r["attempts"], r["last_error_code"]) == ("dead", 3, "Retryable")
    assert [d["id"] for d in jobs.dead_jobs(conn, tt)] == [j]
    assert [e for e in repo.timeline(conn, tt, cid) if e["kind"] == "job_dead"]


def test_permanent_error_and_missing_handler_go_dead_immediately(conn, t):
    p = enq(conn, t, "p")
    m = enq(conn, t, "m", kind="followup")

    def h(c, job):
        raise Permanent()

    w = worker({"purge_pii": h})
    w.run_once(); w.run_once()
    assert (status(conn, t, p)["status"], status(conn, t, p)["attempts"]) == ("dead", 1)
    assert (status(conn, t, m)["status"], status(conn, t, m)["last_error_code"]) == ("dead", "no_handler")


def test_crash_after_claim_is_picked_up_after_the_lease(conn, t):
    j = enq(conn, t)
    dead_worker = jobs.claim(conn, "crashed", timedelta(milliseconds=50))   # claimed, committed, never finished
    conn.commit()
    ran = []
    w = worker({"purge_pii": lambda c, job: ran.append(job.attempts)})
    assert w.run_once() is False                                            # lease still live
    time.sleep(0.12)
    assert w.run_once() is True
    assert ran == [2] and status(conn, t, j)["status"] == "succeeded"


def test_a_slow_worker_whose_lease_was_stolen_loses_its_effects(conn, t):
    j = enq(conn, t)

    def slow(c, job):
        c.execute("INSERT INTO tenants (key_hash) VALUES ('zombie-effect')")
        other = db.connect()
        try:                                                                 # someone else takes the job meanwhile
            other.execute("UPDATE jobs SET lease_expires_at = now() - interval '1 second' WHERE id = %s", (job.id,))
            other.commit()
            assert jobs.claim(other, "thief", LEASE) is not None
            other.commit()
        finally:
            other.close()

    worker({"purge_pii": slow}).run_once()
    r = status(conn, t, j)
    assert r["status"] == "running" and r["locked_by"] == "thief"
    assert conn.execute("SELECT count(*) AS n FROM tenants WHERE key_hash = 'zombie-effect'").fetchone()["n"] == 0


def test_duplicate_runs_of_a_purge_job_do_one_purge(conn):
    tt, cid, conv, _ = fc(conn)
    a = enq(conn, tt, "one", case_id=cid)
    b = enq(conn, tt, "two", case_id=cid)           # a duplicate that slipped past dedupe
    w = worker({"purge_pii": purge_pii_handler})
    w.run_once(); w.run_once()
    assert status(conn, tt, a)["status"] == status(conn, tt, b)["status"] == "succeeded"
    assert len([e for e in repo.timeline(conn, tt, cid) if e["kind"] == "pii_purged"]) == 1
    assert enq(conn, tt, "one", case_id=cid) == a    # and the same key never queues a third


def test_purge_job_on_a_live_case_fails_without_touching_it(conn):
    tt, cid, conv = None, None, None
    from tests.test_messages import make_case
    tt, cid, conv = make_case(conn)
    repo.add_message(conn, tt, conv, "inbound", "hello there")
    conn.commit()
    j = enq(conn, tt, case_id=cid, n=1)
    worker({"purge_pii": purge_pii_handler}).run_once()
    assert status(conn, tt, j)["status"] == "dead" and status(conn, tt, j)["last_error_code"] == "PurgeBlocked"
    assert repo.operator_messages(conn, tt, conv)[0]["text"] == "hello there"


def test_parallel_workers_run_every_job_once(conn, t):
    ids = [enq(conn, t, f"k{i}") for i in range(25)]
    lock, ran = threading.Lock(), []

    def h(c, job):
        with lock:
            ran.append(job.id)

    def run(c):
        w = Worker("w", {"purge_pii": h}, FAST, LEASE, rng=random.Random(2))
        while w.run_once():
            pass

    in_threads([run] * 4)
    assert sorted(ran) == sorted(ids)
    assert all(status(conn, t, j)["status"] == "succeeded" and status(conn, t, j)["attempts"] == 1 for j in ids)


def test_graceful_shutdown_finishes_the_job_in_hand_and_leaves_the_rest(conn, t):
    first, second = enq(conn, t, "a"), enq(conn, t, "b")
    started, release = threading.Event(), threading.Event()

    def h(c, job):
        started.set()
        release.wait(5)

    w = worker({"purge_pii": h})
    th = threading.Thread(target=w.run_forever, kwargs={"idle": 0.01})
    th.start()
    assert started.wait(5)
    w.stop()
    time.sleep(0.05)
    assert th.is_alive(), "must wait for the job in hand"
    release.set()
    th.join(5)
    assert not th.is_alive()
    done = [status(conn, t, x)["status"] for x in (first, second)]
    assert sorted(done) == ["queued", "succeeded"], "one finished, the other never claimed"
    assert conn.execute("SELECT count(*) AS n FROM jobs WHERE status = 'running'").fetchone()["n"] == 0


def test_the_worker_log_names_ids_and_error_classes_only(conn, caplog):
    tt, cid, conv, _ = fc(conn)
    enq(conn, tt, n=1, case_id=cid)

    def h(c, job):
        raise ValueError(f"cannot reach {NAME} on {PHONE} at {LINE1} pincode 411021")

    with caplog.at_level(logging.DEBUG):
        worker({"purge_pii": h}).run_once()
    assert "ValueError" in caplog.text
    for needle in (NAME, PHONE, LINE1, "411021", "cannot reach"):
        assert needle not in caplog.text, needle
    assert status(conn, tt, jobs.dead_jobs(conn, tt)[0]["id"])["last_error_code"] == "ValueError"
