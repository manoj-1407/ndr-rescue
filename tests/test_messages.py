import inspect
import json
import re
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app import events, repo
from app.pii import KnownPII, find_leaks
from app.policy import Proposal
from app.states import State

PHONE, NAME = "9876543210", "Ramesh Kulkarni"
LINE1 = "flat 12 shivaji nagar"
WORDS = f"my number is {PHONE} deliver to {LINE1} pincode 411021"


def make_case(conn, tenant_key="key-a", awb="AWB1", state=State.COLLECTING):
    t = repo.ensure_tenant(conn, tenant_key)
    cid = repo.create_case(conn, t, awb, "ADDRESS_ISSUE", "COD", 1,
                           contact={"name": NAME, "phone": PHONE, "line1": LINE1, "city": "pune", "pincode": "411021"})
    conn.execute("UPDATE cases SET state = %s WHERE id = %s", (state.value, cid))  # test setup only
    conv = repo.open_conversation(conn, t, cid, "eval")
    conn.commit()
    return t, cid, conv


def finish(conn, t, cid, via=State.CLOSED):
    repo.transition(conn, t, cid, via)
    conn.commit()


def full_case(conn, tenant_key="key-a", awb="AWB1"):
    """contact, conversation with text both ways, a proposal, and a settled intent with an address."""
    t, cid, conv = make_case(conn, tenant_key, awb, State.COLLECTING)
    repo.add_message(conn, t, conv, "inbound", WORDS, language="en")
    repo.add_message(conn, t, conv, "outbound", "please confirm the address", reply_key="confirm_address")
    repo.transition(conn, t, cid, State.CONFIRMING)
    repo.set_proposal(conn, t, cid, Proposal("address_update", (("line1", LINE1), ("pincode", "411021"))))
    iid = repo.confirm_and_create_intent(conn, t, cid, "address_update", {"line1": LINE1, "pincode": "411021"})
    repo.settle_intent(conn, t, iid, "sent")
    repo.settle_intent(conn, t, iid, "confirmed", {"status_code": 200, "readback": "present"})
    conn.commit()
    return t, cid, conv, iid


def all_event_text(conn, cid):
    return json.dumps([e["data"] for e in conn.execute("SELECT data FROM events WHERE case_id = %s", (cid,)).fetchall()])


# ---- messages ---------------------------------------------------------------------------------

def test_messages_are_ordered_and_gapless(conn):
    t, cid, conv = make_case(conn)
    for i in range(3):
        repo.add_message(conn, t, conv, "inbound", f"m{i}")
    assert [m["seq"] for m in repo.operator_messages(conn, t, conv)] == [1, 2, 3]


def test_concurrent_messages_get_distinct_sequence_numbers(conn):
    from tests.test_repo import in_threads
    t, cid, conv = make_case(conn)
    out = in_threads([lambda c, i=i: repo.add_message(c, t, conv, "inbound", f"m{i}") for i in range(6)])
    assert not [o for o in out if isinstance(o, Exception)]
    assert sorted(m["seq"] for m in repo.operator_messages(conn, t, conv)) == [1, 2, 3, 4, 5, 6]


def test_outbound_messages_start_unreleased_and_never_count_as_customer_authored(conn):
    t, cid, conv = make_case(conn)
    m = repo.add_message(conn, t, conv, "outbound", "hello", reply_key="greeting")
    row = repo.operator_messages(conn, t, conv)[0]
    assert row["author"] == "agent" and row["released_at"] is None and row["withheld_at"] is None


def test_one_conversation_per_case(conn):
    t, cid, conv = make_case(conn)
    assert repo.open_conversation(conn, t, cid, "eval") == conv


def test_empty_message_is_refused(conn):
    t, cid, conv = make_case(conn)
    with pytest.raises(ValueError):
        repo.add_message(conn, t, conv, "inbound", "")


# ---- events: allow-list -----------------------------------------------------------------------

def test_unknown_kind_is_refused(conn):
    t, cid, conv = make_case(conn)
    with pytest.raises(events.InvalidEvent):
        repo.append_event(conn, t, cid, "free_form_note", "system", {})


