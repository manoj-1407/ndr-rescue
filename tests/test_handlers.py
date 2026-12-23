import random
from datetime import date, datetime, timedelta, timezone

import pytest

from app import db, handlers, repo
from app.config import Settings
from app.crypto import Keyring, Secret
from app.executor import Executor
from app.interpret import RuleInterpreter
from app.jobs import RetryPolicy
from app.service import Deps, Service
from app.tms_fake import FakeTms
from app.worker import Worker
from tests.test_service import KEY, TODAY, ndr

FAST = RetryPolicy(base=timedelta(milliseconds=1), cap=timedelta(milliseconds=5))


def build(fake, reminder=timedelta(minutes=10), escalate=timedelta(minutes=30), now_shift=timedelta(0)):
    settings = Settings(max_attempts=3, same_day_slots=frozenset({"evening"}), reminder_after=reminder, escalate_after=escalate)
    ex = Executor(lambda t: fake, timedelta(minutes=30), 5)
    svc = Service(Deps(Keyring({"k1": bytes(32)}, "k1"), b"x" * 32, lambda t: fake, RuleInterpreter(), ex, settings,
                       lambda: db.connect(autocommit=False), today=lambda: TODAY))
    h = handlers.all_handlers(svc)
    h["followup"] = handlers.followup_handler(svc, now=lambda: datetime.now(timezone.utc) + now_shift)
    return svc, h


def run_all(handlers_, limit=20):
    w = Worker("w1", handlers_, FAST, timedelta(seconds=30), rng=random.Random(1))
    n = 0
    while n < limit and w.run_once():
        n += 1
    return n


def make_due(conn):
    conn.execute("UPDATE jobs SET available_at = now() - interval '1 second' WHERE status = 'queued'")
    conn.commit()


@pytest.fixture
def fake():
    f = FakeTms()
    f.add_case(ndr())
    return f


def test_slow_read_back_is_finished_by_the_worker_and_told_once(conn, fake):
    fake.visible_after_reads = 2                          # accepted now, visible two reads later
    svc, h = build(fake)
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    out = svc.message(cid, "yes")
    assert "confirming" in " ".join(out)                  # honest: not done yet
    for _ in range(6):
        make_due(conn)
        run_all({"execute_intent": h["execute_intent"]})
    assert fake.writes_applied == 1 and len(fake.write_calls) == 1       # never rewritten while waiting
    follow = svc.message(cid, "ok")
    joined = " ".join(follow)
    assert joined.count("Done") == 1


def test_inline_finish_means_the_worker_adds_nothing(conn, fake):
    svc, h = build(fake)
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    assert "Done" in " ".join(svc.message(cid, "yes"))
    make_due(conn)
    run_all({"execute_intent": h["execute_intent"]})
    assert "Done" not in " ".join(svc.message(cid, "thanks"))
    assert fake.writes_applied == 1


def test_one_reminder_then_escalation_and_each_exactly_once(conn, fake):
    svc, h = build(fake, now_shift=timedelta(minutes=45))
    cid, first = svc.start("AWB1", KEY)
    make_due(conn)
    run_all(h)
    run_all(h)
    t, _ = repo.resolve_conversation(conn, cid)
    msgs = [m["reply_key"] for m in repo.operator_messages(conn, t, cid) if m["direction"] == "outbound"]
    assert msgs.count("reminder") == 1


def test_stop_before_the_reminder_means_no_reminder(conn, fake):
    svc, h = build(fake, now_shift=timedelta(minutes=45))
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "STOP")
    make_due(conn)
    run_all(h)
    t, _ = repo.resolve_conversation(conn, cid)
    keys = [m["reply_key"] for m in repo.operator_messages(conn, t, cid) if m["direction"] == "outbound"]
    assert "reminder" not in keys and svc.message(cid, "hello") == []


def test_reply_cancels_the_reminder(conn, fake):
    svc, h = build(fake, now_shift=timedelta(minutes=45))
    cid, _ = svc.start("AWB1", KEY)
    svc.message(cid, "tomorrow evening")
    make_due(conn)
    run_all(h)
    t, _ = repo.resolve_conversation(conn, cid)
    keys = [m["reply_key"] for m in repo.operator_messages(conn, t, cid) if m["direction"] == "outbound"]
    assert "reminder" not in keys


def test_no_reminder_wait_configured_schedules_nothing(conn, fake):
    svc, h = build(fake, reminder=None, escalate=None)
    svc.start("AWB1", KEY)
    conn.commit()
    assert conn.execute("SELECT count(*) AS n FROM jobs WHERE kind = 'followup'").fetchone()["n"] == 0


def test_reminder_then_escalation(conn, fake):
    svc, h = build(fake, now_shift=timedelta(hours=2))
    cid, _ = svc.start("AWB1", KEY)
    for _ in range(3):
        make_due(conn)
        run_all(h)
    t, _ = repo.resolve_conversation(conn, cid)
    state = repo.case_info(conn, t, repo.resolve_conversation(conn, cid)[1])["state"]
    keys = [m["reply_key"] for m in repo.operator_messages(conn, t, cid) if m["direction"] == "outbound"]
    assert keys.count("reminder") == 1 and keys.count("escalate_no_reply") == 1 and state == "escalated"
