import ast
import pathlib
import re
import threading
import time

import psycopg
import pytest

from app import db, outbound, repo
from app.outbound import release, stop
from tests.test_messages import make_case

ACK = repo.OPT_OUT_ACK
APP = pathlib.Path(__file__).resolve().parent.parent / "app"


def say(conn, t, conv, text, key="r", author=None):
    return repo.add_message(conn, t, conv, "outbound", text, reply_key=key, author=author)


def rows(conn, conv):
    conn.commit()
    return conn.execute("SELECT * FROM messages WHERE conversation_id = %s AND direction = 'outbound' ORDER BY seq", (conv,)).fetchall()


def opted_out_at(conn, cid):
    conn.commit()
    return conn.execute("SELECT opted_out_at FROM cases WHERE id = %s", (cid,)).fetchone()["opted_out_at"]


def assert_guarantee(conn, cid, conv):
    """after stop: nothing but the acknowledgement was released later than opted_out_at, and every
    outbound message is either released or withheld."""
    at = opted_out_at(conn, cid)
    assert at is not None
    acks = 0
    for m in rows(conn, conv):
        if m["reply_key"] == ACK:
            acks += 1
            continue
        assert m["released_at"] is None or m["released_at"] <= at, f"seq {m['seq']} released after stop"
        assert (m["released_at"] is None) != (m["withheld_at"] is None), f"seq {m['seq']} is neither shown nor withheld"
    assert acks == 1


# ---- the door ----------------------------------------------------------------------------------

def test_release_returns_pending_outbound_once_in_order(conn):
    t, cid, conv = make_case(conn)
    repo.add_message(conn, t, conv, "inbound", "hello")
    say(conn, t, conv, "one"); say(conn, t, conv, "two")
    got = release(conn, t, conv)
    assert [m["text"] for m in got] == ["one", "two"] and all(m["released_at"] for m in got)
    assert release(conn, t, conv) == []
    say(conn, t, conv, "three")
    assert [m["text"] for m in release(conn, t, conv)] == ["three"]
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "release"]
    assert [len(e["data"]["released"]) for e in ev] == [2, 1]


def test_unreleased_messages_are_invisible_to_the_door_until_it_runs(conn):
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "pending")
    assert rows(conn, conv)[0]["released_at"] is None
    assert [m["text"] for m in release(conn, t, conv)] == ["pending"]


# ---- stop --------------------------------------------------------------------------------------

def test_reply_then_stop_then_fetch_shows_only_the_acknowledgement(conn):
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "reply one"); say(conn, t, conv, "reply two")
    conn.commit()
    stop(conn, t, cid)
    conn.commit()
    shown = release(conn, t, conv)
    conn.commit()
    assert [m["reply_key"] for m in shown] == [ACK]
    assert release(conn, t, conv) == []                    # and no later fetch ever returns the replies
    assert_guarantee(conn, cid, conv)
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"][0]["data"]
    assert ev["withheld"] == 2 and ev["cancelled"] == 0


def test_fetch_then_stop_leaves_the_reply_released_before_opt_out(conn):
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "early reply")
    assert [m["text"] for m in release(conn, t, conv)] == ["early reply"]
    conn.commit()
    stop(conn, t, cid)
    conn.commit()
    assert [m["reply_key"] for m in release(conn, t, conv)] == [ACK]
    conn.commit()
    assert_guarantee(conn, cid, conv)