@pytest.mark.parametrize("kind,data", [
    ("outbound", {"reply_key": "x", "text": "hello"}),                       # unknown field
    ("outbound", {"reply_key": "call me on 9876543210"}),                     # sentence
    ("outbound", {"reply_key": "r9876543210"}),                               # digit run
    ("outbound", {"reply_key": "411021"}),                                    # pincode, also not a code
    ("case_created", {"reason_code": "flat 12 shivaji nagar"}),
    ("state_change", {"from": "detected", "to": "contacted", "reason": "customer said yes please"}),
    ("state_change", {"from": "detected", "to": "nowhere"}),
    ("message_received", {"message_id": 1, "seq": 1, "language": "ramesh kulkarni"}),
    ("interpretation", {"message_id": 1, "intent": "reschedule", "confidence": 1.5}),
    ("interpretation", {"message_id": 1, "intent": "reschedule", "confidence": 0.9, "fields_present": ["line one"]}),
    ("intent_confirmed", {"intent_id": "not-a-uuid"}),
    ("intent_confirmed", {"intent_id": "00000000-0000-0000-0000-000000000001", "status_code": 99}),
    ("intent_confirmed", {"intent_id": "00000000-0000-0000-0000-000000000001", "body": "{...}"}),
    ("pii_purged", {"messages": -1, "contacts": 0, "intents": 0, "proposal_cleared": False}),
    ("opt_out", {"state_before": "contacted"}),
])
def test_malformed_payloads_never_reach_the_log(conn, kind, data):
    t, cid, conv = make_case(conn)
    before = conn.execute("SELECT count(*) AS n FROM events").fetchone()["n"]
    with pytest.raises(events.InvalidEvent):
        repo.append_event(conn, t, cid, kind, "system", data)
    conn.rollback()
    assert conn.execute("SELECT count(*) AS n FROM events").fetchone()["n"] == before


def test_a_rejected_payload_does_not_echo_its_values():
    secret = "9876543210 flat 12 shivaji nagar"
    with pytest.raises(events.InvalidEvent) as e:
        events.validate("outbound", {"reply_key": secret, "text": secret})
    assert "9876543210" not in str(e.value) and "shivaji" not in str(e.value)
    assert "reply_key" in str(e.value) and "text" in str(e.value)


def test_every_kind_has_a_model_with_forbidden_extras():
    for kind, model in events.KINDS.items():
        assert model.model_config["extra"] == "forbid", kind


def test_every_kind_the_repo_writes_is_registered():
    src = inspect.getsource(repo)
    used = set(re.findall(r'append_event\(conn, [^,]+, [^,]+, "([a-z_]+)"', src))
    assert used, "pattern matched nothing"
    assert used <= set(events.KINDS), used - set(events.KINDS)


def test_valid_payloads_round_trip(conn):
    t, cid, conv = make_case(conn)
    repo.append_event(conn, t, cid, "interpretation", "model",
                      {"message_id": 1, "intent": "address_update", "confidence": 0.8, "fields_present": ["line1", "landmark"]})
    repo.append_event(conn, t, cid, "decision", "policy", {"rule": "R11_need_pincode_check", "action": "check_pincode"})
    kinds = [e["kind"] for e in repo.timeline(conn, t, cid)]
    assert "interpretation" in kinds and "decision" in kinds


# ---- events hold no personal data, end to end ---------------------------------------------------

def test_a_full_flow_leaves_no_personal_data_in_events(conn):
    t, cid, conv, iid = full_case(conn)
    repo.set_opted_out(conn, t, cid)  # terminal, flag only
    blob = all_event_text(conn, cid)
    for needle in (PHONE, NAME, LINE1, "411021", "shivaji", "ramesh", "please confirm"):
        assert needle.lower() not in blob.lower(), needle
    assert find_leaks(blob, KnownPII(name=NAME, phone=PHONE, line1=LINE1, city="pune", pincode="411021")) == []
    assert not re.search(r"\d{5,}", re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "", blob))


# ---- purge ------------------------------------------------------------------------------------

def test_purge_removes_personal_data_and_keeps_the_audit_trail(conn):
    t, cid, conv, iid = full_case(conn)
    ev_before = [(e["kind"], e["actor"]) for e in repo.timeline(conn, t, cid)]
    assert repo.purge_personal_data(conn, t, cid) is True
    conn.commit()
    assert conn.execute("SELECT count(*) AS n FROM case_contact WHERE case_id = %s", (cid,)).fetchone()["n"] == 0
    msgs = repo.operator_messages(conn, t, conv)
    assert len(msgs) == 2 and all(m["text"] is None and m["text_purged_at"] for m in msgs)
    assert [m["seq"] for m in msgs] == [1, 2] and msgs[1]["reply_key"] == "confirm_address"
    case = conn.execute("SELECT proposal, pii_purged_at, state FROM cases WHERE id = %s", (cid,)).fetchone()
    assert case["proposal"] is None and case["pii_purged_at"] and case["state"] == "resolved"
    intent = conn.execute("SELECT payload, status, closed_at FROM intents WHERE id = %s", (iid,)).fetchone()
    assert intent["payload"] == {"redacted": True} and intent["status"] == "confirmed" and intent["closed_at"]
    ev_after = [(e["kind"], e["actor"]) for e in repo.timeline(conn, t, cid)]
    assert ev_after[:-1] == ev_before and ev_after[-1] == ("pii_purged", "system")
    last = repo.timeline(conn, t, cid)[-1]["data"]
    assert last == {"messages": 2, "contacts": 1, "intents": 1, "proposal_cleared": False}
    dump = json.dumps(conn.execute("SELECT * FROM messages").fetchall(), default=str) + \
        json.dumps(conn.execute("SELECT payload, proposal FROM intents, cases WHERE cases.id = intents.case_id").fetchall(), default=str)
    for needle in (PHONE, LINE1, "411021", NAME):
        assert needle not in dump


