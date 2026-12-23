"""deterministic policy. the llm says what the customer seems to want; this decides what happens.

given an interpretation, the case as we know it, and the raw customer text, `decide` returns one
Decision: an action, the next state, which fixed reply to send (a key, never free text), and a trace
of every check that ran. the trace is what an operator reads when asked "why did it do that?".

nothing here calls the tms. pincode serviceability is an input (`pincode_checks`) filled in by the
executor once the tms docs are known; until then the policy answers CHECK_PINCODE.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from . import dates
from .states import OUTBOUND_ALLOWED, TERMINAL, WRITE_IN_FLIGHT, State, apply_opt_out

Intent = Literal[
    "reschedule", "address_update", "prepaid", "refuse_rto", "opt_out", "abusive", "off_topic",
    "discount_request", "confirm_yes", "confirm_no", "already_received", "unsupported_request",
    "unclear",
]
CHANGE_INTENTS = frozenset({"reschedule", "address_update", "prepaid", "refuse_rto"})
LOW_CONFIDENCE = 0.6
MAX_CLARIFICATIONS = 2
MAX_PINCODE_REJECTIONS = 2


class Interpretation(BaseModel):
    """what the model is allowed to tell us. no dates, no tms fields, no free-text replies."""
    intent: Intent
    language: Literal["en", "hi", "hinglish", "ta", "other"] = "other"
    confidence: float = Field(ge=0, le=1)
    # already sliced out of the original message by our code (pii.Masked.original_slice)
    address_line1: str | None = None
    landmark: str | None = None


class Action(str, Enum):
    SUPPRESS = "suppress"                  # opted out or finished: send nothing
    OPT_OUT = "opt_out"
    CLOSE_POLITELY = "close_politely"
    REDIRECT = "redirect"
    NO_PROMISE = "no_promise"
    ASK = "ask"                            # ask for a missing or unclear detail
    PROPOSE = "propose"                    # restate an action and wait for yes
    CHECK_PINCODE = "check_pincode"        # executor must ask the tms, then call decide again
    CREATE_INTENT = "create_intent"        # customer confirmed: persist the write intent
    ESCALATE = "escalate"
    SEND_REMINDER = "send_reminder"
    NONE = "none"


@dataclass(frozen=True)
class Proposal:
    kind: Literal["reschedule", "address_update", "prepaid", "rto"]
    data: tuple[tuple[str, str], ...] = ()  # hashable and ordered; use dict(proposal.data)


@dataclass(frozen=True)
class CaseSnapshot:
    state: State
    reason_code: str
    payment_mode: str
    attempt_no: int
    opted_out: bool = False
    clarify_count: int = 0
    pincode_rejections: int = 0
    proposal: Proposal | None = None
    reminder_count: int = 0
    last_outbound_at: datetime | None = None
    # pincode -> serviceable, filled by the executor from the tms pincode lookup
    pincode_checks: dict[str, bool] = field(default_factory=dict)
    allowed_actions: frozenset[str] = frozenset({"reattempt", "address_update", "prepaid", "rto"})
    # both come from app.config. None means "not configured", which blocks the action, it never
    # means "no limit".
    max_attempts: int | None = None
    same_day_slots: frozenset[str] | None = None
    open_intent_status: str | None = None  # pending | sent | unknown | None


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class Decision:
    action: Action
    to_state: State | None
    reply_key: str | None
    rule: str
    trace: tuple[Check, ...]
    reply_params: tuple[tuple[str, str], ...] = ()
    proposal: Proposal | None = None
    supersedes_open_intent: bool = False


# ---- deterministic opt-out, runs before the model --------------------------------------------

_STOP_ONLY = re.compile(r"^\W*(stop|unsubscribe|opt[\s\-]?out|stop all|रुको|stop karo)\W*$", re.I)
_STOP_WORD = re.compile(r"(?<![\w])(stop|band|बंद|मत)(?![\w])", re.I)
_MESSAGING = re.compile(
    r"(messag|msg|sms|text|bhejna|bhejo|भेज|contact|call|whatsapp|notif|செய்தி|அனுப்ப)", re.I
)


# "my phone was off, send it tomorrow" is a delivery request, not a stop: take the phone-is-off phrases out
# before looking for a stop word. a real "stop messaging me" still matches.
_PHONE_OFF = re.compile(r"(phone|mobile|फ़ोन|फोन|मोबाइल|போன்)\s*(switched\s*off|band|बंद|off)", re.I)


def is_opt_out(text: str) -> bool:
    if _STOP_ONLY.match(text):
        return True
    t = _PHONE_OFF.sub(" ", text)
    if re.search(r"(?<!\w)(stop|நிறுத்து|रुको)(?!\w)", t, re.I) and len(t.split()) <= 3:
        return True                              # "please stop", "நிறுத்து stop"
    return bool(_STOP_WORD.search(t) and _MESSAGING.search(t))


_PIN_NEAR = re.compile(r"(?<!\d)\d{5,7}(?!\d)")
_PIN_AFTER_KEYWORD = re.compile(r"(?:pin\s*code|pincode|pin|पिन\s*कोड|पिनकोड|பின்கோடு)\D{0,6}(\d{4,8})(?!\d)", re.I)


def pincode_candidates(text: str) -> list[str]:
    """pincode-like numbers in the order the customer wrote them; the last one wins when they
    correct themselves. 5 and 7 digit numbers are kept on purpose so we can reject them with a
    reason instead of ignoring them. a bare 4 digit number (a house number) is not a pincode claim
    unless the customer put the word pincode in front of it."""
    runs = _PIN_NEAR.findall(text)
    return runs or _PIN_AFTER_KEYWORD.findall(text)


def valid_pincode_format(p: str) -> bool:
    return len(p) == 6 and p.isdigit() and p[0] != "0"


# ---- the decision ----------------------------------------------------------------------------

def decide(interp: Interpretation | None, text: str, case: CaseSnapshot, today: date) -> Decision:
    trace: list[Check] = []

    def done(action, to_state, reply_key, rule, **kw) -> Decision:
        return Decision(action, to_state, reply_key, rule, tuple(trace), **kw)

    def note(name: str, passed: bool, detail: str = "") -> bool:
        trace.append(Check(name, passed, detail))
        return passed

    # 1. consent and finished cases come before everything, including the model's opinion
    if not note("not_opted_out", not case.opted_out):
        return done(Action.SUPPRESS, None, None, "R1_opted_out_blocks_outbound")
    if not note("case_open", case.state not in TERMINAL, case.state.value):
        return done(Action.SUPPRESS, None, None, "R2_terminal_state")

    # 2. stop never waits for the model. consent is a flag; the state only moves when it safely can.
    wants_out = is_opt_out(text) or (interp is not None and interp.intent == "opt_out")
    note("no_opt_out_request", not wants_out)
    if wants_out:
        new_state, _ = apply_opt_out(case.state)
        return done(Action.OPT_OUT, new_state if new_state is not case.state else None,
                    "opt_out_ack", "R3_opt_out")

    # a human owns an escalated case; the agent stays silent but the message is still logged
    if case.state is State.ESCALATED:
        note("agent_owns_case", False, "escalated")
        return done(Action.SUPPRESS, None, None, "R3b_human_owns_case")

    # 3. no usable interpretation: ask again, then hand to a person
    if interp is None or interp.intent == "unclear" or interp.confidence < LOW_CONFIDENCE:
        conf = "none" if interp is None else f"{interp.confidence:.2f}"
        note("confident_enough", False, conf)
        if case.clarify_count + 1 >= MAX_CLARIFICATIONS:
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R4_unclear_twice")
        return done(Action.ASK, None, "clarify_generic", "R4_unclear_ask")
    note("confident_enough", True, f"{interp.confidence:.2f}")

    intent = interp.intent

    # a tms write may already be with the courier. only an intent that has not been sent yet can
    # be replaced; anything else waits until the write is verified.
    if case.state in WRITE_IN_FLIGHT:
        changeable = (
            case.state is State.WRITE_PENDING
            and case.open_intent_status == "pending"
            and intent in CHANGE_INTENTS
        )
        note("open_intent_changeable", changeable, f"{case.state.value}/{case.open_intent_status}")
        if changeable:
            d = _propose(interp, text, case, today, trace)
            if d.action is Action.PROPOSE:
                return Decision(d.action, State.CONFIRMING, d.reply_key, d.rule, d.trace,
                                d.reply_params, d.proposal, True)
            return Decision(Action.ASK, None, d.reply_key, d.rule, d.trace)
        return done(Action.ASK, None, "write_in_progress", "R4b_write_in_flight")

    if intent == "abusive":
        return done(Action.CLOSE_POLITELY, State.CLOSED, "close_abuse_offer_ops", "R5_abuse_close")
    if intent == "off_topic":
        return done(Action.REDIRECT, None, "redirect_to_delivery", "R6_off_topic")
    if intent == "discount_request":
        # never agree, never negotiate; restate what we can actually do
        return done(Action.NO_PROMISE, None, "no_discounts_offer_options", "R7_no_promise")
    if intent in ("already_received", "unsupported_request"):
        return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", f"R8_{intent}")

    # 4. answering a restated action
    if case.state is State.CONFIRMING and case.proposal is not None:
        return _on_confirmation(interp, text, case, today, trace)

    return _propose(interp, text, case, today, trace)


def _on_confirmation(interp, text, case, today, trace) -> Decision:
    def done(action, to_state, reply_key, rule, **kw):
        return Decision(action, to_state, reply_key, rule, tuple(trace), **kw)

    p = case.proposal
    if interp.intent == "confirm_no":
        trace.append(Check("customer_declined_proposal", True))
        return done(Action.ASK, State.COLLECTING, "ask_what_to_change", "R9_declined")
    if interp.intent == "confirm_yes":
        if p.kind == "reschedule":
            d = dict(p.data)
            still_valid = _date_ok(date.fromisoformat(d["date"]), today)
            trace.append(Check("proposal_still_in_window", still_valid, d["date"]))
            if not still_valid:
                return done(Action.ASK, State.COLLECTING, "ask_date_again", "R9_proposal_expired")
        trace.append(Check("customer_confirmed", True, p.kind))
        return done(Action.CREATE_INTENT, State.WRITE_PENDING, "write_started", "R9_confirmed", proposal=p)
    # anything else while confirming is a change of mind: treat it as a fresh request and
    # supersede whatever open intent exists
    d = _propose(interp, text, case, today, trace)
    return Decision(d.action, d.to_state, d.reply_key, d.rule, d.trace, d.reply_params, d.proposal, True)


def _date_ok(d: date, today: date) -> bool:
    return today <= d <= today + timedelta(days=dates.WINDOW_DAYS) and d.weekday() != 6


def _propose(interp: Interpretation, text: str, case: CaseSnapshot, today: date, trace: list[Check]) -> Decision:
    def done(action, to_state, reply_key, rule, **kw):
        return Decision(action, to_state, reply_key, rule, tuple(trace), **kw)

    def note(name, passed, detail=""):
        trace.append(Check(name, passed, detail))
        return passed

    intent = interp.intent

    if intent == "reschedule":
        if not note("reattempt_allowed", "reattempt" in case.allowed_actions):
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R10_action_not_allowed")
        if not note("max_attempts_configured", case.max_attempts is not None):
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R10_config_max_attempts")
        if not note("attempts_remaining", case.attempt_no < case.max_attempts, f"{case.attempt_no}/{case.max_attempts}"):
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R10_no_attempts_left")
        req = dates.resolve_request(text, today)
        note("date_resolved", req.date.status == "resolved", f"{req.date.status}:{req.date.reason}")
        note("slot_resolved", req.slot.status == "resolved", f"{req.slot.status}:{req.slot.reason}")
        if req.date.reason == "sunday":
            return done(Action.ASK, State.COLLECTING, "ask_date_no_sundays", "R10_sunday")
        if req.date.reason == "out_of_window":
            return done(Action.ASK, State.COLLECTING, "ask_date_within_window", "R10_out_of_window")
        if req.date.status == "needs_clarification":
            return done(Action.ASK, State.COLLECTING, "ask_date_again", f"R10_date_{req.date.reason}")
        if req.slot.status == "rejected":
            return done(Action.ASK, State.COLLECTING, "ask_slot_offered_only", "R10_slot_not_offered")
        if req.slot.status == "needs_clarification":
            return done(Action.ASK, State.COLLECTING, "ask_slot", "R10_slot_ambiguous")
        if req.complete and req.date.day == today:
            if not note("same_day_configured", case.same_day_slots is not None):
                return done(Action.ASK, State.COLLECTING, "ask_date_not_today", "R10_config_same_day")
            if not note("same_day_slot_allowed", req.slot.slot in case.same_day_slots, str(req.slot.slot)):
                return done(Action.ASK, State.COLLECTING, "ask_date_not_today", "R10_same_day_slot_not_allowed")
        if not req.complete:
            key = "ask_slot" if req.date.status == "resolved" else "ask_date_and_slot"
            return done(Action.ASK, State.COLLECTING, key, "R10_incomplete")
        prop = Proposal("reschedule", (("date", req.date.day.isoformat()), ("slot", req.slot.slot)))
        return done(Action.PROPOSE, State.CONFIRMING, "confirm_reschedule", "R10_propose_reschedule",
                    reply_params=prop.data, proposal=prop)

    if intent == "address_update":
        if not note("address_update_allowed", "address_update" in case.allowed_actions):
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R11_action_not_allowed")
        cands = pincode_candidates(text)
        missing = []
        if not interp.address_line1:
            missing.append("line1")
        if not interp.landmark:
            missing.append("landmark")
        pin = cands[-1] if cands else None  # the latest number wins: "41102 ... sorry 411021"
        if pin is None:
            missing.append("pincode")
        note("address_fields_present", not missing, ",".join(missing))
        if pin is not None:
            ok_format = note("pincode_format", valid_pincode_format(pin), f"{len(pin)} digits")
            if not ok_format:
                n = case.pincode_rejections + 1
                if n >= MAX_PINCODE_REJECTIONS + 1:
                    return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R11_pincode_rejected_repeatedly")
                return done(Action.ASK, State.COLLECTING, "ask_pincode_again", "R11_bad_pincode_format")
            served = case.pincode_checks.get(pin)
            if served is None and not missing:
                note("pincode_serviceable", False, "not checked yet")
                return done(Action.CHECK_PINCODE, None, None, "R11_need_pincode_check",
                            reply_params=(("pincode", pin),))
            if served is False:
                n = case.pincode_rejections + 1
                note("pincode_serviceable", False, "tms rejected")
                if n >= MAX_PINCODE_REJECTIONS + 1:
                    return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R11_pincode_rejected_repeatedly")
                return done(Action.ASK, State.COLLECTING, "ask_pincode_again", "R11_unserviceable_pincode")
        if missing:
            return done(Action.ASK, State.COLLECTING, "ask_address_" + "_".join(missing), "R11_missing_fields")
        prop = Proposal("address_update", (("line1", interp.address_line1), ("landmark", interp.landmark), ("pincode", pin)))
        return done(Action.PROPOSE, State.CONFIRMING, "confirm_address", "R11_propose_address", proposal=prop)

    if intent == "prepaid":
        ok = note("prepaid_allowed", "prepaid" in case.allowed_actions and case.payment_mode == "COD",
                  case.payment_mode)
        if not ok:
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R12_prepaid_not_allowed")
        return done(Action.PROPOSE, State.CONFIRMING, "confirm_prepaid", "R12_propose_prepaid",
                    proposal=Proposal("prepaid"))

    if intent == "refuse_rto":
        # "if they insist we mark rto, don't fight". no persuasion, no incentive. one explicit yes.
        if not note("rto_allowed", "rto" in case.allowed_actions):
            return done(Action.ESCALATE, State.ESCALATED, "escalate_handover", "R13_action_not_allowed")
        return done(Action.PROPOSE, State.CONFIRMING, "confirm_rto", "R13_propose_rto",
                    proposal=Proposal("rto"))

    # confirm_yes / confirm_no with nothing to confirm
    note("something_to_confirm", False, intent)
    return done(Action.ASK, None, "clarify_generic", "R14_nothing_to_confirm")


# ---- time-driven follow-up (no reply) --------------------------------------------------------

def next_followup(case: CaseSnapshot, now: datetime, reminder_after: timedelta | None,
                  escalate_after: timedelta | None) -> Decision:
    """called by a worker for cases with no reply. eligibility is re-checked here, immediately
    before sending, so a customer who said stop a second ago is never reminded."""
    trace: list[Check] = []

    def done(action, to_state, key, rule):
        return Decision(action, to_state, key, rule, tuple(trace))

    if case.opted_out:
        trace.append(Check("not_opted_out", False))
        return done(Action.SUPPRESS, None, None, "F1_opted_out")
    if case.state not in OUTBOUND_ALLOWED or case.last_outbound_at is None:
        trace.append(Check("state_allows_followup", False, case.state.value))
        return done(Action.NONE, None, None, "F2_not_waiting")
    waited = now - case.last_outbound_at
    # an unset wait means no timed follow-up of that kind: silence is the safe way to be wrong
    if case.state is State.CONTACTED and case.reminder_count == 0 and reminder_after is not None:
        due = waited >= reminder_after
        trace.append(Check("reminder_due", due, str(waited)))
        if due:
            return done(Action.SEND_REMINDER, State.REMINDED, "reminder", "F3_one_reminder")
    if case.state is State.REMINDED and escalate_after is not None:
        due = waited >= escalate_after
        trace.append(Check("escalation_due", due, str(waited)))
        if due:
            return done(Action.ESCALATE, State.ESCALATED, "escalate_no_reply", "F4_no_reply_to_ops")
    return done(Action.NONE, None, None, "F5_not_due")
