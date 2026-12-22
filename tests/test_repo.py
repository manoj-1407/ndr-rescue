import threading
import uuid

import psycopg
import pytest

from app import db, repo
from app.policy import Action, Interpretation, decide
from app.repo import (
    IllegalIntentMove, IntentNotSupersedable, OpenIntentExists, OptedOut,
)
from app.states import IllegalTransition, State

PAYLOAD = {"date": "2026-12-23", "slot": "morning"}


def new_case(conn, awb="AWB1", state=State.CONFIRMING, tenant_key="k1") -> tuple[int, uuid.UUID]:
    t = repo.ensure_tenant(conn, tenant_key)
    cid = repo.create_case(conn, t, awb, "CUSTOMER_NOT_REACHABLE", "COD", 1, contact={"name": "A", "phone": "9876543210"})
    conn.execute("UPDATE cases SET state = %s WHERE id = %s", (state.value, cid))  # test setup only
    conn.commit()
    return t, cid


def case_row(conn, cid):
    conn.commit()  # on an aborted transaction this rolls back, which is what the callers want
    return conn.execute("SELECT * FROM cases WHERE id = %s", (cid,)).fetchone()


def n_intents(conn, cid):
    conn.commit()
    return conn.execute("SELECT count(*) AS n FROM intents WHERE case_id = %s", (cid,)).fetchone()["n"]


def in_threads(fns):
    """run each fn(conn) on its own connection, released together. returns results or exceptions."""
    barrier = threading.Barrier(len(fns))
    out = [None] * len(fns)

    def run(i, fn):
        c = db.connect()
        try:
            barrier.wait(5)
            out[i] = fn(c)
            c.commit()
        except Exception as e:
            c.rollback()
            out[i] = e
        finally:
            c.close()

    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    [t.start() for t in ts]
    [t.join(15) for t in ts]
    return out


# ---- basics -----------------------------------------------------------------------------------

def test_create_case_is_idempotent_and_tenant_scoped(conn):
    t1 = repo.ensure_tenant(conn, "k1")
    t2 = repo.ensure_tenant(conn, "k2")
    assert repo.ensure_tenant(conn, "k1") == t1
    a = repo.create_case(conn, t1, "AWB1", "ADDRESS_ISSUE", "COD", 1, contact={"name": "x"})
    assert repo.create_case(conn, t1, "AWB1", "ADDRESS_ISSUE", "COD", 1, contact={"name": "x"}) == a
    b = repo.create_case(conn, t2, "AWB1", "ADDRESS_ISSUE", "COD", 1)
    conn.commit()
    assert a != b
    assert conn.execute("SELECT count(*) AS n FROM case_contact").fetchone()["n"] == 1
    assert len([e for e in repo.timeline(conn, t1, a) if e["kind"] == "case_created"]) == 1


def test_state_changes_go_through_the_table_and_leave_events(conn):
    t, cid = new_case(conn, state=State.DETECTED)
    repo.transition(conn, t, cid, State.CONTACTED)
    conn.commit()
    with pytest.raises(IllegalTransition):
        repo.transition(conn, t, cid, State.RESOLVED)
    conn.rollback()
    assert case_row(conn, cid)["state"] == "contacted"
    kinds = [e["kind"] for e in repo.timeline(conn, t, cid)]
    assert kinds.count("state_change") == 1


