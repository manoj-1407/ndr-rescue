"""job handlers for the worker: execute_intent, followup, purge_pii.

nothing here writes to the customer directly. messages are added unreleased through the service and
only become visible via outbound.release(); the web chat channel the evaluator uses has no push, so a
message created here is shown on the customer's next turn.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from . import jobs, outbound, policy, repo, replies
from .policy import Action
from .service import Service, _payload  # noqa: F401
from .states import State
from .worker import purge_pii_handler

log = logging.getLogger("ndr.handlers")
CLOSED_OR_REVIEW = ("confirmed", "failed", "needs_review")


def execute_intent_handler(svc: Service):
    def handle(conn, job: jobs.Job) -> None:
        iid = job.payload["intent_id"]
        before = repo.get_intent(conn, job.tenant_id, iid)["status"]
        conn.commit()
        svc.d.executor.handle(conn, job)                # raises Retryable to be run again
        after = repo.get_intent(conn, job.tenant_id, iid)
        conn.commit()
        # tell the customer only if this run is what finished it. if the request path already told
        # them the outcome, `before` is already final and nothing more is said.
        if before not in CLOSED_OR_REVIEW and after["status"] in CLOSED_OR_REVIEW:
            _notify(svc, conn, job.tenant_id, after)
            conn.commit()
    return handle


def _notify(svc: Service, conn, tenant: int, intent: dict) -> None:
    case_id = intent["case_id"]
    info = repo.case_info(conn, tenant, case_id)
    conv = conn.execute("SELECT id FROM conversations WHERE case_id = %s AND tenant_id = %s", (case_id, tenant)).fetchone()
    if conv is None:
        return
    lang = replies.pick_language(info["language"])
    status = intent["status"]
    key = {"confirmed": f"done_{intent['kind']}", "failed": "write_rejected", "needs_review": "needs_team"}[status]
    params = intent["payload"] if status == "confirmed" else {}
    try:
        svc._say(conn, tenant, case_id, conv["id"], key, replies.render(key, lang, params), lang)
    except repo.OptedOut:
        conn.rollback()          # consent changed while the write ran: stay silent, the case still records the outcome


def followup_handler(svc: Service, now=lambda: datetime.now(timezone.utc)):
    def handle(conn, job: jobs.Job) -> None:
        t, case_id = job.tenant_id, job.case_id
        case = repo.lock_case(conn, t, case_id)        # same lock as stop: the check below is current
        snap = repo.snapshot(conn, t, case_id)
        s = svc.d.settings
        dec = policy.next_followup(snap, now(), s.reminder_after, s.escalate_after)
        if dec.action not in (Action.SEND_REMINDER, Action.ESCALATE):
            return
        conv = conn.execute("SELECT id FROM conversations WHERE case_id = %s AND tenant_id = %s", (case_id, t)).fetchone()
        if conv is None:
            return
        lang = replies.pick_language(case["language"])
        repo.transition(conn, t, case_id, dec.to_state, "policy", dec.rule)
        svc._say(conn, t, case_id, conv["id"], dec.reply_key, replies.render(dec.reply_key, lang), lang,
                 reminder=dec.action is Action.SEND_REMINDER)
        if dec.action is Action.SEND_REMINDER:
            svc.schedule_followup(conn, t, case_id, s.escalate_after)
    return handle


def all_handlers(svc: Service) -> dict:
    return {"execute_intent": execute_intent_handler(svc), "followup": followup_handler(svc),
            "purge_pii": purge_pii_handler}
