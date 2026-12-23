"""everything between "we decided to say something" and "the customer can see it".

one door. a message becomes visible to the customer only through `release`, which runs under the
case lock and looks at the consent flag in the same transaction. the web chat fetch, the evaluator
response, an operator message and any later push channel all call it; nothing else reads outbound
text on behalf of a customer (tests/test_release.py scans the source to keep it that way).

the guarantee, stated on release and not on insertion: after stop commits, no outbound message has
`released_at` later than `opted_out_at`, except the one acknowledgement. what it cannot cover:
  - messages released before stop committed. they stay visible as history and cannot be unsent.
  - a reply released just before the customer typed stop may reach their screen after they typed it.
  - on an external channel, a message already dispatching when stop committed may still be delivered
    by the provider. stop counts such messages in its event, it does not claim to recall them.
"""
from __future__ import annotations

from . import repo
from .repo import OPT_OUT_ACK
from .states import State

ACK_TEXT_KEY = OPT_OUT_ACK


class OutboundStateError(Exception):
    pass


class OutboundNotFound(Exception):
    pass


def _probe(point: str) -> None:
    """test seam: lets a test hold a transaction open between two steps to force an interleaving.
    does nothing in production."""


def _case_of_conversation(conn, tenant_id, conversation_id):
    return repo._conversation_case(conn, tenant_id, conversation_id)


def release(conn, tenant_id: int, conversation_id) -> list[dict]:
    """make this conversation's pending outbound messages visible, and return exactly those.
    opted out: everything unreleased is withheld except the single acknowledgement, which is the only
    thing returned. runs in the caller's transaction, so for the evaluator the commit of the turn is
    the release point."""
    case = repo.lock_case(conn, tenant_id, _case_of_conversation(conn, tenant_id, conversation_id))
    rows = conn.execute(
        """SELECT id, seq, text, reply_key, outbound_message_id FROM messages
           WHERE conversation_id = %s AND tenant_id = %s AND direction = 'outbound'
             AND released_at IS NULL AND withheld_at IS NULL AND text IS NOT NULL
           ORDER BY seq""",
        (conversation_id, tenant_id),
    ).fetchall()
    _probe("release:after_read")
    if case["opted_out"]:
        shown = [r for r in rows if r["reply_key"] == OPT_OUT_ACK][:1]
    else:
        shown = rows
    shown_ids = {r["id"] for r in shown}
    hidden = [r for r in rows if r["id"] not in shown_ids]
    released = []
    if shown:
        released = conn.execute(
            "UPDATE messages SET released_at = clock_timestamp() WHERE id = ANY(%s) AND tenant_id = %s"
            " RETURNING id, seq, text, reply_key, released_at", ([r["id"] for r in shown], tenant_id)).fetchall()
    if hidden:
        conn.execute("UPDATE messages SET withheld_at = clock_timestamp() WHERE id = ANY(%s) AND tenant_id = %s",
                     ([r["id"] for r in hidden], tenant_id))
    _sync_outbound_status(conn, tenant_id, [r["outbound_message_id"] for r in shown if r["outbound_message_id"]],
                          [r["outbound_message_id"] for r in hidden if r["outbound_message_id"]])
    if shown or hidden:
        repo.append_event(conn, tenant_id, case["id"], "release", "system",
                          {"released": sorted(r["id"] for r in shown), "withheld": sorted(r["id"] for r in hidden)})
    return sorted((dict(r) for r in released), key=lambda r: r["seq"])


def _sync_outbound_status(conn, tenant_id, released_ids, withheld_ids) -> None:
    if released_ids:
        conn.execute("UPDATE outbound_messages SET status = 'released', released_at = clock_timestamp()"
                     " WHERE id = ANY(%s) AND tenant_id = %s", (released_ids, tenant_id))
    if withheld_ids:
        conn.execute("UPDATE outbound_messages SET status = 'withheld' WHERE id = ANY(%s) AND tenant_id = %s",
                     (withheld_ids, tenant_id))