def test_repeated_stop_writes_one_acknowledgement_and_one_event(conn):
    t, cid, conv = make_case(conn)
    for _ in range(4):
        stop(conn, t, cid)
        conn.commit()
    assert [m["reply_key"] for m in release(conn, t, conv)] == [ACK]
    conn.commit()
    for _ in range(2):
        stop(conn, t, cid)
        assert release(conn, t, conv) == []
        conn.commit()
    assert len([m for m in rows(conn, conv) if m["reply_key"] == ACK]) == 1
    assert len([e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"]) == 1


def test_a_reply_created_after_stop_is_born_withheld(conn):
    t, cid, conv = make_case(conn)
    stop(conn, t, cid)
    late = say(conn, t, conv, "late reply")
    conn.commit()
    assert [m["reply_key"] for m in release(conn, t, conv)] == [ACK]
    conn.commit()
    m = [x for x in rows(conn, conv) if x["id"] == late["id"]][0]
    assert m["withheld_at"] and not m["released_at"]


def test_only_stop_may_write_the_acknowledgement(conn):
    t, cid, conv = make_case(conn)
    with pytest.raises(ValueError):
        repo.add_message(conn, t, conv, "outbound", "x", reply_key=ACK)
    conn.rollback()
    with pytest.raises(psycopg.errors.UniqueViolation):   # and the database allows one per conversation
        stop(conn, t, cid); conn.commit()
        conn.execute("INSERT INTO messages (tenant_id, conversation_id, seq, direction, author, text, reply_key)"
                     " VALUES (%s,%s,99,'outbound','agent','again',%s)", (t, conv, ACK))


def test_stop_without_a_conversation_still_sets_the_flag(conn):
    t = repo.ensure_tenant(conn, "k")
    cid = repo.create_case(conn, t, "NOCONV", "ADDRESS_ISSUE", "COD", 1)
    conn.execute("UPDATE cases SET state = 'collecting' WHERE id = %s", (cid,))
    stop(conn, t, cid)
    conn.commit()
    assert opted_out_at(conn, cid) is not None


# ---- initiated sends -------------------------------------------------------------------------

def test_queued_reminder_is_cancelled_by_stop_and_cannot_start(conn):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    conn.commit()
    stop(conn, t, cid)
    conn.commit()
    assert outbound.begin_dispatch(conn, t, oid) is False
    conn.commit()
    assert conn.execute("SELECT status FROM outbound_messages WHERE id = %s", (oid,)).fetchone()["status"] == "cancelled"
    assert [e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"][0]["data"]["cancelled"] == 1
    with pytest.raises(repo.OptedOut):
        outbound.queue(conn, t, cid, "reminder", "reminder")


def test_dispatching_when_stop_commits_is_counted_and_never_shown(conn):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    assert outbound.begin_dispatch(conn, t, oid) is True
    conn.commit()
    stop(conn, t, cid)
    conn.commit()
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"][0]["data"]
    assert ev["dispatching"] == 1
    msg = outbound.mark_accepted(conn, t, oid, "your reminder")     # the channel finished afterwards
    assert msg["withheld_at"] is not None
    assert [m["reply_key"] for m in release(conn, t, conv)] == [ACK]
    conn.commit()
    assert conn.execute("SELECT status FROM outbound_messages WHERE id = %s", (oid,)).fetchone()["status"] == "withheld"
    assert_guarantee(conn, cid, conv)


def test_accepted_web_send_stays_invisible_until_released(conn):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "first_contact", "greeting")
    outbound.begin_dispatch(conn, t, oid)
    outbound.mark_accepted(conn, t, oid, "hello from dellivery")
    assert rows(conn, conv)[0]["released_at"] is None
    assert [m["text"] for m in release(conn, t, conv)] == ["hello from dellivery"]
    conn.commit()
    assert conn.execute("SELECT status FROM outbound_messages WHERE id = %s", (oid,)).fetchone()["status"] == "released"


def test_human_takeover_messages_go_through_the_same_door(conn):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "operator", "operator_note")
    outbound.begin_dispatch(conn, t, oid)
    outbound.mark_accepted(conn, t, oid, "this is ops, we will call you")
    m = rows(conn, conv)[0]
    assert m["author"] == "operator" and m["released_at"] is None
    stop(conn, t, cid)
    conn.commit()
    assert [x["reply_key"] for x in release(conn, t, conv)] == [ACK]
    conn.commit()
    assert_guarantee(conn, cid, conv)
    # an operator message typed after stop is withheld too
    late = say(conn, t, conv, "ops here again", author="operator")
    assert late["withheld_at"] is not None and release(conn, t, conv) == []


def test_dispatch_state_machine_is_strict(conn):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    with pytest.raises(outbound.OutboundStateError):
        outbound.mark_accepted(conn, t, oid, "x")            # not dispatching yet
    conn.rollback()
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    assert outbound.begin_dispatch(conn, t, oid) is True
    assert outbound.begin_dispatch(conn, t, oid) is False     # a second dispatcher must not send again
    outbound.mark_failed(conn, t, oid, "timeout")
    assert conn.execute("SELECT status, last_error_code FROM outbound_messages WHERE id = %s", (oid,)).fetchone() == \
        {"status": "failed", "last_error_code": "timeout"}


def test_inbound_messages_cannot_carry_release_state(conn):
    t, cid, conv = make_case(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO messages (tenant_id, conversation_id, seq, direction, author, text, released_at)"
                     " VALUES (%s,%s,1,'inbound','customer','x', now())", (t, conv))


# ---- tenancy -----------------------------------------------------------------------------------

def test_foreign_tenant_cannot_release_stop_queue_or_dispatch(conn):
    t, cid, conv = make_case(conn)
    other = repo.ensure_tenant(conn, "other")
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    say(conn, t, conv, "secret reply")
    conn.commit()
    for call, exc in [
        (lambda: release(conn, other, conv), repo.ConversationNotFound),
        (lambda: stop(conn, other, cid), repo.CaseNotFound),
        (lambda: outbound.queue(conn, other, cid, "reminder", "x"), repo.CaseNotFound),
        (lambda: outbound.begin_dispatch(conn, other, oid), outbound.OutboundNotFound),
        (lambda: outbound.mark_accepted(conn, other, oid, "x"), outbound.OutboundNotFound),
        (lambda: outbound.mark_failed(conn, other, oid, "x"), outbound.OutboundNotFound),
    ]:
        with pytest.raises(exc):
            call()
        conn.rollback()
    m = rows(conn, conv)[0]
    assert m["released_at"] is None and m["withheld_at"] is None
    assert opted_out_at(conn, cid) is None


# ---- no other way to read outbound text ------------------------------------------------------------

ALLOWED_TOUCH = {"repo.add_message", "repo.operator_messages", "repo.purge_personal_data", "repo.purge_expired",
                 "outbound.release", "outbound.stop", "outbound.mark_accepted"}
ALLOWED_TEXT_READ = {"repo.operator_messages", "outbound.release"}


def sql_by_function():
    out = {}
    for path in APP.glob("*.py"):
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                text = " ".join(n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, str))
                out[f"{path.stem}.{fn.name}"] = " ".join(text.split())
    return out