def test_purge_twice_is_a_no_op(conn):
    t, cid, conv, iid = full_case(conn)
    assert repo.purge_personal_data(conn, t, cid) is True
    n = len(repo.timeline(conn, t, cid))
    assert repo.purge_personal_data(conn, t, cid) is False
    assert len(repo.timeline(conn, t, cid)) == n


def test_purge_refuses_a_live_case_and_changes_nothing(conn):
    t, cid, conv = make_case(conn, state=State.COLLECTING)
    repo.add_message(conn, t, conv, "inbound", WORDS)
    conn.commit()
    with pytest.raises(repo.PurgeBlocked):
        repo.purge_personal_data(conn, t, cid)
    conn.rollback()
    assert repo.operator_messages(conn, t, conv)[0]["text"] == WORDS
    assert conn.execute("SELECT count(*) AS n FROM case_contact").fetchone()["n"] == 1


def test_purge_refuses_while_a_write_is_open(conn):
    t, cid, conv = make_case(conn, awb="OPEN", state=State.CONFIRMING)
    iid = repo.confirm_and_create_intent(conn, t, cid, "address_update", {"line1": LINE1, "pincode": "411021"})
    repo.begin_send(conn, t, iid)
    repo.settle_intent(conn, t, iid, "unknown")
    repo.mark_needs_review(conn, t, iid, "window_unknown")     # a person owns it, the intent is not finished
    repo.transition(conn, t, cid, State.CLOSED)
    conn.commit()
    with pytest.raises(repo.PurgeBlocked, match="unfinished intent"):
        repo.purge_personal_data(conn, t, cid)
    conn.rollback()
    assert conn.execute("SELECT payload FROM intents WHERE id = %s", (iid,)).fetchone()["payload"]["line1"] == LINE1


def test_a_failed_purge_leaves_nothing_half_done_even_if_the_caller_commits(conn, monkeypatch):
    t, cid, conv, iid = full_case(conn)
    real = repo.append_event

    def boom(c, tenant, case, kind, *a, **k):
        if kind == "pii_purged":
            raise RuntimeError("disk full")
        return real(c, tenant, case, kind, *a, **k)

    monkeypatch.setattr(repo, "append_event", boom)
    with pytest.raises(RuntimeError):
        repo.purge_personal_data(conn, t, cid)
    conn.commit()  # a careless caller commits anyway
    assert conn.execute("SELECT count(*) AS n FROM case_contact WHERE case_id = %s", (cid,)).fetchone()["n"] == 1
    assert repo.operator_messages(conn, t, conv)[0]["text"] == WORDS
    assert conn.execute("SELECT pii_purged_at FROM cases WHERE id = %s", (cid,)).fetchone()["pii_purged_at"] is None
    assert conn.execute("SELECT payload FROM intents WHERE id = %s", (iid,)).fetchone()["payload"]["line1"] == LINE1
    assert not [e for e in repo.timeline(conn, t, cid) if e["kind"] == "pii_purged"]


# ---- retention --------------------------------------------------------------------------------

def age(conn, cid, when):
    conn.execute("UPDATE cases SET updated_at = %s WHERE id = %s", (when, cid))
    conn.execute("UPDATE messages SET created_at = %s WHERE conversation_id IN (SELECT id FROM conversations WHERE case_id = %s)",
                 (when, cid))
    conn.commit()


NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def test_retention_boundary_is_inclusive_to_the_second(conn):
    t, cid, conv, iid = full_case(conn)
    age(conn, cid, NOW - timedelta(days=30))
    assert repo.purge_expired(conn, t, 30, NOW + timedelta(seconds=-1))["purged"] == []
    conn.commit()
    assert repo.purge_expired(conn, t, 30, NOW)["purged"] == [cid]


