"""the one lifecycle every external write goes through: pending -> sent -> (read-back) -> confirmed,
with unknown, retry and needs_review on the way. a state machine driven by the intent's row, so a
re-run after a crash, a lease expiry or a duplicate job picks up where the row says things are and
never starts over.

rules, in the order they matter:
  1. the intent is marked `sent` and committed before the tms is called. a row that says `sent` may
     already have reached the tms, so it is never written again without a read-back.
  2. a timeout, a 5xx or a 429 is not a failed write. only a definitive refusal fails the intent.
  3. confirmation comes from a read-back that found the change, never from a 2xx.
  4. read-back `absent` allows a retry with the same idempotency key only if the idempotency window
     is configured and still open, and only if the tms never acknowledged the write. otherwise a
     person decides (needs_review). `inconclusive` is retried with backoff, then a person decides.
  5. the number of read-backs is bounded; nothing waits forever and nothing is retried blindly.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from . import jobs, repo
from .tms_port import IntentRequest, TmsPort, Verdict, WriteOutcome
from .worker import Retryable

log = logging.getLogger("ndr.executor")
CLOSED = frozenset(repo.INTENT_CLOSED)
MAX_STEPS = 8   # a single run does a handful of steps at most: send, read, retry, read, ...


class Executor:
    def __init__(self, port_for: Callable[[int], TmsPort], idempotency_window: timedelta | None,
                 max_reconcile_attempts: int,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        """no defaults for the numbers: they are decisions (window comes from the tms docs)."""
        if max_reconcile_attempts < 1:
            raise ValueError("max_reconcile_attempts must be at least 1")
        self.port_for, self.window, self.max_reconcile, self.now = port_for, idempotency_window, max_reconcile_attempts, now

    # job handler -----------------------------------------------------------------------------
    def handle(self, conn, job: jobs.Job) -> None:
        self.run(conn, job.tenant_id, uuid.UUID(job.payload["intent_id"]), last_attempt=job.attempts >= job.max_attempts)

    # the lifecycle ---------------------------------------------------------------------------
    def run(self, conn, tenant_id: int, intent_id, *, last_attempt: bool = False) -> str:
        """advance one intent as far as it can go right now. returns its status. raises Retryable when
        it must wait (the worker backs off and runs it again). on the last allowed job attempt it
        escalates to a person instead of raising, so an unknown outcome is never left to die in a queue."""
        for _ in range(MAX_STEPS):
            it = repo.get_intent(conn, tenant_id, intent_id)
            conn.commit()
            status = it["status"]
            if status in CLOSED or status == "needs_review":
                return status
            if status == "pending":
                if repo.begin_send(conn, tenant_id, intent_id):
                    conn.commit()                       # durable before the call
                    self._write(conn, tenant_id, it)
                else:
                    conn.commit()
                continue
            if status == "sent" and it["write_ack_at"] is None:
                # a previous run got as far as sending and not as far as recording the answer
                if not self._settle(conn, tenant_id, intent_id, "unknown", {"error_code": "response_lost"}):
                    continue
                continue
            verdict = self._read(conn, tenant_id, it)
            n = repo.record_readback(conn, tenant_id, intent_id, verdict.value)
            conn.commit()
            if verdict is Verdict.PRESENT:
                self._settle(conn, tenant_id, intent_id, "confirmed", {"readback": "present"})
                return repo.get_intent(conn, tenant_id, intent_id)["status"]
            if verdict is Verdict.INCONCLUSIVE:
                if n >= self.max_reconcile or last_attempt:
                    return self._escalate(conn, tenant_id, intent_id, "reconcile_exhausted")
                raise Retryable()
            # absent
            if it["write_ack_at"] is not None:          # accepted but not visible yet: wait, do not rewrite
                if n >= self.max_reconcile or last_attempt:
                    return self._escalate(conn, tenant_id, intent_id, "absent_after_ack")
                raise Retryable()
            if self.window is None:
                return self._escalate(conn, tenant_id, intent_id, "window_unknown")
            if self.now() - it["sent_at"] >= self.window:
                return self._escalate(conn, tenant_id, intent_id, "window_expired")
            if n >= self.max_reconcile or last_attempt:
                return self._escalate(conn, tenant_id, intent_id, "reconcile_exhausted")
            # safe to repeat: same key, inside the window. the move to `sent` has one winner.
            if not self._settle(conn, tenant_id, intent_id, "sent", {}):
                raise Retryable()
            conn.commit()
            self._write(conn, tenant_id, repo.get_intent(conn, tenant_id, intent_id))
        raise Retryable()

    # steps -------------------------------------------------------------------------------------
    def _request(self, tenant_id, it) -> IntentRequest:
        return IntentRequest(tenant_id, it["id"], it["kind"], it["awb"], it["payload"])

    def _write(self, conn, tenant_id: int, it) -> None:
        req = self._request(tenant_id, it)
        conn.commit()                                   # no transaction is open during the call
        try:
            res = self.port_for(tenant_id).write(req)
        except Exception as e:  # noqa: BLE001 - an adapter that raises has told us nothing about the write
            from .tms_port import WriteResult
            res = WriteResult(WriteOutcome.UNKNOWN, None, type(e).__name__)
        log.info("tms write intent=%s outcome=%s status=%s", req.intent_id, res.outcome.value, res.status_code)
        ev = {k: v for k, v in (("status_code", res.status_code), ("error_code", res.error_code)) if v is not None}
        if res.outcome is WriteOutcome.REJECTED:
            self._settle(conn, tenant_id, it["id"], "failed", ev)
        elif res.outcome is WriteOutcome.ACCEPTED:
            repo.note_write_ack(conn, tenant_id, it["id"], res.status_code)
            conn.commit()
        else:
            self._settle(conn, tenant_id, it["id"], "unknown", ev)

    def _read(self, conn, tenant_id: int, it) -> Verdict:
        req = self._request(tenant_id, it)
        conn.commit()
        try:
            res = self.port_for(tenant_id).read_back(req)
            verdict = res.verdict
        except Exception:  # noqa: BLE001 - a failed read says nothing about the write
            verdict = Verdict.INCONCLUSIVE
        log.info("tms read-back intent=%s verdict=%s", req.intent_id, verdict.value)
        return verdict

    def _settle(self, conn, tenant_id, intent_id, status, evidence) -> bool:
        """move the intent; False if someone else already moved it (a concurrent worker), which is
        not an error for a lifecycle that every worker drives from the row."""
        try:
            repo.settle_intent(conn, tenant_id, intent_id, status, evidence)
            conn.commit()
            return True
        except repo.IllegalIntentMove:
            conn.rollback()
            return False

    def _escalate(self, conn, tenant_id, intent_id, reason: str) -> str:
        it = repo.get_intent(conn, tenant_id, intent_id)
        conn.commit()
        if it["status"] == "sent":
            self._settle(conn, tenant_id, intent_id, "unknown", {"error_code": "unconfirmed"})
        try:
            repo.mark_needs_review(conn, tenant_id, intent_id, reason)
            conn.commit()
        except repo.IllegalIntentMove:
            conn.rollback()                              # another worker got there first
        log.warning("intent needs review intent=%s reason=%s", intent_id, reason)
        return repo.get_intent(conn, tenant_id, intent_id)["status"]


def escalate_orphans(conn) -> int:
    """an execute_intent job that died (crashed past its last attempt, or failed for good) must not
    leave its intent unresolved: send those to a person. a maintenance sweep across tenants; each
    escalation is tenant scoped."""
    rows = conn.execute(
        """SELECT i.id, i.tenant_id, i.status FROM intents i JOIN jobs j
             ON j.tenant_id = i.tenant_id AND j.dedupe_key = 'execute_intent:' || i.id::text
           WHERE j.status = 'dead' AND i.status IN ('sent','unknown')""").fetchall()
    for r in rows:
        if r["status"] == "sent":
            repo.settle_intent(conn, r["tenant_id"], r["id"], "unknown", {"error_code": "job_dead"})
        repo.mark_needs_review(conn, r["tenant_id"], r["id"], "job_dead")
    return len(rows)
