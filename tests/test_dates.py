import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.dates import resolve_date, resolve_request, resolve_slot

MON = date(2026, 12, 21)  # a monday: +1 tue, +2 wed, +3 thu are all valid delivery days
FRI = date(2026, 12, 25)  # a friday: +1 is saturday, +2 is sunday


def d(text, today=MON):
    return resolve_date(text, today)


@pytest.mark.parametrize("text,offset", [
    ("Deliver tomorrow please", 1),
    ("Kal bhej do", 1),
    ("कल भेज देना।", 1),
    ("நாளைக்கு அனுப்புங்கள்", 1),
    ("day after tomorrow", 2),
    ("Main ghar pe nahi tha, parso subah theek hai", 2),
    ("हाँ चाहिए, परसों शाम में आ जाइए।", 2),
    ("நாளை மறுநாள் வாருங்கள்", 2),
    ("aaj hi aa jao", 0),
    ("आज शाम को आइए", 0),
    ("இன்று வாருங்கள்", 0),
    ("can you send it on thursday", 3),
    ("गुरुवार को आना", 3),
    ("24/12", 3),
    ("24 dec", 3),
    ("december 24th", 3),
])
def test_resolves_to_the_expected_day(text, offset):
    r = d(text)
    assert r.status == "resolved", r
    assert r.day == MON + timedelta(days=offset)


def test_day_after_tomorrow_is_not_also_tomorrow():
    # the phrase contains "tomorrow"; it must be one date, not two
    assert d("day after tomorrow evening").status == "resolved"
    assert d("நாளை மறுநாள்").status == "resolved"


def test_sunday_is_rejected_by_name():
    r = d("Sunday please")
    assert (r.status, r.reason) == ("rejected", "sunday")
    for text in ("रविवार को", "ravivar ko aana", "ஞாயிற்றுக்கிழமை வாருங்கள்"):
        assert d(text).reason == "sunday", text


def test_sunday_reached_by_relative_word_is_rejected():
    # on a friday, "day after tomorrow" lands on sunday
    r = d("parso bhej do", FRI)
    assert (r.status, r.reason, r.day) == ("rejected", "sunday", date(2026, 12, 27))
    assert d("tomorrow", FRI).status == "resolved"  # saturday is fine


def test_window_edges():
    assert d("25 dec").reason == "out_of_window"       # +4
    assert d("20 dec").reason == "out_of_window"       # yesterday rolls to next year, far away
    assert d("friday").reason == "out_of_window"       # +4
    assert d("24 dec").status == "resolved"            # +3 is the last day


def test_same_weekday_is_ambiguous():
    r = d("Can you send it on Monday?")
    assert (r.status, r.reason) == ("needs_clarification", "same_weekday")


def test_two_different_dates_need_clarification():
    r = d("tomorrow or thursday")
    assert (r.status, r.reason) == ("needs_clarification", "multiple_dates")
    assert d("kal ya parso").reason == "multiple_dates"


def test_the_same_date_named_twice_is_fine():
    assert d("tomorrow, yes tomorrow").status == "resolved"


@pytest.mark.parametrize("text", [
    "I won't be home tomorrow",
    "Kal ghar pe nahi rahunga",
    "कल घर पर नहीं रहूँगा",
    "நாளைக்கு வீட்டில் இருக்க மாட்டேன்",
    "I am travelling tomorrow",
])
def test_negated_dates_are_not_booked(text):
    r = d(text)
    assert (r.status, r.reason) == ("needs_clarification", "negated_date"), r


def test_negation_in_another_clause_does_not_block():
    assert d("not at home today, deliver tomorrow").day == MON + timedelta(days=1)
    assert d("Not tomorrow, day after tomorrow").day == MON + timedelta(days=2)


@pytest.mark.parametrize("text", [
    "Kal ghar pe nahi tha",
    "कल मैं घर पर नहीं था",
    "kal aaya tha courier",
])
def test_kal_with_a_past_marker_means_yesterday(text):
    assert d(text).status == "needs_clarification"


def test_the_english_word_the_is_not_a_past_marker():
    assert d("I was travelling. Deliver day after tomorrow in the evening please").status == "resolved"


@pytest.mark.parametrize("text", [
    "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 560038",
    "Send me a UPI link, I will pay now",
    "STOP",
    "What is the cricket score",
])
def test_no_date_found_in_unrelated_text(text):
    assert d(text).status == "none"


def test_slots():
    assert resolve_slot("parso subah").slot == "morning"
    assert resolve_slot("शाम में").slot == "evening"
    assert resolve_slot("மதியம் வாருங்கள்").slot == "afternoon"
    assert resolve_slot("காலையில் வாருங்கள்").slot == "morning"  # tamil suffix on the stem
    assert resolve_slot("dopahar ko").slot == "afternoon"


def test_slot_not_offered_and_multiple():
    assert resolve_slot("raat ko aana").reason == "not_offered"
    assert resolve_slot("morning or evening").reason == "multiple_slots"
    assert resolve_slot("tomorrow").status == "none"


def test_request_needs_both_parts():
    r = resolve_request("tomorrow", MON)
    assert not r.complete and r.missing == ["slot"]
    r = resolve_request("evening", MON)
    assert r.missing == ["date"]
    assert resolve_request("parso subah", MON).complete


PACK = os.environ.get("NDR_PACK_DIR")


@pytest.mark.skipif(not PACK, reason="set NDR_PACK_DIR to the unzipped dellivery pack")
def test_against_the_gold_conversations():
    rows = [json.loads(l) for l in Path(PACK, "sample_conversations.jsonl").read_text().splitlines()]
    wrong, false_dates = [], []
    for row in rows:
        if not row["customer_turns"]:
            continue
        first, gold = row["customer_turns"][0], row["gold"]
        r = resolve_request(first, MON)
        if gold["action"] == "reattempt":
            if not (r.complete and r.date.day == MON + timedelta(days=gold["day_offset"]) and r.slot.slot == gold["slot"]):
                wrong.append((row["conversation_id"], first, r))
        elif gold["action"] != "redirect" and r.date.status == "resolved":
            # redirect rows ("aaj match kaun jeeta?") contain a date word on purpose. the resolver
            # does not know intent; the policy layer only reads a date when the intent is reschedule.
            false_dates.append((row["conversation_id"], first))
    assert not wrong, wrong[:5]
    assert not false_dates, false_dates[:5]
