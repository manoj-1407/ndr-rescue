"""the database refuses to let a write intent change shape, whatever the application code does."""
import psycopg
import pytest

from app import repo
from app.states import State
from tests.test_repo import PAYLOAD, new_case

Raise = psycopg.errors.RaiseException


def fresh(conn, status="pending", tenant_key="k1", awb="AWB1"):
    """an intent walked to `status` through the real lifecycle."""
    t, cid = new_case(conn, awb=awb, tenant_key=tenant_key)
    iid = repo.confirm_and_create_intent(conn, t, cid, "address_update", {"line1": "flat 12", "pincode": "411021"})
    if status != "pending":
        repo.begin_send(conn, t, iid)
    if status in ("unknown", "needs_review"):
        repo.settle_intent(conn, t, iid, "unknown")
    if status == "needs_review":
        repo.mark_needs_review(conn, t, iid, "window_unknown")
    if status == "confirmed":
        repo.settle_intent(conn, t, iid, "confirmed", {"readback": "present"})
    if status == "failed":
        repo.settle_intent(conn, t, iid, "failed")
    conn.commit()
    return t, cid, iid


def bad(conn, sql, *args):
    with pytest.raises((Raise, psycopg.errors.CheckViolation)):
        conn.execute(sql, args)
    conn.rollback()


@pytest.mark.parametrize("column,value", [
    ("kind", "'rto'"), ("tenant_id", "999"), ("supersedes", "gen_random_uuid()"),
    ("created_at", "now() - interval '1 day'"), ("id", "gen_random_uuid()"),
    ("case_id", "gen_random_uuid()"),
])
def test_identity_and_definition_cannot_change(conn, column, value):
    t, cid, iid = fresh(conn)
    bad(conn, f"UPDATE intents SET {column} = {value} WHERE id = %s", iid)


@pytest.mark.parametrize("status", ["pending", "sent", "unknown", "needs_review"])
def test_payload_is_frozen_while_the_intent_can_still_be_executed_or_decided(conn, status):
    t, cid, iid = fresh(conn, status)
    bad(conn, "UPDATE intents SET payload = '{\"line1\": \"changed\"}' WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET payload = '{\"redacted\": true}' WHERE id = %s", iid)   # not even a purge
    assert conn.execute("SELECT payload FROM intents WHERE id = %s", (iid,)).fetchone()["payload"]["line1"] == "flat 12"


@pytest.mark.parametrize("status", ["confirmed", "failed"])
def test_a_finished_intent_may_only_be_redacted(conn, status):
    t, cid, iid = fresh(conn, status)
    bad(conn, "UPDATE intents SET payload = '{\"line1\": \"changed\"}' WHERE id = %s", iid)
    conn.execute("UPDATE intents SET payload = '{\"redacted\": true}' WHERE id = %s", (iid,))
    conn.commit()
    assert conn.execute("SELECT payload FROM intents WHERE id = %s", (iid,)).fetchone()["payload"] == {"redacted": True}


def test_purge_cannot_touch_an_intent_that_could_still_run(conn):
    t, cid, iid = fresh(conn, "sent")
    conn.execute("UPDATE cases SET state = 'closed' WHERE id = %s", (cid,))   # test setup: a terminal case
    conn.commit()
    with pytest.raises(repo.PurgeBlocked):
        repo.purge_personal_data(conn, t, cid)
    conn.rollback()
    assert conn.execute("SELECT payload FROM intents WHERE id = %s", (iid,)).fetchone()["payload"]["line1"] == "flat 12"


@pytest.mark.parametrize("start,to", [
    ("pending", "confirmed"), ("pending", "unknown"), ("pending", "failed"), ("pending", "needs_review"),
    ("sent", "pending"), ("sent", "needs_review"), ("sent", "superseded"),
    ("unknown", "pending"), ("unknown", "superseded"),
    ("needs_review", "sent"), ("needs_review", "unknown"), ("needs_review", "pending"),
    ("confirmed", "failed"), ("confirmed", "pending"), ("confirmed", "sent"), ("confirmed", "unknown"),
    ("failed", "confirmed"), ("failed", "sent"), ("failed", "pending"),
])
def test_illegal_lifecycle_moves_are_refused_by_the_database(conn, start, to):
    t, cid, iid = fresh(conn, start)
    # supply the columns a legal row would carry so only the edge itself can be the reason to refuse
    bad(conn, "UPDATE intents SET status = %s, confirmed_via = CASE WHEN %s = 'confirmed' THEN 'readback' END,"
              " closed_at = CASE WHEN %s IN ('confirmed','failed','superseded','cancelled') THEN now() END WHERE id = %s",
        to, to, to, iid)


