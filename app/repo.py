"""all reads and writes of internal state. every function takes an open transaction and the tenant
id first, and every statement filters on it: there is no lookup by id alone. a case or intent that
belongs to another tenant behaves exactly like one that does not exist.

writes lock the case row first, so two requests for the same case are serialised by postgres and the
state machine sees one consistent view. lock order is always case, then intent."""
from __future__ import annotations

import uuid

import psycopg
from psycopg.types.json import Jsonb

from . import jobs
from .eventlog import append_event
from .crypto import Keyring, Secret
from .policy import CaseSnapshot, Proposal
from .states import State, TERMINAL, IllegalTransition, apply_opt_out, check_transition

OPEN_INTENT = ("pending", "sent", "unknown")
# what an intent may do next. sent->unknown is the lost-response case; unknown->sent is the retry
# that reuses the same id (and so the same idempotency key).
INTENT_EDGES = {
    "pending": {"sent", "superseded", "cancelled"},
    "sent": {"confirmed", "failed", "unknown"},
    "unknown": {"confirmed", "failed", "sent", "needs_review"},
    "needs_review": {"confirmed", "failed"},   # a person decides; the database enforces the same table
}
INTENT_CLOSED = ("confirmed", "failed", "superseded", "cancelled")


class CaseNotFound(Exception):
    pass


class ConversationNotFound(Exception):
    pass


class PurgeBlocked(Exception):
    pass


