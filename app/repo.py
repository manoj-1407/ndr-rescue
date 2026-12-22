"""all reads and writes of internal state. every function takes an open transaction and the tenant
id first, and every statement filters on it: there is no lookup by id alone. a case or intent that
belongs to another tenant behaves exactly like one that does not exist.

writes lock the case row first, so two requests for the same case are serialised by postgres and the
state machine sees one consistent view. lock order is always case, then intent."""
from __future__ import annotations

import uuid

import psycopg
from psycopg.types.json import Jsonb

from .policy import CaseSnapshot, Proposal
from .states import State, IllegalTransition, apply_opt_out, check_transition

OPEN_INTENT = ("pending", "sent", "unknown")
# what an intent may do next. sent->unknown is the lost-response case; unknown->sent is the retry
# that reuses the same id (and so the same idempotency key).
INTENT_EDGES = {
    "pending": {"sent", "superseded", "cancelled"},
    "sent": {"confirmed", "failed", "unknown"},
    "unknown": {"confirmed", "failed", "sent"},
}


class CaseNotFound(Exception):
    pass


class OptedOut(Exception):
    pass


class OpenIntentExists(Exception):
    pass


class IntentNotSupersedable(Exception):
    pass


class IllegalIntentMove(Exception):
    pass


class IntentNotFound(Exception):
    pass


def ensure_tenant(conn, key_hash: str) -> int:
    row = conn.execute(
        "INSERT INTO tenants (key_hash) VALUES (%s) ON CONFLICT (key_hash) DO UPDATE SET key_hash = EXCLUDED.key_hash RETURNING id",
        (key_hash,),
    ).fetchone()
    return row["id"]


def create_case(conn, tenant_id: int, awb: str, reason_code: str, payment_mode: str, attempt_no: int,
                ndr_id: str | None = None, contact: dict | None = None) -> uuid.UUID:
    row = conn.execute(
        """INSERT INTO cases (tenant_id, awb, ndr_id, reason_code, payment_mode, attempt_no)
           VALUES (%s,%s,%s,%s,%s,%s)
           ON CONFLICT (tenant_id, awb) DO UPDATE SET awb = EXCLUDED.awb RETURNING id, (xmax = 0) AS inserted""",
        (tenant_id, awb, ndr_id, reason_code, payment_mode, attempt_no),
    ).fetchone()
    if row["inserted"]:
        if contact:
            conn.execute(
                "INSERT INTO case_contact (case_id, tenant_id, name, phone, line1, city, pincode) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (row["id"], tenant_id, contact.get("name"), contact.get("phone"), contact.get("line1"),
                 contact.get("city"), contact.get("pincode")),
            )
        append_event(conn, tenant_id, row["id"], "case_created", "system", {"reason_code": reason_code})
    return row["id"]


def append_event(conn, tenant_id: int, case_id, kind: str, actor: str, data: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO events (case_id, tenant_id, kind, actor, data) VALUES (%s,%s,%s,%s,%s)",
        (case_id, tenant_id, kind, actor, Jsonb(data or {})),
    )


def lock_case(conn, tenant_id: int, case_id) -> dict:
    row = conn.execute("SELECT * FROM cases WHERE id = %s AND tenant_id = %s FOR UPDATE",
                       (case_id, tenant_id)).fetchone()
    if row is None:
        raise CaseNotFound(str(case_id))
    return row


def _move(conn, case: dict, to_state: State, actor: str, reason: str | None) -> None:
    check_transition(State(case["state"]), to_state)
    conn.execute("UPDATE cases SET state = %s, updated_at = now() WHERE id = %s AND tenant_id = %s",
                 (to_state.value, case["id"], case["tenant_id"]))
    append_event(conn, case["tenant_id"], case["id"], "state_change", actor,
                 {"from": case["state"], "to": to_state.value, "reason": reason})
    case["state"] = to_state.value


def transition(conn, tenant_id: int, case_id, to_state: State, actor: str = "policy", reason: str | None = None) -> None:
    _move(conn, lock_case(conn, tenant_id, case_id), to_state, actor, reason)


