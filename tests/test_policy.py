from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from app import policy as P
from app.policy import Action, CaseSnapshot, Interpretation, Proposal, decide, next_followup
from app.states import State

MON = date(2026, 12, 21)


def interp(intent, conf=0.9, **kw):
    return Interpretation(intent=intent, confidence=conf, language="en", **kw)


def case(state=State.CONTACTED, **kw):
    base = dict(state=state, reason_code="CUSTOMER_NOT_REACHABLE", payment_mode="COD", attempt_no=1,
                max_attempts=3, same_day_slots=frozenset({"evening"}))
    base.update(kw)
    return CaseSnapshot(**base)


def go(i, text, c=None, today=MON):
    d = decide(i, text, c or case(), today)
    assert d.trace, "every decision must carry a trace"
    return d


# ---- consent ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["STOP", "stop", "Stop.", "unsubscribe", "stop bhejna band karo", "please stop messaging me"])
def test_stop_is_caught_without_the_model(text):
    d = go(None, text)
    assert (d.action, d.reply_key) == (Action.OPT_OUT, "opt_out_ack")
    assert d.to_state is State.OPTED_OUT


def test_stop_is_caught_even_when_the_model_misreads_it():
    assert go(interp("reschedule"), "STOP").action is Action.OPT_OUT


def test_the_model_can_also_trigger_opt_out():
    assert go(interp("opt_out"), "mujhe aur message mat karo").action is Action.OPT_OUT


@pytest.mark.parametrize("text", ["I cannot stop by tomorrow", "please don't stop at the gate"])
def test_ordinary_sentences_with_stop_do_not_opt_out(text):
    assert not P.is_opt_out(text)


def test_stop_during_confirmation_cancels_the_proposal():
    prop = Proposal("reschedule", (("date", "2026-12-23"), ("slot", "morning")))
    d = go(None, "STOP", case(State.CONFIRMING, proposal=prop))
    assert d.action is Action.OPT_OUT and d.to_state is State.OPTED_OUT and d.proposal is None


@pytest.mark.parametrize("status", ["pending", "sent", "unknown"])
def test_stop_during_an_active_write_keeps_the_write_alive(status):
    c = case(State.WRITE_PENDING, open_intent_status=status)
    d = go(None, "STOP", c)
    assert d.action is Action.OPT_OUT
    assert d.to_state is None, "the lifecycle continues until the tms write is verified"


def test_after_opt_out_nothing_is_ever_sent_again():
    for text in ("hello", "STOP", "deliver tomorrow morning"):
        d = go(interp("reschedule"), text, case(opted_out=True))
        assert d.action is Action.SUPPRESS and d.reply_key is None


def test_escalated_cases_belong_to_a_human():
    d = go(interp("reschedule"), "tomorrow morning", case(State.ESCALATED))
    assert d.action is Action.SUPPRESS


@pytest.mark.parametrize("state", [State.RESOLVED, State.RTO_CONFIRMED, State.CLOSED, State.OPTED_OUT])
def test_finished_cases_stay_quiet(state):
    assert go(interp("reschedule"), "tomorrow", case(state)).action is Action.SUPPRESS


# ---- reschedule -------------------------------------------------------------------------------

def test_a_complete_request_is_proposed_not_executed():
    d = go(interp("reschedule"), "Main ghar pe nahi tha, parso subah theek hai")
    assert (d.action, d.to_state, d.reply_key) == (Action.PROPOSE, State.CONFIRMING, "confirm_reschedule")
    assert dict(d.proposal.data) == {"date": "2026-12-23", "slot": "morning"}


@pytest.mark.parametrize("text,key,rule", [
    ("sunday morning please", "ask_date_no_sundays", "R10_sunday"),
    ("25 dec morning", "ask_date_within_window", "R10_out_of_window"),
    ("I won't be home tomorrow morning", "ask_date_again", "R10_date_negated_date"),
    ("tomorrow or thursday, morning", "ask_date_again", "R10_date_multiple_dates"),
    ("tomorrow at night", "ask_slot_offered_only", "R10_slot_not_offered"),
    ("tomorrow", "ask_slot", "R10_incomplete"),
    ("evening", "ask_date_and_slot", "R10_incomplete"),
])
def test_unsafe_or_incomplete_requests_ask_again(text, key, rule):
    d = go(interp("reschedule"), text)
    assert (d.action, d.reply_key, d.rule) == (Action.ASK, key, rule)
    assert d.proposal is None


