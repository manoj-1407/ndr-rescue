"""tenant isolation. tenant B must not be able to see or change anything of tenant A, through the
repo functions or through raw sql."""
import inspect
import uuid

import psycopg
import pytest

from app import repo
from app.policy import Proposal
from app.states import State

PAYLOAD = {"date": "2026-12-23", "slot": "morning"}


@pytest.fixture
def world(conn):
    a = repo.ensure_tenant(conn, "key-a")
    b = repo.ensure_tenant(conn, "key-b")
    case_a = repo.create_case(conn, a, "AWB1", "CUSTOMER_NOT_REACHABLE", "COD", 1,
                              contact={"name": "A", "phone": "9876543210"})
    conn.execute("UPDATE cases SET state = 'confirming' WHERE id = %s", (case_a,))
    intent_a = repo.confirm_and_create_intent(conn, a, case_a, "reschedule", PAYLOAD)
    conn.commit()
    return a, b, case_a, intent_a


def fingerprint(conn, tenant, case_id):
    conn.commit()
    c = conn.execute("SELECT state, opted_out, proposal, reminder_count, last_outbound_at FROM cases WHERE id = %s",
                     (case_id,)).fetchone()
    i = conn.execute("SELECT id, status, attempts FROM intents WHERE case_id = %s ORDER BY created_at", (case_id,)).fetchall()
    e = conn.execute("SELECT count(*) AS n FROM events WHERE case_id = %s", (case_id,)).fetchone()["n"]
    return c, i, e


# every call is made as tenant B against tenant A's ids
FOREIGN_CALLS = {
    "lock_case": (lambda c, b, case, intent: repo.lock_case(c, b, case), repo.CaseNotFound),
    "transition": (lambda c, b, case, intent: repo.transition(c, b, case, State.CLOSED), repo.CaseNotFound),
    "set_proposal": (lambda c, b, case, intent: repo.set_proposal(c, b, case, Proposal("rto")), repo.CaseNotFound),
    "confirm_and_create_intent": (lambda c, b, case, intent: repo.confirm_and_create_intent(c, b, case, "rto", {}), repo.CaseNotFound),
    "supersede_pending_intent": (lambda c, b, case, intent: repo.supersede_pending_intent(c, b, case), repo.CaseNotFound),
    "settle_intent": (lambda c, b, case, intent: repo.settle_intent(c, b, intent, "sent"), repo.IntentNotFound),
    "set_opted_out": (lambda c, b, case, intent: repo.set_opted_out(c, b, case), repo.CaseNotFound),
    "record_outbound": (lambda c, b, case, intent: repo.record_outbound(c, b, case, "x"), repo.CaseNotFound),
    "begin_send": (lambda c, b, case, intent: repo.begin_send(c, b, intent), repo.IntentNotFound),
    "get_intent": (lambda c, b, case, intent: repo.get_intent(c, b, intent), repo.IntentNotFound),
    "note_write_ack": (lambda c, b, case, intent: repo.note_write_ack(c, b, intent), repo.IntentNotFound),
    "record_readback": (lambda c, b, case, intent: repo.record_readback(c, b, intent, "absent"), repo.IntentNotFound),
    "mark_needs_review": (lambda c, b, case, intent: repo.mark_needs_review(c, b, intent, "x"), repo.IntentNotFound),
    "set_language": (lambda c, b, case, intent: repo.set_language(c, b, case, "en"), repo.CaseNotFound),
    "case_intents": (lambda c, b, case, intent: repo.case_intents(c, b, case), repo.CaseNotFound),
    "bump_counter": (lambda c, b, case, intent: repo.bump_counter(c, b, case, "clarify_count"), repo.CaseNotFound),
    "case_info": (lambda c, b, case, intent: repo.case_info(c, b, case), repo.CaseNotFound),
    "known_contact": (lambda c, b, case, intent: repo.known_contact(c, b, case), repo.CaseNotFound),
    "snapshot": (lambda c, b, case, intent: repo.snapshot(c, b, case), repo.CaseNotFound),
    "timeline": (lambda c, b, case, intent: repo.timeline(c, b, case), repo.CaseNotFound),
}


@pytest.mark.parametrize("name", sorted(FOREIGN_CALLS))
def test_another_tenant_cannot_use_a_case_or_intent_it_does_not_own(conn, world, name):
    a, b, case_a, intent_a = world
    before = fingerprint(conn, a, case_a)
    call, expected = FOREIGN_CALLS[name]
    with pytest.raises(expected):
        call(conn, b, case_a, intent_a)
    conn.rollback()
    assert fingerprint(conn, a, case_a) == before, "tenant A's data must be untouched"


def test_open_intent_of_a_foreign_case_is_simply_absent(conn, world):
    a, b, case_a, _ = world
    assert repo.open_intent(conn, b, case_a) is None
    assert repo.open_intent(conn, a, case_a) is not None


