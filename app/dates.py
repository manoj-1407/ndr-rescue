"""deterministic delivery date and slot resolution.

the llm never computes dates. it may tell us the customer wants "a new slot", but the actual date
comes from here, so a wrong reschedule can always be traced to a rule and a matched phrase.

rules come from the client brief: re-attempts run from today to 3 days ahead, never on sundays, in
one of three slots. anything we cannot resolve safely comes back as needs_clarification so the agent
asks again instead of guessing. the customer confirmation step is the second safety net, because this
module does not understand negation ("not tomorrow").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
WINDOW_DAYS = 3
SLOTS = ("morning", "afternoon", "evening")

_LAT = "a-z0-9"
_DEV = "\u0900-\u097f"
_TAM = "\u0b80-\u0bff"
_WORD = f"{_LAT}{_DEV}{_TAM}"


def today_ist(now: datetime | None = None) -> date:
    now = now or datetime.now(IST)
    return now.astimezone(IST).date()


def _compile(phrases: list[str]) -> re.Pattern:
    """script aware word boundaries. python's \\b breaks on devanagari vowel signs, and tamil is
    agglutinative (suffixes stick to the stem), so tamil phrases only get a left boundary."""
    parts = []
    for p in phrases:
        body = re.escape(p)
        right = "" if re.search(f"[{_TAM}]", p) else f"(?![{_WORD}])"
        parts.append(f"(?<![{_WORD}]){body}{right}")
    return re.compile("|".join(parts))


# order matters: longer phrases first, and matched spans are removed before shorter ones run.
_DAY_AFTER = _compile([
    "day after tomorrow", "dayaftertomorrow", "overmorrow", "parso", "parson", "parsoon",
    "परसों", "परसो", "நாளை மறுநாள்", "நாளைமறுநாள்", "naalai marunaal", "nalai marunal",
])
_TOMORROW = _compile([
    "tomorrow", "tomorow", "tmrw", "tmr", "kal", "कल", "நாளைக்கு", "நாளை", "naalai", "nalai",
])
_TODAY = _compile([
    "today", "aaj", "आज", "இன்று", "இன்னைக்கு", "inru", "innaiku",
])

# (weekday number monday=0, phrases)
_WEEKDAYS: list[tuple[int, list[str]]] = [
    (0, ["monday", "mon", "somvar", "somwar", "सोमवार", "திங்கள்", "திங்கட்"]),
    (1, ["tuesday", "tue", "tues", "mangalvar", "mangalwar", "मंगलवार", "செவ்வாய்"]),
    (2, ["wednesday", "wed", "budhvar", "budhwar", "बुधवार", "புதன்"]),
    (3, ["thursday", "thu", "thur", "thurs", "guruvar", "veervar", "गुरुवार", "वीरवार", "வியாழ"]),
    (4, ["friday", "fri", "shukravar", "shukrawar", "शुक्रवार", "வெள்ளி"]),
    (5, ["saturday", "sat", "shanivar", "shaniwar", "शनिवार", "சனி"]),
    (6, ["sunday", "sun", "ravivar", "raviwar", "itwar", "itvar", "रविवार", "इतवार", "ஞாயிற்று", "ஞாயிறு"]),
]
_WEEKDAY_RES = [(n, _compile(p)) for n, p in _WEEKDAYS]

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_NUMERIC_DATE = re.compile(r"(?<![0-9/])(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?(?![0-9/])")
_DAY_MONTH = re.compile(rf"(?<![0-9])(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_ALT})(?![a-z])")
_MONTH_DAY = re.compile(rf"(?<![a-z])({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![0-9])")

_SLOT_WORDS = {
    "morning": ["morning", "subah", "subha", "सुबह", "காலை", "kaalai", "kalai"],
    "afternoon": ["afternoon", "dopahar", "dopehar", "दोपहर", "மதியம்", "madhiyam"],
    "evening": ["evening", "evng", "shaam", "sham", "शाम", "மாலை", "maalai", "malai"],
}
_SLOT_RES = {k: _compile(v) for k, v in _SLOT_WORDS.items()}
# slots we do not offer: say so instead of silently picking another one.
_NOT_OFFERED = _compile(["night", "raat", "रात", "இரவு", "midnight", "late night"])

# a past marker in the same clause after kal/parso means "yesterday"/"day before yesterday".
_PAST_CUE = re.compile(
    rf"(?<![{_WORD}])(tha|thi|hua|hui|gaya|gayi|aaya|aayi|yesterday|था|थी|थे|हुआ|गया|गयी|आया|आयी|நேற்று|கடந்த)(?![{_WORD}])"
)
_NEGATION = re.compile(
    rf"(?<![{_WORD}])(not|never|cannot|cant|can't|won't|wont|busy|away|travelling|traveling|unavailable|out of town|nahi|nahin|nhi|mat|नहीं|नही|मत|बिजी)(?![{_WORD}])"
    r"|n't|மாட்டேன்|மாட்டோம்|இல்லை|முடியாது"
)
_CLAUSE_END = re.compile(r"[.,;!?।\n]")


@dataclass(frozen=True)
class DateResult:
    status: str  # resolved | needs_clarification | rejected | none
    day: date | None = None
    reason: str | None = None  # sunday | out_of_window | multiple_dates | past_reference | same_weekday | negated_date
    matched: tuple[str, ...] = ()


@dataclass(frozen=True)
class SlotResult:
    status: str  # resolved | needs_clarification | rejected | none
    slot: str | None = None
    reason: str | None = None  # multiple_slots | not_offered


@dataclass(frozen=True)
class DeliveryRequest:
    date: DateResult
    slot: SlotResult

    @property
    def complete(self) -> bool:
        return self.date.status == "resolved" and self.slot.status == "resolved"

    @property
    def missing(self) -> list[str]:
        out = []
        if self.date.status != "resolved":
            out.append("date")
        if self.slot.status != "resolved":
            out.append("slot")
        return out


def _norm(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFC", text).lower()


def _cut(text: str, pat: re.Pattern) -> tuple[list[re.Match], str]:
    """find matches and blank them out so a shorter phrase cannot match inside a longer one."""
    found = list(pat.finditer(text))
    for m in reversed(found):
        text = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    return found, text


def _clause(text: str, start: int, end: int) -> str:
    left = max((m.end() for m in _CLAUSE_END.finditer(text, 0, start)), default=0)
    nxt = _CLAUSE_END.search(text, end)
    return text[left: nxt.start() if nxt else len(text)]


def _past_after(text: str, end: int) -> bool:
    rest = text[end:]
    cut = _CLAUSE_END.search(rest)
    return bool(_PAST_CUE.search(rest[: cut.start()] if cut else rest))


def _negated(text: str, start: int, end: int) -> bool:
    """a negation or unavailability cue in the same clause. "i won't be home tomorrow" names
    tomorrow but means anything except tomorrow, so we ask instead of booking it."""
    clause = _clause(text, start, end)
    return bool(_NEGATION.search(clause))


def _in_window(d: date, today: date) -> bool:
    return today <= d <= today + timedelta(days=WINDOW_DAYS)


def _next_year_safe(month: int, day: int, today: date) -> date | None:
    for year in (today.year, today.year + 1):
        try:
            cand = date(year, month, day)
        except ValueError:
            return None
        if cand >= today:
            return cand
    return None


def resolve_date(text: str, today: date) -> DateResult:
    full = _norm(text)
    t = full
    # candidates: (date or weekday number, raw phrase, start, end)
    cands: list[tuple[date | int, str, int, int]] = []
    past_ref = False
    bad_explicit = False

    for offset, pat in ((2, _DAY_AFTER), (1, _TOMORROW), (0, _TODAY)):
        found, t = _cut(t, pat)
        for m in found:
            # "kal"/"parso" also mean yesterday/the day before. a past cue later in the same
            # clause means the customer is describing what happened, not asking for a date.
            if offset in (1, 2) and _past_after(full, m.end()):
                past_ref = True
                continue
            cands.append((today + timedelta(days=offset), m.group(0).strip(), m.start(), m.end()))

    for n, pat in _WEEKDAY_RES:
        found, t = _cut(t, pat)
        cands += [(n, m.group(0).strip(), m.start(), m.end()) for m in found]

    for m in _NUMERIC_DATE.finditer(t):
        mo = int(m.group(2))
        d_ = _next_year_safe(mo, int(m.group(1)), today) if 1 <= mo <= 12 else None
        if d_ is None:
            bad_explicit = True
        else:
            cands.append((d_, m.group(0), m.start(), m.end()))
    for m in _DAY_MONTH.finditer(t):
        d_ = _next_year_safe(_MONTHS[m.group(2)], int(m.group(1)), today)
        if d_:
            cands.append((d_, m.group(0), m.start(), m.end()))
    for m in _MONTH_DAY.finditer(t):
        d_ = _next_year_safe(_MONTHS[m.group(1)], int(m.group(2)), today)
        if d_:
            cands.append((d_, m.group(0), m.start(), m.end()))

    days: dict[date, str] = {}
    negated: list[str] = []
    for value, raw, s, e in cands:
        if _negated(full, s, e):
            negated.append(raw)
            continue
        if isinstance(value, int):
            if value == 6:
                return DateResult("rejected", None, "sunday", (raw,))
            delta = (value - today.weekday()) % 7
            # naming today's own weekday could mean today or next week: ask.
            if delta == 0:
                return DateResult("needs_clarification", None, "same_weekday", (raw,))
            value = today + timedelta(days=delta)
        days[value] = raw

    if len(days) > 1:
        return DateResult("needs_clarification", None, "multiple_dates", tuple(days.values()))
    if not days:
        if negated:
            return DateResult("needs_clarification", None, "negated_date", tuple(negated))
        if past_ref or bad_explicit:
            return DateResult("needs_clarification", None, "past_reference")
        return DateResult("none")

    (day, raw), = days.items()
    if day.weekday() == 6:
        return DateResult("rejected", day, "sunday", (raw,))
    if not _in_window(day, today):
        return DateResult("rejected", day, "out_of_window", (raw,))
    return DateResult("resolved", day, None, (raw,))


def resolve_slot(text: str) -> SlotResult:
    t = _norm(text)
    hits = [name for name, pat in _SLOT_RES.items() if pat.search(t)]
    if len(hits) > 1:
        return SlotResult("needs_clarification", None, "multiple_slots")
    if hits:
        return SlotResult("resolved", hits[0])
    if _NOT_OFFERED.search(t):
        return SlotResult("rejected", None, "not_offered")
    return SlotResult("none")


def resolve_request(text: str, today: date) -> DeliveryRequest:
    return DeliveryRequest(resolve_date(text, today), resolve_slot(text))