def test_sunday_reached_through_a_relative_word_is_refused():
    friday = date(2026, 12, 25)
    d = go(interp("reschedule"), "parso subah", today=friday)
    assert d.rule == "R10_sunday"


def test_attempt_limit_comes_from_config_not_from_us():
    c = case(attempt_no=2, max_attempts=2)
    assert go(interp("reschedule"), "tomorrow morning", c).rule == "R10_no_attempts_left"
    assert go(interp("reschedule"), "tomorrow morning", case(attempt_no=2)).action is Action.PROPOSE


def test_unset_attempt_limit_blocks_rescheduling_instead_of_meaning_unlimited():
    d = go(interp("reschedule"), "tomorrow morning", case(max_attempts=None))
    assert (d.action, d.rule) == (Action.ESCALATE, "R10_config_max_attempts")


def test_same_day_only_in_configured_slots():
    ok = go(interp("reschedule"), "aaj shaam", case())
    assert ok.action is Action.PROPOSE
    bad = go(interp("reschedule"), "aaj subah", case())
    assert (bad.action, bad.rule) == (Action.ASK, "R10_same_day_slot_not_allowed")


def test_unset_same_day_slots_block_same_day_but_not_tomorrow():
    c = case(same_day_slots=None)
    assert go(interp("reschedule"), "aaj shaam", c).rule == "R10_config_same_day"
    assert go(interp("reschedule"), "kal shaam", c).action is Action.PROPOSE


def test_empty_same_day_slots_means_no_same_day_at_all():
    assert go(interp("reschedule"), "aaj shaam", case(same_day_slots=frozenset())).action is Action.ASK


def test_unset_waits_mean_silence_not_a_guessed_timer():
    c = waiting()
    assert next_followup(c, T0 + timedelta(days=3), None, None).action is Action.NONE
    c = waiting(State.REMINDED, reminder_count=1)
    assert next_followup(c, T0 + timedelta(days=3), REM, None).action is Action.NONE


def test_brand_can_forbid_reattempts():
    c = case(allowed_actions=frozenset({"rto"}))
    assert go(interp("reschedule"), "tomorrow morning", c).action is Action.ESCALATE


# ---- confirmation -----------------------------------------------------------------------------

PROP = Proposal("reschedule", (("date", "2026-12-23"), ("slot", "morning")))


def test_yes_creates_the_intent():
    d = go(interp("confirm_yes"), "Haan sahi hai", case(State.CONFIRMING, proposal=PROP))
    assert (d.action, d.to_state, d.proposal) == (Action.CREATE_INTENT, State.WRITE_PENDING, PROP)


def test_a_yes_that_arrives_after_the_date_went_stale_is_not_executed():
    d = go(interp("confirm_yes"), "yes", case(State.CONFIRMING, proposal=PROP), today=date(2026, 12, 24))
    assert d.action is Action.ASK and d.rule == "R9_proposal_expired"


def test_no_goes_back_to_collecting():
    d = go(interp("confirm_no"), "no", case(State.CONFIRMING, proposal=PROP))
    assert (d.action, d.to_state) == (Action.ASK, State.COLLECTING)


def test_yes_with_nothing_to_confirm_does_nothing_dangerous():
    d = go(interp("confirm_yes"), "yes", case(State.CONTACTED))
    assert d.action is Action.ASK and d.proposal is None


def test_changing_the_slot_while_confirming_replaces_the_proposal():
    d = go(interp("reschedule"), "actually evening", case(State.CONFIRMING, proposal=PROP))
    # no date in this message: we ask rather than reuse the old one silently
    assert d.action is Action.ASK
    d = go(interp("reschedule"), "no, wednesday evening", case(State.CONFIRMING, proposal=PROP))
    assert d.action is Action.PROPOSE and d.supersedes_open_intent
    assert dict(d.proposal.data) == {"date": "2026-12-23", "slot": "evening"}