def test_every_repo_function_is_covered_by_this_matrix():
    """a new function that takes an id must be added to FOREIGN_CALLS, or be explicitly exempt."""
    # the message and purge functions have their own matrix in test_messages.py
    exempt = {"ensure_tenant", "create_case", "append_event", "open_intent",
              "open_conversation", "add_message", "operator_messages", "purge_personal_data", "purge_expired",
              # credentials: matrix in test_crypto.py; the two sweeps are cross-tenant by design
              "store_credential", "load_credential", "clear_idle_credentials", "rotate_credentials",
              "resolve_conversation",
              "list_cases", "state_counts"}   # listings: no id to forge, see test_listings_show_only_own_tenant; the one lookup by id alone, see its docstring and test_service
    public = {n for n, f in inspect.getmembers(repo, inspect.isfunction)
              if not n.startswith("_") and f.__module__ == repo.__name__}
    assert public - exempt == set(FOREIGN_CALLS), public - exempt ^ set(FOREIGN_CALLS)


def test_every_tenant_scoped_function_takes_the_tenant_first():
    for name, f in inspect.getmembers(repo, inspect.isfunction):
        if name.startswith("_") or f.__module__ != repo.__name__ or name in {"ensure_tenant", "clear_idle_credentials", "rotate_credentials", "resolve_conversation"}:
            continue
        params = list(inspect.signature(f).parameters)
        assert params[1] == "tenant_id", f"{name}{params[:3]} must take tenant_id right after conn"


def test_same_awb_in_two_tenants_is_two_cases(conn, world):
    a, b, case_a, _ = world
    case_b = repo.create_case(conn, b, "AWB1", "ADDRESS_ISSUE", "COD", 1)
    conn.commit()
    assert case_b != case_a
    assert repo.snapshot(conn, b, case_b).reason_code == "ADDRESS_ISSUE"
    assert repo.snapshot(conn, a, case_a).reason_code == "CUSTOMER_NOT_REACHABLE"


def test_each_tenant_sees_only_its_own_timeline(conn, world):
    a, b, case_a, _ = world
    case_b = repo.create_case(conn, b, "AWB1", "ADDRESS_ISSUE", "COD", 1)
    conn.commit()
    assert {e["kind"] for e in repo.timeline(conn, a, case_a)} >= {"case_created", "intent_created"}
    assert [e["kind"] for e in repo.timeline(conn, b, case_b)] == ["case_created"]


# ---- the database enforces it too, even if the python layer is bypassed --------------------------

def test_an_event_cannot_carry_another_tenants_id(conn, world):
    a, b, case_a, _ = world
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO events (case_id, tenant_id, kind, actor) VALUES (%s,%s,'x','system')", (case_a, b))


def test_an_intent_cannot_attach_to_another_tenants_case(conn, world):
    a, b, _, _ = world
    idle = repo.create_case(conn, a, "AWB2", "ADDRESS_ISSUE", "COD", 1)  # no open intent, so only the tenant check can fire
    conn.commit()
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO intents (case_id, tenant_id, kind, payload) VALUES (%s,%s,'rto','{}')", (idle, b))


def test_contact_data_cannot_attach_to_another_tenants_case(conn, world):
    a, b, case_a, _ = world
    case_b = repo.create_case(conn, b, "AWB9", "ADDRESS_ISSUE", "COD", 1)
    conn.commit()
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO case_contact (case_id, tenant_id, name) VALUES (%s,%s,'x')", (case_b, a))


def test_an_intent_cannot_supersede_another_tenants_intent(conn, world):
    a, b, case_a, intent_a = world
    case_b = repo.create_case(conn, b, "AWB9", "ADDRESS_ISSUE", "COD", 1)
    conn.commit()
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO intents (case_id, tenant_id, kind, payload, supersedes) VALUES (%s,%s,'rto','{}',%s)",
                     (case_b, b, intent_a))


def test_migration_0002_upgrades_existing_rows(conn):
    """data written under 0001 must survive the move to 0002, including contact rows that had no tenant."""
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")
    conn.commit()
    from app import db
    first = sorted(db.MIGRATIONS.glob("*.sql"))[0]
    conn.execute("CREATE TABLE schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
    conn.execute(first.read_text())
    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (first.name,))
    t = conn.execute("INSERT INTO tenants (key_hash) VALUES ('k') RETURNING id").fetchone()["id"]
    cid = conn.execute("INSERT INTO cases (tenant_id, awb, reason_code, payment_mode, attempt_no) VALUES (%s,'A','R','COD',1) RETURNING id", (t,)).fetchone()["id"]
    conn.execute("INSERT INTO case_contact (case_id, name) VALUES (%s,'old row')", (cid,))
    conn.commit()
    assert db.migrate(conn)[0] == "0002_tenancy.sql"
    row = conn.execute("SELECT tenant_id, name FROM case_contact WHERE case_id = %s", (cid,)).fetchone()
    assert row == {"tenant_id": t, "name": "old row"}


def test_listings_show_only_their_own_tenant(conn, world):
    a, b, case_a, _ = world
    assert [r["id"] for r in repo.list_cases(conn, a)] == [case_a]
    assert repo.list_cases(conn, b) == [] and repo.state_counts(conn, b) == {}
    assert repo.state_counts(conn, a) == {"write_pending": 1}