def test_only_known_functions_touch_the_messages_table():
    touching = {k for k, sql in sql_by_function().items()
                if re.search(r"\b(FROM|JOIN|UPDATE|INSERT INTO)\s+messages\b", sql, re.I)}
    assert touching <= ALLOWED_TOUCH, touching - ALLOWED_TOUCH


def test_only_release_and_the_operator_view_read_message_text():
    readers = {k for k, sql in sql_by_function().items()
               if re.search(r"\b(FROM|JOIN)\s+messages\b", sql, re.I) and re.search(r"\b(SELECT|RETURNING)\b[^;]*?\btext\b", sql, re.I)}
    assert readers <= ALLOWED_TEXT_READ, readers - ALLOWED_TEXT_READ
    assert readers == ALLOWED_TEXT_READ


def test_customer_facing_modules_do_not_reach_around_the_door():
    for name in ("eval_api", "main"):
        src = (APP / f"{name}.py").read_text()
        assert "operator_messages" not in src and not re.search(r"\bmessages\b\s*\(", src.replace("def ", "")) or name == "eval_api"
        assert not re.search(r"FROM\s+messages", src, re.I)


def test_timeline_and_snapshot_carry_no_message_text(conn):
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "very private reply text")
    stop(conn, t, cid)
    conn.commit()
    blob = repr(repo.timeline(conn, t, cid)) + repr(repo.snapshot(conn, t, cid))
    assert "very private reply text" not in blob