class NoCredential(Exception):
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
                ndr_id: str | None = None, contact: dict | None = None, brand: str | None = None,
                language: str | None = None) -> uuid.UUID:
    """one case per (tenant, awb, attempt_no). asking again for the same attempt returns the same case."""
    row = conn.execute(
        """INSERT INTO cases (tenant_id, awb, ndr_id, reason_code, payment_mode, attempt_no, brand, language)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (tenant_id, awb, attempt_no) DO UPDATE SET awb = EXCLUDED.awb RETURNING id, (xmax = 0) AS inserted""",
        (tenant_id, awb, ndr_id, reason_code, payment_mode, attempt_no, brand, language),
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
    # outbox: the job that will execute the write commits with the intent, or neither exists
    jobs.enqueue(conn, tenant_id, "execute_intent", {"intent_id": str(row["id"])}, case_id=case_id,
                 dedupe_key=f"execute_intent:{row['id']}", max_attempts=5)
    _move(conn, case, State.WRITE_PENDING, "policy", "customer_confirmed")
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
        _move(conn, case, State.CONFIRMING, "policy", "customer_changed_request")
    return intent["id"]


def begin_send(conn, tenant_id: int, intent_id) -> bool:
    """first step of executing a write: pending -> sent, recorded before the tms is called. returns
    True only for the call that made the move. False means a previous run already got this far, so
    the write may have reached the tms and this run must read back instead of writing again. the
    status is read under the case lock, so two workers cannot both see `pending`."""
    probe = conn.execute("SELECT case_id FROM intents WHERE id = %s AND tenant_id = %s", (intent_id, tenant_id)).fetchone()
    if probe is None:
        raise IntentNotFound(str(intent_id))
    lock_case(conn, tenant_id, probe["case_id"])
    status = conn.execute("SELECT status FROM intents WHERE id = %s AND tenant_id = %s FOR UPDATE",
                          (intent_id, tenant_id)).fetchone()["status"]
    if status != "pending":
        return False
    settle_intent(conn, tenant_id, intent_id, "sent")
    return True


def settle_intent(conn, tenant_id: int, intent_id, status: str, evidence: dict | None = None,
                  via: str = "readback") -> None:
    """record what happened to a write, along the legal edges only (the database checks the same
    table). `confirmed` needs proof: a read-back that said `present`, or a person's decision
    (`via="operator"`, only from needs_review). a 2xx alone never gets here."""
    probe = conn.execute("SELECT case_id FROM intents WHERE id = %s AND tenant_id = %s",
                         (intent_id, tenant_id)).fetchone()
    if probe is None:
        raise IntentNotFound(str(intent_id))
    case = lock_case(conn, tenant_id, probe["case_id"])
    intent = conn.execute("SELECT * FROM intents WHERE id = %s AND tenant_id = %s FOR UPDATE",
                          (intent_id, tenant_id)).fetchone()
    if status not in INTENT_EDGES.get(intent["status"], set()):
        raise IllegalIntentMove(f"{intent['status']} -> {status}")
    if status == "confirmed":
        if via == "operator":
            if intent["status"] != "needs_review":
                raise IllegalIntentMove("operator confirmation is for needs_review only")
        elif (evidence or {}).get("readback") != "present":
            raise IllegalIntentMove("confirmed needs a read-back that found the change")
    closes = status in ("confirmed", "failed")
    conn.execute(
        "UPDATE intents SET status = %s, closed_at = CASE WHEN %s THEN now() ELSE closed_at END,"
        " attempts = attempts + CASE WHEN %s = 'sent' THEN 1 ELSE 0 END,"
        " sent_at = CASE WHEN %s = 'sent' THEN coalesce(sent_at, now()) ELSE sent_at END,"
        " confirmed_via = CASE WHEN %s = 'confirmed' THEN %s ELSE confirmed_via END,"
        " review_reason = CASE WHEN %s = 'needs_review' THEN %s ELSE review_reason END"
        " WHERE id = %s AND tenant_id = %s",
        (status, closes, status, status, status, via, status, (evidence or {}).get("error_code"),
         intent_id, tenant_id),
    )
    actor = "operator" if via == "operator" and status != "sent" else ("tms" if status not in ("sent", "needs_review") else "system")
    append_event(conn, tenant_id, case["id"], f"intent_{status}", actor,
                 {"intent_id": str(intent_id), **(evidence or {})})
    state = State(case["state"])
    if status == "confirmed" and state in (State.WRITE_PENDING, State.UNCERTAIN):
        goal = State.RTO_CONFIRMED if intent["kind"] == "rto" else State.RESOLVED
        _move(conn, case, goal, "tms", "readback_confirmed")
    elif status == "unknown" and state is State.WRITE_PENDING:
        _move(conn, case, State.UNCERTAIN, "system", "response_lost")
    elif status == "sent" and state is State.UNCERTAIN:
        _move(conn, case, State.WRITE_PENDING, "system", "retry_same_key")
    elif status == "needs_review" and state in (State.WRITE_PENDING, State.UNCERTAIN):
        _move(conn, case, State.ESCALATED, "system", "needs_review")   # a person owns it now
    elif status == "failed" and state is not State.ESCALATED:
        # a rejected write goes back to the customer; an uncertain one that cannot be verified is a human's
        _move(conn, case, State.COLLECTING if state is State.WRITE_PENDING else State.ESCALATED,
              "tms", "write_failed")


def mark_needs_review(conn, tenant_id: int, intent_id, reason: str) -> None:
    """reconciliation could not establish the outcome. visible on the timeline (intent_needs_review),
    the case moves to escalated, and the intent is never counted as rescued."""
    settle_intent(conn, tenant_id, intent_id, "needs_review", {"error_code": reason})


def get_intent(conn, tenant_id: int, intent_id) -> dict:
    """one intent with the awb of its case, for the executor. the payload may hold an address: it goes
    to the tms port and nowhere else."""
    row = conn.execute(
        "SELECT i.*, c.awb FROM intents i JOIN cases c ON c.id = i.case_id AND c.tenant_id = i.tenant_id"
        " WHERE i.id = %s AND i.tenant_id = %s", (intent_id, tenant_id)).fetchone()
    if row is None:
        raise IntentNotFound(str(intent_id))
    return row


def note_write_ack(conn, tenant_id: int, intent_id, status_code: int | None = None) -> None:
    """the tms said it accepted the write. recorded, not trusted: confirmation still needs a read-back."""
    probe = get_intent(conn, tenant_id, intent_id)
    lock_case(conn, tenant_id, probe["case_id"])
    n = conn.execute("UPDATE intents SET write_ack_at = coalesce(write_ack_at, now()) WHERE id = %s AND tenant_id = %s"
                     " AND status IN ('sent','unknown')", (intent_id, tenant_id)).rowcount
    if n:
        append_event(conn, tenant_id, probe["case_id"], "intent_write_acked", "tms",
                     {"intent_id": str(intent_id), "status_code": status_code})


def record_readback(conn, tenant_id: int, intent_id, verdict: str) -> int:
    """audit one read-back. anything but `present` counts towards the reconciliation limit. returns
    the running count."""
    probe = get_intent(conn, tenant_id, intent_id)
    lock_case(conn, tenant_id, probe["case_id"])
    n = conn.execute(
        "UPDATE intents SET reconcile_attempts = reconcile_attempts + %s WHERE id = %s AND tenant_id = %s"
        " RETURNING reconcile_attempts", (0 if verdict == "present" else 1, intent_id, tenant_id)).fetchone()["reconcile_attempts"]
    append_event(conn, tenant_id, probe["case_id"], "intent_readback", "tms",
                 {"intent_id": str(intent_id), "readback": verdict, "reconcile_attempts": n})
    return n


def set_opted_out(conn, tenant_id: int, case_id, source: str = "customer", extra: dict | None = None) -> State:
    """the consent flag and its timestamp. clock_timestamp() is taken after the case lock, so it is
    ordered with release(): a release that got the lock first has an earlier released_at."""
    case = lock_case(conn, tenant_id, case_id)
    before = State(case["state"])
    new_state, _ = apply_opt_out(before)
    conn.execute("UPDATE cases SET opted_out = true, opted_out_at = coalesce(opted_out_at, clock_timestamp()),"
                 " state = %s, updated_at = now() WHERE id = %s AND tenant_id = %s",
                 (new_state.value, case_id, tenant_id))
    if not case["opted_out"]:
        append_event(conn, tenant_id, case_id, "opt_out", source,
                     {"state_before": before.value, "state_after": new_state.value, **(extra or {})})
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


# ---- conversations and messages -------------------------------------------------------------
# raw customer words exist only in `messages`. events get ids and enums, see app/events.py.

def open_conversation(conn, tenant_id: int, case_id, channel: str) -> uuid.UUID:
    """one conversation per case. asking again returns the existing one."""
    lock_case(conn, tenant_id, case_id)
    row = conn.execute(
        """INSERT INTO conversations (tenant_id, case_id, channel) VALUES (%s,%s,%s)
           ON CONFLICT (case_id) DO UPDATE SET case_id = EXCLUDED.case_id RETURNING id""",
        (tenant_id, case_id, channel),
    ).fetchone()
    return row["id"]


def _conversation_case(conn, tenant_id: int, conversation_id):
    row = conn.execute("SELECT case_id FROM conversations WHERE id = %s AND tenant_id = %s",
                       (conversation_id, tenant_id)).fetchone()
    if row is None:
        raise ConversationNotFound(str(conversation_id))
    return row["case_id"]


OPT_OUT_ACK = "opt_out_ack"


def add_message(conn, tenant_id: int, conversation_id, direction: str, text: str,
                language: str | None = None, reply_key: str | None = None, author: str | None = None,
                outbound_message_id=None, _is_ack: bool = False) -> dict:
    """append one message under the case lock, so seq is gapless and ordered. an outbound message is
    created unreleased and only becomes visible through outbound.release(). if the customer has
    already opted out it is created withheld, except the single acknowledgement stop writes."""
    if not text:
        raise ValueError("empty message")
    if reply_key == OPT_OUT_ACK and not _is_ack:
        raise ValueError("the opt-out acknowledgement is written by stop only")
    case = lock_case(conn, tenant_id, _conversation_case(conn, tenant_id, conversation_id))
    inbound = direction == "inbound"
    seq = conn.execute("SELECT coalesce(max(seq), 0) + 1 AS n FROM messages WHERE conversation_id = %s AND tenant_id = %s",
                       (conversation_id, tenant_id)).fetchone()["n"]
    withheld = (not inbound) and case["opted_out"] and not _is_ack
    row = conn.execute(
        """INSERT INTO messages (tenant_id, conversation_id, seq, direction, author, text, language, reply_key,
                                 outbound_message_id, withheld_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s, CASE WHEN %s THEN clock_timestamp() END) RETURNING id, seq, withheld_at""",
        (tenant_id, conversation_id, seq, direction, "customer" if inbound else (author or "agent"),
         text, language, reply_key, outbound_message_id, withheld),
    ).fetchone()
    if inbound:
        append_event(conn, tenant_id, case["id"], "message_received", "customer",
                     {"message_id": row["id"], "seq": row["seq"], "language": language})
    else:
        append_event(conn, tenant_id, case["id"], "message_sent", "agent",
                     {"message_id": row["id"], "seq": row["seq"], "reply_key": reply_key})
    return dict(row)


def operator_messages(conn, tenant_id: int, conversation_id) -> list[dict]:
    """every message including unreleased and withheld ones, for the operator console and tests.
    never a customer-facing path: customers get messages from outbound.release() only."""
    _conversation_case(conn, tenant_id, conversation_id)
    return conn.execute(
        "SELECT id, seq, direction, author, text, text_purged_at, language, reply_key, released_at, withheld_at,"
        " created_at FROM messages WHERE conversation_id = %s AND tenant_id = %s ORDER BY seq",
        (conversation_id, tenant_id),
    ).fetchall()


# ---- personal data retention ----------------------------------------------------------------

def purge_personal_data(conn, tenant_id: int, case_id) -> bool:
    """remove everything that can identify the customer, keep everything that proves what happened.
    deleted or blanked: contact row, message text, the pending proposal, payloads of closed intents.
    kept: events (they hold no personal data), message rows without text, intent status and timing.

    refuses a case that is still live or has an open write, because the payload of an open intent
    must stay byte-identical for a retry. returns False when there was nothing left to do, so
    running it twice is harmless. the whole thing is one savepoint: a failure half way leaves the
    case exactly as it was, even if the caller commits afterwards."""
    with conn.transaction():
        case = lock_case(conn, tenant_id, case_id)
        if case["pii_purged_at"] is not None:
            return False
        if State(case["state"]) not in TERMINAL:
            raise PurgeBlocked(f"case is {case['state']}")
        if conn.execute("SELECT 1 FROM intents WHERE case_id = %s AND tenant_id = %s AND status <> ALL(%s)",
                        (case_id, tenant_id, list(INTENT_CLOSED))).fetchone() is not None:
            raise PurgeBlocked("unfinished intent")
        contacts = conn.execute("DELETE FROM case_contact WHERE case_id = %s AND tenant_id = %s",
                                (case_id, tenant_id)).rowcount
        msgs = conn.execute(
            """UPDATE messages m SET text = NULL, text_purged_at = now()
               FROM conversations c
               WHERE m.conversation_id = c.id AND m.tenant_id = c.tenant_id
                 AND c.case_id = %s AND c.tenant_id = %s AND m.text IS NOT NULL""",
            (case_id, tenant_id),
        ).rowcount
        ints = conn.execute(
            "UPDATE intents SET payload = %s WHERE case_id = %s AND tenant_id = %s AND payload <> %s",
            (Jsonb({"redacted": True}), case_id, tenant_id, Jsonb({"redacted": True})),
        ).rowcount
        had_proposal = case["proposal"] is not None
        conn.execute("UPDATE cases SET proposal = NULL, pii_purged_at = now() WHERE id = %s AND tenant_id = %s",
                     (case_id, tenant_id))
        append_event(conn, tenant_id, case_id, "pii_purged", "system",
                     {"messages": msgs, "contacts": contacts, "intents": ints, "proposal_cleared": had_proposal})
    return True


def purge_expired(conn, tenant_id: int, retention_days: int | None, now=None) -> dict:
    """purge every finished case of this tenant whose last activity is at least `retention_days`
    old. unset retention purges nothing (config reports it). each case is its own savepoint, so one
    failure does not stop the rest, and failures are reported by case id and error class only."""
    if retention_days is None:
        return {"purged": [], "failed": [], "skipped": "retention_unset"}
    terminal = [st.value for st in TERMINAL]
    rows = conn.execute(
        """SELECT c.id FROM cases c
           WHERE c.tenant_id = %(t)s AND c.pii_purged_at IS NULL AND c.state = ANY(%(terminal)s)
             AND greatest(c.updated_at, coalesce((SELECT max(m.created_at) FROM messages m
                                                   JOIN conversations v ON v.id = m.conversation_id AND v.tenant_id = m.tenant_id
                                                  WHERE v.case_id = c.id AND v.tenant_id = c.tenant_id), c.updated_at))
                 <= coalesce(%(now)s, now()) - make_interval(days => %(days)s)
           ORDER BY c.updated_at""",
        {"t": tenant_id, "terminal": terminal, "now": now, "days": retention_days},
    ).fetchall()
    purged, failed = [], []
    for r in rows:
        try:
            if purge_personal_data(conn, tenant_id, r["id"]):
                purged.append(r["id"])
        except Exception as e:  # noqa: BLE001 - reported, never re-raised with data attached
            failed.append((r["id"], type(e).__name__))
    return {"purged": purged, "failed": failed, "skipped": None}


# ---- tenant credentials -----------------------------------------------------------------------

def store_credential(conn, tenant_id: int, secret: Secret, keyring: Keyring) -> None:
    """encrypt and replace this tenant's tms credential. the evaluator path calls this on every
    start request, so a restarted worker can still act for the tenant."""
    key_id, blob = keyring.encrypt(secret, tenant_id)
    n = conn.execute(
        """UPDATE tenants SET credential_ciphertext = %s, credential_key_id = %s,
                  credential_stored_at = now(), credential_used_at = now()
           WHERE id = %s""",
        (blob, key_id, tenant_id),
    ).rowcount
    if n == 0:
        raise CaseNotFound(f"tenant {tenant_id}")


def load_credential(conn, tenant_id: int, keyring: Keyring) -> Secret:
    """the one place a credential is decrypted. call it right before the outbound request."""
    row = conn.execute(
        "UPDATE tenants SET credential_used_at = now() WHERE id = %s"
        " RETURNING credential_ciphertext, credential_key_id", (tenant_id,)).fetchone()
    if row is None or row["credential_ciphertext"] is None:
        raise NoCredential(f"tenant {tenant_id}")
    return keyring.decrypt(row["credential_key_id"], row["credential_ciphertext"], tenant_id)


def clear_idle_credentials(conn, retention_days: int | None) -> int:
    """drop ciphertext not used for `retention_days`. unset retention clears nothing. this is a
    maintenance sweep across tenants by nature; it names no tenant and reads no plaintext."""
    if retention_days is None:
        return 0
    return conn.execute(
        """UPDATE tenants SET credential_ciphertext = NULL, credential_key_id = NULL, credential_stored_at = NULL
           WHERE credential_ciphertext IS NOT NULL
             AND credential_used_at <= now() - make_interval(days => %s)""",
        (retention_days,),
    ).rowcount


def rotate_credentials(conn, keyring: Keyring, limit: int = 100) -> int:
    """re-encrypt credentials written under an older key with the active one. a maintenance sweep
    across tenants; each row is decrypted under its own tenant id, so a row can never be rewritten
    for a different tenant. rows another worker holds are skipped. returns how many were rotated."""
    rows = conn.execute(
        """SELECT id, credential_ciphertext, credential_key_id FROM tenants
           WHERE credential_ciphertext IS NOT NULL AND credential_key_id <> %s
           ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED""",
        (keyring.active, limit),
    ).fetchall()
    for r in rows:
        secret = keyring.decrypt(r["credential_key_id"], r["credential_ciphertext"], r["id"])
        key_id, blob = keyring.encrypt(secret, r["id"])
        conn.execute("UPDATE tenants SET credential_ciphertext = %s, credential_key_id = %s WHERE id = %s",
                     (blob, key_id, r["id"]))
    return len(rows)


# ---- small helpers for the conversation service ----------------------------------------------

def resolve_conversation(conn, conversation_id) -> tuple[int, uuid.UUID]:
    """(tenant_id, case_id) of a conversation, for the evaluator route that only knows the id. the id is
    an unguessable uuid handed out at start, a bearer capability; everything after this call is tenant
    scoped. the one lookup by id alone, kept in one place on purpose."""
    row = conn.execute("SELECT tenant_id, case_id FROM conversations WHERE id = %s", (conversation_id,)).fetchone()
    if row is None:
        raise ConversationNotFound(str(conversation_id))
    return row["tenant_id"], row["case_id"]


def bump_counter(conn, tenant_id: int, case_id, column: str, reset: bool = False) -> None:
    if column not in ("clarify_count", "pincode_rejections"):
        raise ValueError(column)
    lock_case(conn, tenant_id, case_id)
    conn.execute(f"UPDATE cases SET {column} = CASE WHEN %s THEN 0 ELSE {column} + 1 END, updated_at = now()"
                 " WHERE id = %s AND tenant_id = %s", (reset, case_id, tenant_id))


def set_language(conn, tenant_id: int, case_id, language: str) -> None:
    lock_case(conn, tenant_id, case_id)
    conn.execute("UPDATE cases SET language = %s WHERE id = %s AND tenant_id = %s", (language, case_id, tenant_id))


def case_info(conn, tenant_id: int, case_id) -> dict:
    row = conn.execute("SELECT awb, brand, language, reason_code, state, opted_out FROM cases"
                       " WHERE id = %s AND tenant_id = %s", (case_id, tenant_id)).fetchone()
    if row is None:
        raise CaseNotFound(str(case_id))
    return row


def known_contact(conn, tenant_id: int, case_id) -> dict:
    """the personal details we already hold, for the pii guard in front of the model."""
    case_info(conn, tenant_id, case_id)          # a foreign case is not found, not "no contact"
    return conn.execute("SELECT name, phone, line1, city, pincode FROM case_contact WHERE case_id = %s AND tenant_id = %s",
                        (case_id, tenant_id)).fetchone() or {}


# ---- operator console reads ------------------------------------------------------------------

def list_cases(conn, tenant_id: int, state: str | None = None, awb: str | None = None,
               needs_review: bool = False, limit: int = 50, offset: int = 0) -> list[dict]:
    limit = max(1, min(limit, 200))
    return conn.execute(
        """SELECT c.id, c.awb, c.state, c.reason_code, c.payment_mode, c.brand, c.language, c.opted_out,
                  c.attempt_no, c.updated_at,
                  (SELECT i.status FROM intents i WHERE i.case_id = c.id AND i.tenant_id = c.tenant_id
                     ORDER BY i.created_at DESC LIMIT 1) AS last_intent_status
           FROM cases c
           WHERE c.tenant_id = %(t)s
             AND (%(state)s::text IS NULL OR c.state = %(state)s)
             AND (%(awb)s::text IS NULL OR c.awb ILIKE %(awb)s || '%%')
             AND (NOT %(review)s OR c.state = 'escalated' OR EXISTS (
                    SELECT 1 FROM intents i WHERE i.case_id = c.id AND i.tenant_id = c.tenant_id AND i.status = 'needs_review'))
           ORDER BY c.updated_at DESC LIMIT %(limit)s OFFSET %(offset)s""",
        {"t": tenant_id, "state": state, "awb": awb, "review": needs_review, "limit": limit, "offset": offset}).fetchall()


def case_intents(conn, tenant_id: int, case_id) -> list[dict]:
    case_info(conn, tenant_id, case_id)
    return conn.execute(
        "SELECT id, kind, status, attempts, confirmed_via, review_reason, created_at, closed_at FROM intents"
        " WHERE case_id = %s AND tenant_id = %s ORDER BY created_at", (case_id, tenant_id)).fetchall()


def state_counts(conn, tenant_id: int) -> dict:
    rows = conn.execute("SELECT state, count(*) AS n FROM cases WHERE tenant_id = %s GROUP BY state", (tenant_id,)).fetchall()
    return {r["state"]: r["n"] for r in rows}