def test_legal_moves_still_work(conn):
    t, cid, iid = fresh(conn, "unknown")
    conn.execute("UPDATE intents SET status = 'sent', attempts = attempts + 1 WHERE id = %s", (iid,))
    conn.execute("UPDATE intents SET status = 'unknown' WHERE id = %s", (iid,))
    conn.commit()


def test_timestamps_and_counters_cannot_be_rewritten(conn):
    t, cid, iid = fresh(conn, "confirmed")
    bad(conn, "UPDATE intents SET sent_at = now() + interval '1 hour' WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET closed_at = now() + interval '1 hour' WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET closed_at = NULL WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET attempts = 0 WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET attempts = attempts + 5 WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET confirmed_via = 'operator' WHERE id = %s", iid)
    t, cid, iid = fresh(conn, "unknown", awb="B")
    repo.record_readback(conn, t, iid, "absent")
    conn.commit()
    bad(conn, "UPDATE intents SET reconcile_attempts = 0 WHERE id = %s", iid)
    bad(conn, "UPDATE intents SET reconcile_attempts = reconcile_attempts + 2 WHERE id = %s", iid)


def test_closed_at_is_set_exactly_when_the_intent_closes(conn):
    t, cid, iid = fresh(conn, "sent")
    bad(conn, "UPDATE intents SET closed_at = now() WHERE id = %s", iid)             # open but stamped closed


def test_an_attempt_is_counted_only_by_a_send(conn):
    t, cid, iid = fresh(conn, "unknown")
    bad(conn, "UPDATE intents SET attempts = attempts + 1 WHERE id = %s", iid)


def test_confirmed_needs_a_source(conn):
    t, cid, iid = fresh(conn, "sent")
    bad(conn, "UPDATE intents SET status = 'confirmed', closed_at = now() WHERE id = %s", iid)


def test_intents_cannot_be_deleted_truncated_or_inserted_in_a_later_state(conn):
    t, cid, iid = fresh(conn, "confirmed")
    bad(conn, "DELETE FROM intents WHERE id = %s", iid)
    bad(conn, "TRUNCATE intents CASCADE")
    t2, c2 = new_case(conn, awb="C2", tenant_key="k2")
    bad(conn, "INSERT INTO intents (case_id, tenant_id, kind, payload, status) VALUES (%s,%s,'rto','{}','confirmed')", c2, t2)
    bad(conn, "INSERT INTO intents (case_id, tenant_id, kind, payload, attempts) VALUES (%s,%s,'rto','{}',3)", c2, t2)


def test_the_repository_refuses_a_confirmation_without_a_read_back(conn):
    t, cid, iid = fresh(conn, "sent")
    for ev in (None, {}, {"status_code": 200}, {"readback": "absent"}, {"readback": "inconclusive"}):
        with pytest.raises(repo.IllegalIntentMove):
            repo.settle_intent(conn, t, iid, "confirmed", ev)
        conn.rollback()


def test_operator_confirmation_is_only_for_needs_review_and_is_not_a_rescue(conn):
    from app import metrics
    t, cid, iid = fresh(conn, "sent")
    with pytest.raises(repo.IllegalIntentMove):
        repo.settle_intent(conn, t, iid, "confirmed", via="operator")
    conn.rollback()
    t, cid, iid = fresh(conn, "needs_review", awb="B")
    repo.settle_intent(conn, t, iid, "confirmed", {}, via="operator")
    conn.commit()
    out = metrics.intent_outcomes(conn, t)
    assert out["operator_resolved"] == 1 and out["rescued"] == 0


def test_needs_review_moves_the_case_to_a_person_and_shows_on_the_timeline(conn):
    t, cid, iid = fresh(conn, "needs_review")
    assert conn.execute("SELECT state FROM cases WHERE id = %s", (cid,)).fetchone()["state"] == State.ESCALATED.value
    ev = [e for e in repo.timeline(conn, t, cid) if e["kind"] == "intent_needs_review"]
    assert len(ev) == 1 and ev[0]["data"]["error_code"] == "window_unknown"
    assert conn.execute("SELECT review_reason FROM intents WHERE id = %s", (iid,)).fetchone()["review_reason"] == "window_unknown"