def set_proposal(conn, tenant_id: int, case_id, proposal: Proposal | None) -> None:
    lock_case(conn, tenant_id, case_id)
    value = None if proposal is None else Jsonb({"kind": proposal.kind, "data": dict(proposal.data)})
    conn.execute("UPDATE cases SET proposal = %s, updated_at = now() WHERE id = %s AND tenant_id = %s",
                 (value, case_id, tenant_id))


def open_intent(conn, tenant_id: int, case_id, for_update: bool = False) -> dict | None:
    q = "SELECT * FROM intents WHERE case_id = %s AND tenant_id = %s AND status IN ('pending','sent','unknown')"
    return conn.execute(q + (" FOR UPDATE" if for_update else ""), (case_id, tenant_id)).fetchone()


def confirm_and_create_intent(conn, tenant_id: int, case_id, kind: str, payload: dict, supersedes=None) -> uuid.UUID:
    """the customer said yes. in one transaction: check the case is confirming, persist the intent
    (its id becomes the tms idempotency key) and move to write_pending."""
    case = lock_case(conn, tenant_id, case_id)
    if case["state"] != State.CONFIRMING.value:
        raise IllegalTransition(State(case["state"]), State.WRITE_PENDING)
    if open_intent(conn, tenant_id, case_id) is not None:
        raise OpenIntentExists(str(case_id))
    row = conn.execute(
        "INSERT INTO intents (case_id, tenant_id, kind, payload, supersedes) VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (case_id, case["tenant_id"], kind, Jsonb(payload), supersedes),
    ).fetchone()
    append_event(conn, tenant_id, case_id, "intent_created", "policy",
                 {"intent_id": str(row["id"]), "kind": kind, "supersedes": str(supersedes) if supersedes else None})
    _move(conn, case, State.WRITE_PENDING, "policy", "customer confirmed")
    conn.execute("UPDATE cases SET proposal = NULL WHERE id = %s AND tenant_id = %s", (case_id, tenant_id))
    return row["id"]


def supersede_pending_intent(conn, tenant_id: int, case_id) -> uuid.UUID | None:
    """the customer changed their mind. only an unsent intent can be replaced; once it has gone to
    the tms (sent / unknown) we must wait for the outcome instead of racing it."""
    case = lock_case(conn, tenant_id, case_id)
    intent = open_intent(conn, tenant_id, case_id, for_update=True)
    if intent is None:
        return None
    if intent["status"] != "pending":
        raise IntentNotSupersedable(intent["status"])
    conn.execute("UPDATE intents SET status = 'superseded', closed_at = now() WHERE id = %s AND tenant_id = %s",
                 (intent["id"], tenant_id))
    append_event(conn, tenant_id, case_id, "intent_superseded", "policy", {"intent_id": str(intent["id"])})
    if case["state"] == State.WRITE_PENDING.value:
        _move(conn, case, State.CONFIRMING, "policy", "customer changed the request")
    return intent["id"]


def claim_next_intent(conn) -> dict | None:
    """worker entry point, the one function that is not tenant scoped: it pops the oldest pending
    intent of any tenant and returns the row, whose `tenant_id` the worker then uses for everything
    else. SKIP LOCKED means parallel workers never take the same row, and a row held by a crashed
    worker is released when its transaction dies. replaced by the jobs table in increment 5."""
    return conn.execute(
        """UPDATE intents SET status = 'sent', sent_at = now(), attempts = attempts + 1
           WHERE id = (SELECT id FROM intents WHERE status = 'pending'
                       ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
           RETURNING *"""
    ).fetchone()