def stop(conn, tenant_id: int, case_id, source: str = "customer", ack_text: str | None = None,
         ack_language: str | None = None) -> State:
    """the customer said stop. one transaction under the case lock: set the flag, cancel sends that
    have not started, withhold messages that are accepted but not shown, count anything already
    dispatching, and write the single acknowledgement (unreleased: the caller's release shows it).
    saying stop again changes nothing and writes no second acknowledgement."""
    case = repo.lock_case(conn, tenant_id, case_id)
    conv = conn.execute("SELECT id FROM conversations WHERE case_id = %s AND tenant_id = %s",
                        (case_id, tenant_id)).fetchone()
    cancelled = conn.execute(
        "UPDATE outbound_messages SET status = 'cancelled', cancelled_at = clock_timestamp()"
        " WHERE case_id = %s AND tenant_id = %s AND status = 'queued'", (case_id, tenant_id)).rowcount
    dispatching = conn.execute(
        "SELECT count(*) AS n FROM outbound_messages WHERE case_id = %s AND tenant_id = %s AND status = 'dispatching'",
        (case_id, tenant_id)).fetchone()["n"]
    withheld = 0
    if conv is not None:
        hidden = conn.execute(
            """UPDATE messages SET withheld_at = clock_timestamp()
               WHERE conversation_id = %s AND tenant_id = %s AND direction = 'outbound'
                 AND released_at IS NULL AND withheld_at IS NULL AND reply_key IS DISTINCT FROM %s
               RETURNING outbound_message_id""", (conv["id"], tenant_id, OPT_OUT_ACK)).fetchall()
        withheld = len(hidden)
        _sync_outbound_status(conn, tenant_id, [], [h["outbound_message_id"] for h in hidden if h["outbound_message_id"]])
    new_state = repo.set_opted_out(conn, tenant_id, case_id, source,
                                   {"cancelled": cancelled, "withheld": withheld, "dispatching": dispatching})
    if conv is not None:
        has_ack = conn.execute("SELECT 1 FROM messages WHERE conversation_id = %s AND tenant_id = %s AND reply_key = %s",
                               (conv["id"], tenant_id, OPT_OUT_ACK)).fetchone()
        if not has_ack:
            repo.add_message(conn, tenant_id, conv["id"], "outbound", ack_text or "ok, we will not message you again.",
                             language=ack_language, reply_key=OPT_OUT_ACK, _is_ack=True)
    return new_state


# ---- initiated sends: first contact, reminder, operator message --------------------------------

def queue(conn, tenant_id: int, case_id, kind: str, reply_key: str):
    """ask for a send. refuses if the customer has opted out. under the case lock, like stop."""
    case = repo.lock_case(conn, tenant_id, case_id)
    if case["opted_out"]:
        raise repo.OptedOut(str(case_id))
    return conn.execute(
        "INSERT INTO outbound_messages (tenant_id, case_id, kind, reply_key) VALUES (%s,%s,%s,%s) RETURNING id",
        (tenant_id, case_id, kind, reply_key)).fetchone()["id"]


def _outbound(conn, tenant_id, outbound_id) -> dict:
    row = conn.execute("SELECT * FROM outbound_messages WHERE id = %s AND tenant_id = %s",
                       (outbound_id, tenant_id)).fetchone()
    if row is None:
        raise OutboundNotFound(str(outbound_id))
    return row


def begin_dispatch(conn, tenant_id: int, outbound_id) -> bool:
    """a dispatcher claims a queued send. re-checks consent under the lock, marks it dispatching and
    returns True; commit right after, no lock is held across a channel call. False means do not send:
    already handled, or the customer opted out first (then it is cancelled here)."""
    row = _outbound(conn, tenant_id, outbound_id)
    case = repo.lock_case(conn, tenant_id, row["case_id"])
    row = _outbound(conn, tenant_id, outbound_id)          # re-read under the lock
    if row["status"] != "queued":
        return False
    if case["opted_out"]:
        conn.execute("UPDATE outbound_messages SET status = 'cancelled', cancelled_at = clock_timestamp() WHERE id = %s",
                     (outbound_id,))
        return False
    _probe("dispatch:claimed")
    conn.execute("UPDATE outbound_messages SET status = 'dispatching', dispatch_started_at = clock_timestamp(),"
                 " attempts = attempts + 1 WHERE id = %s", (outbound_id,))
    return True


def mark_accepted(conn, tenant_id: int, outbound_id, text: str, language: str | None = None) -> dict:
    """the web chat channel took the send: store the rendered message, unreleased. a human or the
    agent writing here changes nothing about visibility, release() still decides."""
    row = _outbound(conn, tenant_id, outbound_id)
    repo.lock_case(conn, tenant_id, row["case_id"])
    row = _outbound(conn, tenant_id, outbound_id)
    if row["status"] != "dispatching":
        raise OutboundStateError(row["status"])
    conv = conn.execute("SELECT id FROM conversations WHERE case_id = %s AND tenant_id = %s",
                        (row["case_id"], tenant_id)).fetchone()
    if conv is None:
        raise OutboundStateError("no conversation")
    msg = repo.add_message(conn, tenant_id, conv["id"], "outbound", text, language=language, reply_key=row["reply_key"],
                           author="operator" if row["kind"] == "operator" else "agent", outbound_message_id=row["id"])
    status = "withheld" if msg["withheld_at"] is not None else "accepted"
    conn.execute("UPDATE outbound_messages SET status = %s, accepted_at = clock_timestamp() WHERE id = %s",
                 (status, outbound_id))
    return msg


def mark_failed(conn, tenant_id: int, outbound_id, error_code: str) -> None:
    row = _outbound(conn, tenant_id, outbound_id)
    repo.lock_case(conn, tenant_id, row["case_id"])
    if _outbound(conn, tenant_id, outbound_id)["status"] != "dispatching":
        raise OutboundStateError(row["status"])
    conn.execute("UPDATE outbound_messages SET status = 'failed', failed_at = clock_timestamp(), last_error_code = %s"
                 " WHERE id = %s", (error_code if error_code.isidentifier() else "send_error", outbound_id))