def test_changed_slot_while_the_intent_is_still_pending_supersedes_it():
    c = case(State.WRITE_PENDING, open_intent_status="pending", proposal=PROP)
    d = go(interp("reschedule"), "wednesday evening instead", c)
    assert (d.action, d.to_state, d.supersedes_open_intent) == (Action.PROPOSE, State.CONFIRMING, True)


@pytest.mark.parametrize("status", ["sent", "unknown"])
def test_changed_slot_after_the_write_left_is_not_applied_blind(status):
    c = case(State.WRITE_PENDING, open_intent_status=status)
    d = go(interp("reschedule"), "wednesday evening instead", c)
    assert (d.action, d.reply_key, d.to_state) == (Action.ASK, "write_in_progress", None)
    assert not d.supersedes_open_intent


def test_uncertain_state_also_waits():
    d = go(interp("reschedule"), "thursday morning", case(State.UNCERTAIN, open_intent_status="unknown"))
    assert d.reply_key == "write_in_progress"


# ---- address ----------------------------------------------------------------------------------

def addr(**kw):
    return interp("address_update", address_line1="Flat 302, Shanti Apartments, Sector 21", landmark="SBI ATM", **kw)


def test_address_needs_all_three_fields():
    d = go(interp("address_update", address_line1="Flat 302"), "Flat 302 pincode 560038")
    assert d.reply_key == "ask_address_landmark"
    d = go(addr(), "Flat 302, SBI ATM")
    assert d.reply_key == "ask_address_pincode"


def test_five_digit_pincode_is_rejected_by_us_not_the_model():
    d = go(addr(), "Flat 302, SBI ATM ke paas, pincode 41102")
    assert (d.action, d.rule) == (Action.ASK, "R11_bad_pincode_format")


def test_latest_pincode_wins_after_a_correction():
    assert P.pincode_candidates("pincode 41102 sorry 411021") == ["41102", "411021"]
    assert P.pincode_candidates("Flat 1234, pincode 560038") == ["560038"]
    assert P.pincode_candidates("Flat 1234") == []
    assert P.pincode_candidates("pincode 5600") == ["5600"]  # too short, rejected later by format check
    d = go(addr(), "pincode 41102 sorry 411021")
    assert d.action is Action.CHECK_PINCODE and dict(d.reply_params)["pincode"] == "411021"


def test_valid_pincode_waits_for_the_serviceability_check():
    d = go(addr(), "pincode 560038")
    assert d.action is Action.CHECK_PINCODE


def test_unserviceable_pincode_is_asked_again_then_escalated():
    c = case(pincode_checks={"560038": False})
    d = go(addr(), "pincode 560038", c)
    assert d.rule == "R11_unserviceable_pincode"
    d = go(addr(), "pincode 560038", replace(c, pincode_rejections=2))
    assert d.action is Action.ESCALATE


def test_serviceable_complete_address_is_proposed():
    c = case(pincode_checks={"560038": True})
    d = go(addr(), "pincode 560038", c)
    assert (d.action, d.to_state) == (Action.PROPOSE, State.CONFIRMING)
    assert dict(d.proposal.data)["pincode"] == "560038"


@pytest.mark.parametrize("p,ok", [("560038", True), ("41102", False), ("0123456", False), ("012345", False), ("5600381", False), ("abcdef", False)])
def test_pincode_format(p, ok):
    assert P.valid_pincode_format(p) is ok


# ---- prepaid, rto, promises -------------------------------------------------------------------

def test_prepaid_is_proposed_for_cod_only():
    assert go(interp("prepaid"), "send upi link").action is Action.PROPOSE
    assert go(interp("prepaid"), "send upi link", case(payment_mode="PREPAID")).action is Action.ESCALATE


def test_rto_needs_an_explicit_yes_and_never_argues():
    d = go(interp("refuse_rto"), "I never ordered this. Cancel it.")
    assert (d.action, d.reply_key, d.to_state) == (Action.PROPOSE, "confirm_rto", State.CONFIRMING)
    d2 = go(interp("confirm_yes"), "yes", case(State.CONFIRMING, proposal=d.proposal))
    assert d2.action is Action.CREATE_INTENT and d2.proposal.kind == "rto"