# ---- races --------------------------------------------------------------------------------------

def run_pair(t, cid, first, second):
    """hold the case lock, start both transactions so they queue behind it in a known order, then
    let them go. each fn(conn) returns a value; commit happens here."""
    holder = db.connect()
    holder.execute("SELECT 1 FROM cases WHERE id = %s AND tenant_id = %s FOR UPDATE", (cid, t))
    out, errs = {}, []
    ready = {"first": threading.Event(), "second": threading.Event()}

    def go(name, fn):
        c = db.connect()
        ready[name].set()
        try:
            out[name] = fn(c)
            c.commit()
        except Exception as e:  # noqa: BLE001
            errs.append((name, e))
            c.rollback()
        finally:
            c.close()

    a = threading.Thread(target=go, args=("first", first)); a.start()
    ready["first"].wait(5)
    time.sleep(0.04)
    b = threading.Thread(target=go, args=("second", second)); b.start()
    ready["second"].wait(5)
    time.sleep(0.06)
    holder.commit(); holder.close()
    a.join(10); b.join(10)
    assert not errs, errs
    return out["first"], out["second"]


ROUNDS = 40


def test_fetch_racing_stop_never_releases_after_opt_out_40_rounds(conn):
    seen = {"fetch_first": 0, "stop_first": 0}
    for i in range(ROUNDS):
        t, cid, conv = make_case(conn, awb=f"F{i}")
        for n in range(3):
            say(conn, t, conv, f"reply {n}")
        conn.commit()
        fetch = lambda c: [m["reply_key"] for m in release(c, t, conv)]
        do_stop = lambda c: stop(c, t, cid)
        if i % 2 == 0:
            got, _ = run_pair(t, cid, fetch, do_stop); seen["fetch_first"] += 1
            assert got == ["r", "r", "r"]
        else:
            _, got = run_pair(t, cid, do_stop, fetch); seen["stop_first"] += 1
            assert got == [ACK]                                 # stop committed first: only the acknowledgement
        assert [m["reply_key"] for m in release(conn, t, conv)] == ([ACK] if i % 2 == 0 else [])  # ack shown exactly once
        conn.commit()
        assert_guarantee(conn, cid, conv)
    assert min(seen.values()) == ROUNDS // 2


def test_evaluator_turn_racing_stop_never_shows_a_reply_after_opt_out_40_rounds(conn):
    def turn(t, conv):
        def h(c):                                               # what the evaluator handler does: decide, store, release
            repo.add_message(c, t, conv, "inbound", "kal subah")
            say(c, t, conv, "booked for tomorrow morning", key="confirm")
            return [m["reply_key"] for m in release(c, t, conv)]
        return h

    def stop_turn(t, cid, conv):
        def h(c):                                               # stop path: flag, then release returns the ack
            stop(c, t, cid)
            return [m["reply_key"] for m in release(c, t, conv)]
        return h

    outcomes = {"reply_shown": 0, "reply_suppressed": 0}
    for i in range(ROUNDS):
        t, cid, conv = make_case(conn, awb=f"E{i}")
        conn.commit()
        if i % 2 == 0:
            r, s = run_pair(t, cid, turn(t, conv), stop_turn(t, cid, conv))
            assert r == ["confirm"] and s == [ACK]
            outcomes["reply_shown"] += 1
        else:
            s, r = run_pair(t, cid, stop_turn(t, cid, conv), turn(t, conv))
            assert s == [ACK] and r == []                       # reply created after stop is withheld, nothing returned
            outcomes["reply_suppressed"] += 1
        assert_guarantee(conn, cid, conv)
    assert min(outcomes.values()) == ROUNDS // 2