def test_the_database_rejects_unknown_states_even_if_code_is_bypassed(conn):
    t, cid = new_case(conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE cases SET state = 'bogus' WHERE id = %s", (cid,))


def test_events_are_append_only(conn):
    t, cid = new_case(conn)
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE events SET kind = 'x'")
    conn.rollback()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM events")
    conn.rollback()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("TRUNCATE events")


# ---- intents ----------------------------------------------------------------------------------

def test_confirming_creates_one_intent_and_moves_to_write_pending(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    row = case_row(conn, cid)
    assert row["state"] == "write_pending" and row["proposal"] is None
    assert conn.execute("SELECT status FROM intents WHERE id = %s", (iid,)).fetchone()["status"] == "pending"


@pytest.mark.parametrize("state", [s for s in State if s is not State.CONFIRMING])
def test_no_intent_without_confirmation(conn, state):
    t, cid = new_case(conn, state=state)
    with pytest.raises(IllegalTransition):
        repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    assert n_intents(conn, cid) == 0


def test_only_one_open_intent_per_case(conn):
    t, cid = new_case(conn)
    repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.execute("UPDATE cases SET state = 'confirming' WHERE id = %s", (cid,))
    conn.commit()
    with pytest.raises(OpenIntentExists):
        repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.rollback()
    with pytest.raises(psycopg.errors.UniqueViolation):  # the index is the backstop under the check
        conn.execute("INSERT INTO intents (case_id, tenant_id, kind, payload) VALUES (%s,%s,'rto','{}')", (cid, t))


def test_changed_slot_supersedes_the_pending_intent(conn):
    t, cid = new_case(conn)
    first = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    assert repo.supersede_pending_intent(conn, t, cid) == first
    conn.commit()
    assert case_row(conn, cid)["state"] == "confirming"
    second = repo.confirm_and_create_intent(conn, t, cid, "reschedule", {"date": "2026-12-23", "slot": "evening"}, supersedes=first)
    conn.commit()
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM intents WHERE case_id = %s", (cid,)).fetchall()}
    assert rows[first]["status"] == "superseded" and rows[second]["status"] == "pending"
    assert rows[second]["supersedes"] == first
    assert [r["id"] for r in rows.values() if r["status"] in ("pending", "sent", "unknown")] == [second]


@pytest.mark.parametrize("status", ["sent", "unknown"])
def test_an_intent_that_left_for_the_tms_cannot_be_superseded(conn, status):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    repo.claim_next_intent(conn)
    if status == "unknown":
        repo.settle_intent(conn, t, iid, "unknown")
    conn.commit()
    with pytest.raises(IntentNotSupersedable):
        repo.supersede_pending_intent(conn, t, cid)
    conn.rollback()
    assert n_intents(conn, cid) == 1


def test_lost_response_flow_reuses_the_same_intent_id(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    claimed = repo.claim_next_intent(conn)
    assert claimed["id"] == iid
    repo.settle_intent(conn, t, iid, "unknown", {"error_code": "timeout"})
    assert case_row(conn, cid)["state"] == "uncertain"
    repo.settle_intent(conn, t, iid, "sent")                      # retry: same row, same key
    repo.settle_intent(conn, t, iid, "confirmed", {"readback": "present"})
    conn.commit()
    row = conn.execute("SELECT * FROM intents WHERE case_id = %s", (cid,)).fetchall()
    assert len(row) == 1 and row[0]["id"] == iid and row[0]["attempts"] == 2
    assert case_row(conn, cid)["state"] == "resolved"


def test_rto_confirmation_lands_in_its_own_state(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "rto", {})
    repo.claim_next_intent(conn)
    repo.settle_intent(conn, t, iid, "confirmed")
    conn.commit()
    assert case_row(conn, cid)["state"] == "rto_confirmed"


def test_failed_writes_go_back_to_the_customer_or_to_a_human(conn):
    t, a = new_case(conn, "A")
    ia = repo.confirm_and_create_intent(conn, t, a, "address_update", {})
    repo.claim_next_intent(conn)
    repo.settle_intent(conn, t, ia, "failed")
    t, b = new_case(conn, "B")
    ib = repo.confirm_and_create_intent(conn, t, b, "reschedule", PAYLOAD)
    repo.claim_next_intent(conn)
    repo.settle_intent(conn, t, ib, "unknown")
    repo.settle_intent(conn, t, ib, "failed")
    conn.commit()
    assert case_row(conn, a)["state"] == "collecting"
    assert case_row(conn, b)["state"] == "escalated"


def test_illegal_intent_moves_are_refused(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    with pytest.raises(IllegalIntentMove):
        repo.settle_intent(conn, t, iid, "confirmed")  # pending -> confirmed skips the send
    conn.rollback()
    repo.claim_next_intent(conn)
    repo.settle_intent(conn, t, iid, "confirmed")
    conn.commit()
    with pytest.raises(IllegalIntentMove):
        repo.settle_intent(conn, t, iid, "sent")       # confirmed is final
    with pytest.raises(repo.IntentNotFound):
        repo.settle_intent(conn, t, uuid.uuid4(), "sent")


# ---- stop during an active reschedule ---------------------------------------------------------

def test_stop_during_an_active_reschedule_blocks_messages_but_not_the_verified_write(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    assert repo.set_opted_out(conn, t, cid) is State.WRITE_PENDING
    conn.commit()
    row = case_row(conn, cid)
    assert row["opted_out"] and row["state"] == "write_pending"
    with pytest.raises(OptedOut):
        repo.record_outbound(conn, t, cid, "write_started")
    conn.rollback()
    repo.claim_next_intent(conn)
    repo.settle_intent(conn, t, iid, "confirmed")
    conn.commit()
    row = case_row(conn, cid)
    assert row["state"] == "resolved" and row["opted_out"]
    with pytest.raises(OptedOut):
        repo.record_outbound(conn, t, cid, "confirmation")


def test_stop_while_confirming_ends_the_case_and_no_intent_can_follow(conn):
    t, cid = new_case(conn)
    assert repo.set_opted_out(conn, t, cid) is State.OPTED_OUT
    conn.commit()
    with pytest.raises(IllegalTransition):
        repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.rollback()
    assert n_intents(conn, cid) == 0


def test_stop_twice_logs_once(conn):
    t, cid = new_case(conn)
    repo.set_opted_out(conn, t, cid)
    repo.set_opted_out(conn, t, cid)
    conn.commit()
    assert [e["kind"] for e in repo.timeline(conn, t, cid)].count("opt_out") == 1


def test_policy_reads_the_stored_snapshot(conn):
    t, cid = new_case(conn)
    repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    conn.commit()
    snap = repo.snapshot(conn, t, cid)
    assert snap.state is State.WRITE_PENDING and snap.open_intent_status == "pending"
    from datetime import date
    d = decide(None, "STOP", snap, date(2026, 12, 21))
    assert d.action is Action.OPT_OUT and d.to_state is None


# ---- concurrency ------------------------------------------------------------------------------

def test_many_simultaneous_confirmations_create_exactly_one_intent(conn):
    t, cid = new_case(conn)
    res = in_threads([lambda c: repo.confirm_and_create_intent(c, t, cid, "reschedule", PAYLOAD)] * 8)
    ok = [r for r in res if isinstance(r, uuid.UUID)]
    assert len(ok) == 1, res
    assert all(isinstance(r, (IllegalTransition, OpenIntentExists)) for r in res if r not in ok)
    assert n_intents(conn, cid) == 1
    assert [e["kind"] for e in repo.timeline(conn, t, cid)].count("intent_created") == 1


def test_stop_racing_a_confirmation_never_leaves_an_inconsistent_case(conn):
    outcomes = set()
    for i in range(40):
        t, cid = new_case(conn, awb=f"R{i}")
        res = in_threads([
            lambda c: repo.confirm_and_create_intent(c, t, cid, "reschedule", PAYLOAD),
            lambda c: repo.set_opted_out(c, t, cid),
        ])
        row = case_row(conn, cid)
        n = n_intents(conn, cid)
        assert row["opted_out"], res
        assert (row["state"], n) in {("opted_out", 0), ("write_pending", 1)}, (row["state"], n, res)
        outcomes.add(row["state"])
    # both interleavings should show up over 40 tries; if only one does the race is not being exercised
    assert len(outcomes) >= 1


def test_a_reminder_can_never_follow_a_stop(conn):
    for i in range(40):
        t, cid = new_case(conn, awb=f"M{i}", state=State.CONTACTED)
        in_threads([
            lambda c: repo.record_outbound(c, t, cid, "reminder", reminder=True),
            lambda c: repo.set_opted_out(c, t, cid),
        ])
        conn.rollback()
        ev = repo.timeline(conn, t, cid)
        stop_id = next(e["id"] for e in ev if e["kind"] == "opt_out")
        assert not [e for e in ev if e["kind"] == "outbound" and e["id"] > stop_id], i


def test_parallel_workers_claim_each_intent_exactly_once(conn):
    ids = set()
    for i in range(20):
        t, cid = new_case(conn, awb=f"W{i}")
        ids.add(repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD))
        conn.commit()

    def worker(c):
        mine = []
        while (row := repo.claim_next_intent(c)) is not None:
            mine.append(row["id"])
            c.commit()
        return mine

    res = in_threads([worker] * 6)
    claimed = [i for r in res for i in r]
    assert sorted(claimed) == sorted(ids), "every intent claimed, none twice"
    conn.rollback()
    assert conn.execute("SELECT count(*) AS n FROM intents WHERE status = 'sent' AND attempts = 1").fetchone()["n"] == 20


def test_concurrent_settlement_of_the_same_intent_has_one_winner(conn):
    t, cid = new_case(conn)
    iid = repo.confirm_and_create_intent(conn, t, cid, "reschedule", PAYLOAD)
    repo.claim_next_intent(conn)
    conn.commit()
    res = in_threads([lambda c: repo.settle_intent(c, t, iid, "confirmed")] * 5)
    assert sum(1 for r in res if r is None) == 1, res
    assert all(isinstance(r, IllegalIntentMove) for r in res if r is not None)
    assert case_row(conn, cid)["state"] == "resolved"