def test_recent_message_keeps_an_old_case_alive(conn):
    t, cid, conv, iid = full_case(conn)
    age(conn, cid, NOW - timedelta(days=90))
    conn.execute("UPDATE messages SET created_at = %s WHERE conversation_id = %s AND seq = 2",
                 (NOW - timedelta(days=2), conv))
    conn.commit()
    assert repo.purge_expired(conn, t, 30, NOW)["purged"] == []


def test_unset_retention_purges_nothing(conn):
    t, cid, conv, iid = full_case(conn)
    age(conn, cid, NOW - timedelta(days=900))
    assert repo.purge_expired(conn, t, None, NOW) == {"purged": [], "failed": [], "skipped": "retention_unset"}
    assert repo.operator_messages(conn, t, conv)[0]["text"] == WORDS


def test_expired_purge_skips_live_cases_and_is_repeatable(conn):
    t, done, conv, _ = full_case(conn, awb="DONE")
    _, live, live_conv = make_case(conn, awb="LIVE")
    repo.add_message(conn, t, live_conv, "inbound", WORDS)
    conn.commit()
    age(conn, done, NOW - timedelta(days=60))
    age(conn, live, NOW - timedelta(days=60))
    assert repo.purge_expired(conn, t, 30, NOW)["purged"] == [done]
    conn.commit()
    assert repo.purge_expired(conn, t, 30, NOW)["purged"] == []
    assert repo.operator_messages(conn, t, live_conv)[0]["text"] == WORDS


def test_one_failing_case_does_not_stop_the_rest(conn, monkeypatch):
    t, a, _, _ = full_case(conn, awb="A")
    _, b, _, _ = full_case(conn, awb="B")
    age(conn, a, NOW - timedelta(days=60))
    age(conn, b, NOW - timedelta(days=59))
    real = repo.purge_personal_data

    def flaky(c, tenant, case):
        if case == a:
            raise RuntimeError("boom")
        return real(c, tenant, case)

    monkeypatch.setattr(repo, "purge_personal_data", flaky)
    res = repo.purge_expired(conn, t, 30, NOW)
    assert res["purged"] == [b] and res["failed"] == [(a, "RuntimeError")]


# ---- tenant isolation -------------------------------------------------------------------------

@pytest.fixture
def two(conn):
    t, cid, conv, iid = full_case(conn, "key-a", "AWB1")
    other = repo.ensure_tenant(conn, "key-b")
    conn.commit()
    return t, other, cid, conv


def snapshot_of_a(conn, cid, conv):
    conn.rollback()
    return (json.dumps(conn.execute("SELECT * FROM messages ORDER BY id").fetchall(), default=str),
            conn.execute("SELECT count(*) AS n FROM case_contact").fetchone()["n"],
            conn.execute("SELECT pii_purged_at FROM cases WHERE id = %s", (cid,)).fetchone()["pii_purged_at"])


@pytest.mark.parametrize("call,expected", [
    (lambda c, b, cid, conv: repo.open_conversation(c, b, cid, "eval"), repo.CaseNotFound),
    (lambda c, b, cid, conv: repo.add_message(c, b, conv, "inbound", "hi"), repo.ConversationNotFound),
    (lambda c, b, cid, conv: repo.operator_messages(c, b, conv), repo.ConversationNotFound),
    (lambda c, b, cid, conv: repo.purge_personal_data(c, b, cid), repo.CaseNotFound),
])
def test_foreign_tenant_cannot_touch_conversations_or_purge(conn, two, call, expected):
    a, b, cid, conv = two
    before = snapshot_of_a(conn, cid, conv)
    with pytest.raises(expected):
        call(conn, b, cid, conv)
    assert snapshot_of_a(conn, cid, conv) == before


def test_foreign_tenant_expired_purge_only_sees_its_own_cases(conn, two):
    a, b, cid, conv = two
    age(conn, cid, NOW - timedelta(days=500))
    assert repo.purge_expired(conn, b, 1, NOW)["purged"] == []
    conn.commit()
    assert repo.operator_messages(conn, a, conv)[0]["text"] == WORDS


def test_message_cannot_point_at_another_tenants_conversation_even_in_raw_sql(conn, two):
    a, b, cid, conv = two
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO messages (tenant_id, conversation_id, seq, direction, author, text)"
                     " VALUES (%s,%s,99,'inbound','customer','x')", (b, conv))


def test_purge_functions_are_in_the_isolation_guard():
    names = {"open_conversation", "add_message", "operator_messages", "purge_personal_data"}
    for n in names:
        params = list(inspect.signature(getattr(repo, n)).parameters)
        assert params[:2] == ["conn", "tenant_id"], n


def test_events_stay_append_only_after_a_purge(conn):
    t, cid, conv, iid = full_case(conn)
    repo.purge_personal_data(conn, t, cid)
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM events WHERE case_id = %s", (cid,))
