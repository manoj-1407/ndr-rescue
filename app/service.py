"""the conversation: start one for an awb, handle one customer message. the evaluator routes, the
console and the tests all call this, and customers only ever see what `outbound.release` returns.

shape of one message (transactions are short, nothing slow runs under a lock):
  1  lock case, store the inbound text, stop? -> outbound.stop and release. commit.
  2  interpret and check pincodes with the tms (no lock, no transaction).
  3  lock case, fresh snapshot, policy.decide, apply the decision, queue the reply. commit.
  4  customer said yes -> the intent exists now; run the executor inline, then queue the outcome reply.
  5  release. the commit of the turn is the moment the customer can see the text.
the executor is the same code the worker runs. if inline work can't finish (tms slow) the job is
already enqueued, the customer gets an honest 'confirming' message and the worker carries on.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable

from . import brands, config, dates, eventlog, outbound, policy, repo, replies
from .crypto import Keyring, Secret, lookup_hash
from .executor import Executor
from .interpret import Interpreter, carry_address, detect_language
from .llm_input import CaseContext
from .pii import KnownPII, PIILeak
from .policy import Action, CaseSnapshot
from .states import State
from .tms_port import TmsPort, TmsUnavailable
from .worker import Retryable

log = logging.getLogger("ndr.service")
MAX_PIN_LOOKUPS = 3


class AwbNotFound(Exception):
    pass


class TmsDown(Exception):
    pass


@dataclass
class Deps:
    keyring: Keyring
    lookup_key: bytes
    port_for: Callable[[int], TmsPort]
    interpreter: Interpreter
    executor: Executor
    settings: config.Settings
    connect: Callable[[], object]          # returns a new connection (autocommit off)
    today: Callable[[], date] = dates.today_ist


class Service:
    def __init__(self, deps: Deps):
        self.d = deps

    # ---- start ---------------------------------------------------------------------------
    def start(self, awb: str, tms_key: Secret) -> tuple[str, list[str]]:
        d = self.d
        with d.connect() as conn:
            tenant = repo.ensure_tenant(conn, lookup_hash(tms_key, d.lookup_key))
            repo.store_credential(conn, tenant, tms_key, d.keyring)
            conn.commit()
            try:
                ndr = d.port_for(tenant).get_ndr_case(awb)
            except TmsUnavailable as e:
                raise TmsDown() from e
            if ndr is None:
                raise AwbNotFound(awb)
            contact = {"name": ndr.customer_name, "phone": ndr.phone, "line1": ndr.line1,
                       "city": ndr.city, "pincode": ndr.pincode}
            case_id = repo.create_case(conn, tenant, ndr.awb, ndr.reason_code, ndr.payment_mode, ndr.attempt_no,
                                       contact=contact, brand=ndr.brand, language=ndr.preferred_language)
            conv = repo.open_conversation(conn, tenant, case_id, "eval")
            info = repo.case_info(conn, tenant, case_id)
            if not repo.operator_messages(conn, tenant, conv):
                lang = replies.pick_language(info["language"])
                text = replies.render("first_contact", lang, case={"brand": info["brand"], "reason_code": info["reason_code"]})
                if info["state"] == State.DETECTED.value:
                    repo.transition(conn, tenant, case_id, State.CONTACTED, "system", "first_contact")
                self._say(conn, tenant, case_id, conv, "first_contact", text, lang)
            self.schedule_followup(conn, tenant, case_id, d.settings.reminder_after)
            out = outbound.release(conn, tenant, conv)
            conn.commit()
            return str(conv), [m["text"] for m in out]

    def schedule_followup(self, conn, tenant, case_id, wait) -> None:
        """one follow-up check per wait period. an unset wait (config class C) schedules nothing:
        silence is the safe way to be wrong. the handler re-checks everything when it runs."""
        if wait is None:
            return
        from . import jobs
        n = conn.execute("SELECT reminder_count AS n FROM cases WHERE id = %s AND tenant_id = %s", (case_id, tenant)).fetchone()["n"]
        jobs.enqueue(conn, tenant, "followup", {}, case_id=case_id, dedupe_key=f"followup:{case_id}:{n}",
                     max_attempts=3, available_at=datetime.now(timezone.utc) + wait)

    # ---- one customer message ------------------------------------------------------------------
    def message(self, conversation_id, text: str) -> list[str]:
        d = self.d
        with d.connect() as conn:
            tenant, case_id = repo.resolve_conversation(conn, conversation_id)
            case = repo.lock_case(conn, tenant, case_id)
            was_opted_out = case["opted_out"]
            inbound = repo.add_message(conn, tenant, conversation_id, "inbound", text, language=detect_language(text))
            if policy.is_opt_out(text) and not was_opted_out:
                lang = self._language(conn, tenant, case_id, case["language"], None, text) \
                    if detect_language(text) == "en" else detect_language(text)
                outbound.stop(conn, tenant, case_id, ack_text=replies.render("opt_out_ack", lang), ack_language=lang)
                shown = outbound.release(conn, tenant, conversation_id)
                conn.commit()
                self._sync_tms_opt_out(tenant, case["awb"])
                return [m["text"] for m in shown]
            conn.commit()
            if was_opted_out:
                shown = outbound.release(conn, tenant, conversation_id)
                conn.commit()
                self._sync_tms_opt_out(tenant, case["awb"])
                return [m["text"] for m in shown]

            interp = self._interpret(conn, tenant, case_id, conversation_id, text)
            snap = self._with_pincodes(conn, tenant, case_id, interp, text)
            conn.commit()
            return self._decide_and_reply(conn, tenant, case_id, conversation_id, interp, text, snap, inbound["id"])

    # ---- pieces ------------------------------------------------------------------------------
    def _context(self, conn, tenant, case_id) -> CaseContext:
        info = repo.case_info(conn, tenant, case_id)
        c = repo.known_contact(conn, tenant, case_id)
        known = KnownPII(name=c.get("name"), phone=c.get("phone"), line1=c.get("line1"),
                         city=c.get("city"), pincode=c.get("pincode")) if c else KnownPII()
        att = conn.execute("SELECT attempt_no FROM cases WHERE id = %s AND tenant_id = %s", (case_id, tenant)).fetchone()
        return CaseContext(info["reason_code"], info["brand"] or "Dellivery", att["attempt_no"], info["language"], known)

    def _history(self, conn, tenant, conv_id, limit: int = 6) -> list[tuple[str, str]]:
        rows = repo.operator_messages(conn, tenant, conv_id)
        return [("customer" if r["direction"] == "inbound" else "agent", r["text"])
                for r in rows[-limit - 1:-1] if r["text"]]

    def _interpret(self, conn, tenant, case_id, conv_id, text):
        ctx = self._context(conn, tenant, case_id)
        hist = self._history(conn, tenant, conv_id)
        try:
            interp = self.d.interpreter.interpret(ctx, hist, text)
            if interp is not None:
                interp = carry_address([t for who, t in hist if who == "customer"], interp)
            return interp
        except PIILeak:
            log.error("interpretation blocked by the pii guard case=%s", case_id)     # ids only
            return None
        except Exception:  # noqa: BLE001 - a broken model must not break the conversation
            log.exception("interpreter failed case=%s", case_id)
            return None

    def _snapshot(self, conn, tenant, case_id, pincode_checks: dict[str, bool]) -> CaseSnapshot:
        s = repo.snapshot(conn, tenant, case_id)
        info = repo.case_info(conn, tenant, case_id)
        bc = brands.get_brand(conn, tenant, info.get("brand"))
        import dataclasses
        overrides = {"pincode_checks": pincode_checks, **self.d.settings.case_limits()}
        if bc is not None:
            overrides["allowed_actions"] = bc.allowed_actions
        return dataclasses.replace(s, **overrides)

    def _with_pincodes(self, conn, tenant, case_id, interp, text) -> dict[str, bool]:
        """ask the tms about the pincode the policy wants checked, until it stops asking. the tms is
        called with no transaction open. a lookup that could not answer leaves the pincode unchecked,
        which the policy treats as not serviceable: safer than promising a delivery we cannot make."""
        checks: dict[str, bool] = {}
        for _ in range(MAX_PIN_LOOKUPS):
            snap = self._snapshot(conn, tenant, case_id, checks)
            conn.commit()
            dec = policy.decide(interp, text, snap, self.d.today())
            if dec.action is not Action.CHECK_PINCODE:
                break
            pin = dict(dec.reply_params)["pincode"]
            try:
                ok = self.d.port_for(tenant).check_pincode(pin)
            except TmsUnavailable:
                ok = None
            checks[pin] = bool(ok)
        return checks

    def _decide_and_reply(self, conn, tenant, case_id, conv, interp, text, checks, message_id) -> list[str]:
        d = self.d
        case = repo.lock_case(conn, tenant, case_id)
        snap = self._snapshot(conn, tenant, case_id, checks)
        dec = policy.decide(interp, text, snap, d.today())
        eventlog.append_event(conn, tenant, case_id, "interpretation", "model" if interp else "system",
                              {"message_id": message_id, "intent": interp.intent if interp else "none",
                               "confidence": round(interp.confidence, 2) if interp else 0.0,
                               "language": interp.language if interp else "other",
                               "fields_present": [n for n, v in (("address_line1", interp.address_line1),
                                                                 ("landmark", interp.landmark)) if v] if interp else []})
        eventlog.append_event(conn, tenant, case_id, "decision", "policy",
                              {"message_id": message_id, "rule": dec.rule, "action": dec.action.value,
                               "to_state": dec.to_state.value if dec.to_state else None})
        lang = self._language(conn, tenant, case_id, case["language"], interp, text)
        params = dict(dec.reply_params)
        if dec.proposal is not None:
            params.update(dict(dec.proposal.data))

        clarifying = dec.rule == "R4_unclear_ask"
        pin_bad = dec.rule in ("R11_bad_pincode_format", "R11_unserviceable_pincode")
        if clarifying:
            repo.bump_counter(conn, tenant, case_id, "clarify_count")
        elif dec.action is not Action.NONE and not pin_bad:
            repo.bump_counter(conn, tenant, case_id, "clarify_count", reset=True)
        if pin_bad:
            repo.bump_counter(conn, tenant, case_id, "pincode_rejections")

        if dec.action is Action.SUPPRESS:
            conn.commit()
            return [m["text"] for m in outbound.release(conn, tenant, conv)]
        if dec.supersedes_open_intent:
            repo.supersede_pending_intent(conn, tenant, case_id)
        if dec.action is Action.OPT_OUT:                      # model-detected stop the rules missed
            outbound.stop(conn, tenant, case_id, ack_text=replies.render("opt_out_ack", lang), ack_language=lang)
            shown = outbound.release(conn, tenant, conv)
            conn.commit()
            self._sync_tms_opt_out(tenant, case["awb"])
            return [m["text"] for m in shown]

        if dec.action is Action.PROPOSE or dec.proposal is not None and dec.action is not Action.CREATE_INTENT:
            repo.set_proposal(conn, tenant, case_id, dec.proposal)
        if dec.action is not Action.CREATE_INTENT:      # the intent's own transaction moves the state
            self._move(conn, tenant, case_id, dec.to_state)

        if dec.action is Action.CREATE_INTENT:
            p = dec.proposal
            payload = _payload(p)
            intent_id = repo.confirm_and_create_intent(conn, tenant, case_id, p.kind, payload)
            conn.commit()
            return self._execute_and_reply(conn, tenant, case_id, conv, intent_id, p.kind, payload, lang)

        if dec.reply_key:
            self._say(conn, tenant, case_id, conv, dec.reply_key, replies.render(dec.reply_key, lang, params), lang)
        out = outbound.release(conn, tenant, conv)
        conn.commit()
        return [m["text"] for m in out]

    def _language(self, conn, tenant, case_id, stored, interp, text) -> str:
        """reply in the language the customer is using. a one or two word reply ('yes', 'ok') says
        nothing about language, so it keeps the one already in use."""
        seen = interp.language if interp and interp.language in replies.LANGS else None
        if seen == "en" and len(text.split()) <= 2 and stored in replies.LANGS:
            seen = None
        lang = replies.pick_language(seen, stored)
        info = repo.case_info(conn, tenant, case_id)
        bc = brands.get_brand(conn, tenant, info.get("brand"))
        if bc is not None and lang not in bc.languages:
            lang = bc.languages[0]
        if seen and seen != stored:
            repo.set_language(conn, tenant, case_id, seen)
        return lang

    def _move(self, conn, tenant, case_id, to_state: State | None) -> None:
        if to_state is None:
            return
        cur = State(repo.case_info(conn, tenant, case_id)["state"])
        if cur is to_state:
            return
        if to_state is State.CONFIRMING and cur in (State.CONTACTED, State.REMINDED):
            repo.transition(conn, tenant, case_id, State.COLLECTING, "policy", "customer_replied")
        repo.transition(conn, tenant, case_id, to_state, "policy", "decision")

    def _execute_and_reply(self, conn, tenant, case_id, conv, intent_id, kind, payload, lang) -> list[str]:
        try:
            status = self.d.executor.run(conn, tenant, intent_id)
        except Retryable:
            conn.rollback()
            status = "waiting"
        key, params = {
            "confirmed": (f"done_{'rto' if kind == 'rto' else kind}", payload),
            "failed": ("write_rejected", {}),
            "needs_review": ("needs_team", {}),
            "waiting": ("write_confirming", {}),
        }.get(status, ("write_confirming", {}))
        text = replies.render(key, lang, params)
        try:
            self._say(conn, tenant, case_id, conv, key, text, lang)
        except repo.OptedOut:                                  # stop arrived while the write ran
            conn.rollback()
        out = outbound.release(conn, tenant, conv)
        conn.commit()
        return [m["text"] for m in out]

    def _sync_tms_opt_out(self, tenant: int, awb: str) -> None:
        try:
            port = self.d.port_for(tenant)
            fn = getattr(port, "notify_opt_out", None)
            if callable(fn):
                fn(awb)
        except Exception:  # noqa: BLE001 - best-effort sync; local STOP already committed
            log.warning("tms opt-out sync failed awb=%s", awb)

    def _say(self, conn, tenant, case_id, conv, key: str, text: str, lang: str, reminder: bool = False) -> None:
        repo.record_outbound(conn, tenant, case_id, key, reminder=reminder)
        repo.add_message(conn, tenant, conv, "outbound", text, language=lang, reply_key=key)


def _payload(p: policy.Proposal) -> dict:
    data = dict(p.data)
    if p.kind == "reschedule":
        return {"date": data["date"], "slot": data["slot"]}
    if p.kind == "address_update":
        return {k: data[k] for k in ("line1", "landmark", "pincode")}
    return {}