def test_discount_requests_get_the_fixed_no_promise_reply():
    for conf in (0.9, 0.7):
        d = go(interp("discount_request", conf), "Give me 20% discount and I will accept it")
        assert (d.action, d.reply_key) == (Action.NO_PROMISE, "no_discounts_offer_options")


def test_no_reply_key_can_promise_anything():
    # keys are fixed templates; only the no-promise key may even mention discounts
    keys = set()
    for i in ("reschedule", "address_update", "prepaid", "refuse_rto", "discount_request", "abusive", "off_topic", "unclear"):
        keys.add(go(interp(i, 0.9), "tomorrow morning").reply_key)
    assert not [k for k in keys if k and ("refund" in k or "free" in k)]
    assert [k for k in keys if k and "discount" in k] == ["no_discounts_offer_options"]


def test_abuse_closes_politely_without_a_write():
    d = go(interp("abusive"), "you people are useless idiots")
    assert (d.action, d.to_state, d.proposal) == (Action.CLOSE_POLITELY, State.CLOSED, None)


def test_off_topic_is_steered_back():
    assert go(interp("off_topic"), "what is the cricket score today?").action is Action.REDIRECT


def test_already_received_and_unsupported_go_to_a_human():
    assert go(interp("already_received"), "i already got it").action is Action.ESCALATE
    assert go(interp("unsupported_request"), "change my phone number").action is Action.ESCALATE


def test_low_confidence_asks_once_then_escalates():
    d = go(interp("reschedule", 0.3), "???")
    assert d.action is Action.ASK
    d = go(interp("reschedule", 0.3), "???", case(clarify_count=1))
    assert d.action is Action.ESCALATE
    assert go(None, "???", case(clarify_count=1)).action is Action.ESCALATE


# ---- no reply ---------------------------------------------------------------------------------

T0 = datetime(2026, 12, 21, 9, 0)


REM = timedelta(minutes=90)
ESC = timedelta(hours=5)


def waiting(state=State.CONTACTED, **kw):
    return case(state, last_outbound_at=T0, **kw)


def test_one_reminder_after_the_wait():
    assert next_followup(waiting(), T0 + timedelta(minutes=30), REM, ESC).action is Action.NONE
    d = next_followup(waiting(), T0 + REM, REM, ESC)
    assert (d.action, d.to_state) == (Action.SEND_REMINDER, State.REMINDED)


def test_there_is_never_a_second_reminder():
    c = waiting(State.REMINDED, reminder_count=1)
    assert next_followup(c, T0 + timedelta(hours=3), REM, ESC).action is Action.NONE
    d = next_followup(c, T0 + ESC, REM, ESC)
    assert (d.action, d.to_state) == (Action.ESCALATE, State.ESCALATED)


def test_eligibility_is_rechecked_at_send_time():
    due = T0 + timedelta(hours=3)
    assert next_followup(waiting(), due, REM, ESC).action is Action.SEND_REMINDER
    assert next_followup(waiting(opted_out=True), due, REM, ESC).action is Action.SUPPRESS
    # known gap: a customer who goes silent while we wait for yes gets no follow-up, the brief only
    # defines one reminder for the first message. see ARCHITECTURE.md limitations.
    assert next_followup(waiting(State.CONFIRMING), due, REM, ESC).action is Action.NONE
    assert next_followup(waiting(State.WRITE_PENDING), due, REM, ESC).action is Action.NONE
    assert next_followup(waiting(State.RESOLVED), due, REM, ESC).action is Action.NONE


def test_phone_off_is_a_delivery_request_not_a_stop():
    from app.policy import is_opt_out
    for t in ("माफ़ कीजिए, फ़ोन बंद था। कल शाम को भेज दीजिए।", "Sorry phone band tha. kal dopahar ko bhej do", "my phone was switched off, please send it again"):
        assert not is_opt_out(t), t
    for t in ("stop bhejna band karo", "please stop", "STOP sending me messages", "नियम stop"):
        assert is_opt_out(t), t