def settle_intent(conn, tenant_id: int, intent_id, status: str, evidence: dict | None = None) -> None:
    """record what happened to a write. `confirmed` must come from a tms read-back, not from a
    2xx alone; that rule belongs to the executor, this function only enforces legal moves."""
    probe = conn.execute("SELECT case_id FROM intents WHERE id = %s AND tenant_id = %s",
                         (intent_id, tenant_id)).fetchone()
    if probe is None:
        raise IntentNotFound(str(intent_id))
    case = lock_case(conn, tenant_id, probe["case_id"])
    intent = conn.execute("SELECT * FROM intents WHERE id = %s AND tenant_id = %s FOR UPDATE",
                          (intent_id, tenant_id)).fetchone()
    if status not in INTENT_EDGES.get(intent["status"], set()):
        raise IllegalIntentMove(f"{intent['status']} -> {status}")
    closes = status in ("confirmed", "failed")
    conn.execute(
        "UPDATE intents SET status = %s, closed_at = CASE WHEN %s THEN now() ELSE closed_at END,"
        " attempts = attempts + CASE WHEN %s = 'sent' THEN 1 ELSE 0 END WHERE id = %s AND tenant_id = %s",
        (status, closes, status, intent_id, tenant_id),
    )
    append_event(conn, tenant_id, case["id"], f"intent_{status}", "tms" if status != "sent" else "system",
                 {"intent_id": str(intent_id), **(evidence or {})})
    state = State(case["state"])
    if status == "confirmed" and state in (State.WRITE_PENDING, State.UNCERTAIN):
        goal = State.RTO_CONFIRMED if intent["kind"] == "rto" else State.RESOLVED
        _move(conn, case, goal, "tms", "read-back confirmed")
    elif status == "unknown" and state is State.WRITE_PENDING:
        _move(conn, case, State.UNCERTAIN, "system", "response lost or ambiguous")
    elif status == "sent" and state is State.UNCERTAIN:
        _move(conn, case, State.WRITE_PENDING, "system", "retry with the same idempotency key")
    elif status == "failed":
        # a rejected write goes back to the customer; an uncertain one that cannot be verified is a human's
        _move(conn, case, State.COLLECTING if state is State.WRITE_PENDING else State.ESCALATED,
              "tms", "write failed")


def set_opted_out(conn, tenant_id: int, case_id, source: str = "customer") -> State:
    case = lock_case(conn, tenant_id, case_id)
    before = State(case["state"])
    new_state, _ = apply_opt_out(before)
    conn.execute("UPDATE cases SET opted_out = true, state = %s, updated_at = now() WHERE id = %s AND tenant_id = %s",
                 (new_state.value, case_id, tenant_id))
    if not case["opted_out"]:
        append_event(conn, tenant_id, case_id, "opt_out", source,
                     {"state_before": before.value, "state_after": new_state.value})
    return new_state


def record_outbound(conn, tenant_id: int, case_id, reply_key: str, reminder: bool = False) -> None:
    """every message we send goes through here. the consent check and the write happen under the
    same row lock as set_opted_out, so a reminder cannot slip out after a stop."""
    case = lock_case(conn, tenant_id, case_id)
    if case["opted_out"]:
        raise OptedOut(str(case_id))
    conn.execute(
        "UPDATE cases SET last_outbound_at = now(), reminder_count = reminder_count + %s, updated_at = now()"
        " WHERE id = %s AND tenant_id = %s",
        (1 if reminder else 0, case_id, tenant_id),
    )
    append_event(conn, tenant_id, case_id, "outbound", "agent", {"reply_key": reply_key})


def snapshot(conn, tenant_id: int, case_id) -> CaseSnapshot:
    c = conn.execute("SELECT * FROM cases WHERE id = %s AND tenant_id = %s", (case_id, tenant_id)).fetchone()
    if c is None:
        raise CaseNotFound(str(case_id))
    intent = open_intent(conn, tenant_id, case_id)
    prop = None
    if c["proposal"]:
        prop = Proposal(c["proposal"]["kind"], tuple(sorted((k, str(v)) for k, v in c["proposal"]["data"].items())))
    return CaseSnapshot(
        state=State(c["state"]), reason_code=c["reason_code"], payment_mode=c["payment_mode"],
        attempt_no=c["attempt_no"], opted_out=c["opted_out"], clarify_count=c["clarify_count"],
        pincode_rejections=c["pincode_rejections"], proposal=prop, reminder_count=c["reminder_count"],
        last_outbound_at=c["last_outbound_at"], open_intent_status=intent["status"] if intent else None,
    )


def timeline(conn, tenant_id: int, case_id) -> list[dict]:
    if conn.execute("SELECT 1 FROM cases WHERE id = %s AND tenant_id = %s", (case_id, tenant_id)).fetchone() is None:
        raise CaseNotFound(str(case_id))
    return conn.execute(
        "SELECT id, at, kind, actor, data FROM events WHERE case_id = %s AND tenant_id = %s ORDER BY id",
        (case_id, tenant_id),
    ).fetchall()