def test_queued_reminder_racing_stop_never_reaches_the_customer_40_rounds(conn):
    results = {"started_before_stop": 0, "cancelled": 0}
    for i in range(ROUNDS):
        t, cid, conv = make_case(conn, awb=f"Q{i}")
        oid = outbound.queue(conn, t, cid, "reminder", "reminder")
        conn.commit()

        def dispatch(c):
            if not outbound.begin_dispatch(c, t, oid):
                return False
            c.commit()
            outbound.mark_accepted(c, t, oid, "gentle reminder")
            return True

        def fetch_after_stop(c):
            stop(c, t, cid)
            return True

        if i % 2 == 0:
            started, _ = run_pair(t, cid, dispatch, fetch_after_stop)
            assert started is True
            results["started_before_stop"] += 1
            ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"][0]["data"]
            assert ev["dispatching"] + ev["withheld"] >= 1 or ev["cancelled"] == 0
        else:
            _, started = run_pair(t, cid, fetch_after_stop, dispatch)
            assert started is False
            results["cancelled"] += 1
        shown = release(conn, t, conv)
        conn.commit()
        assert [m["reply_key"] for m in shown] == [ACK]
        assert_guarantee(conn, cid, conv)
        conn.rollback()
        assert not [m for m in rows(conn, conv) if m["reply_key"] == "reminder" and m["released_at"]]
    assert results == {"started_before_stop": ROUNDS // 2, "cancelled": ROUNDS // 2}


# ---- the lock is what holds it together (deterministic, via the test seam) --------------------------

def _stop_in_background(t, cid, done):
    def run():
        c = db.connect()
        try:
            stop(c, t, cid)
            c.commit()
        finally:
            c.close()
            done.set()
    th = threading.Thread(target=run)
    return th


def test_release_holds_the_case_lock_between_reading_consent_and_marking_released(conn, monkeypatch):
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "reply")
    conn.commit()
    done = threading.Event()
    th = _stop_in_background(t, cid, done)

    def hook(point):
        if point == "release:after_read":
            th.start()
            done.wait(0.6)       # with the lock, stop is stuck behind us and this times out

    monkeypatch.setattr(outbound, "_probe", hook)
    shown = release(conn, t, conv)
    conn.commit()
    th.join(10)
    assert [m["text"] for m in shown] == ["reply"]
    assert_guarantee(conn, cid, conv)


def test_begin_dispatch_holds_the_case_lock_between_checking_consent_and_starting(conn, monkeypatch):
    t, cid, conv = make_case(conn)
    oid = outbound.queue(conn, t, cid, "reminder", "reminder")
    conn.commit()
    done = threading.Event()
    th = _stop_in_background(t, cid, done)

    def hook(point):
        if point == "dispatch:claimed":
            th.start()
            done.wait(0.6)

    monkeypatch.setattr(outbound, "_probe", hook)
    assert outbound.begin_dispatch(conn, t, oid) is True
    conn.commit()
    th.join(10)
    status = conn.execute("SELECT status FROM outbound_messages WHERE id = %s", (oid,)).fetchone()["status"]
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "opt_out"][0]["data"]
    # either it was cancelled before it started, or stop saw it dispatching and counted it. never both missed.
    assert (status == "dispatching" and ev["dispatching"] == 1) or (status == "cancelled" and ev["cancelled"] == 1)
    assert status == "dispatching"


def test_release_checks_consent_itself_even_if_stop_was_bypassed(conn):
    """someone sets the flag with the low-level call and skips stop(): the door must still hold."""
    t, cid, conv = make_case(conn)
    say(conn, t, conv, "reply written before the flag")
    repo.set_opted_out(conn, t, cid)
    conn.commit()
    assert release(conn, t, conv) == []
    conn.commit()
    assert rows(conn, conv)[0]["withheld_at"] is not None and rows(conn, conv)[0]["released_at"] is None


def test_every_outbound_function_takes_the_tenant_second():
    import inspect
    for name, f in inspect.getmembers(outbound, inspect.isfunction):
        if name.startswith("_") or f.__module__ != outbound.__name__:
            continue
        assert list(inspect.signature(f).parameters)[:2] == ["conn", "tenant_id"], name
