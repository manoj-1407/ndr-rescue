"""pii handling for the llm boundary and for logs.

legal's rule (kickoff call): no customer phone numbers or addresses in third-party ai logs. the llm
provider is a third party, so the prompt is where this matters most.

what we do:
  * phone numbers, the customer's name and the shipment's existing address are replaced by tokens
    before any text leaves our process.
  * any 5 to 7 digit run is tokenised too. that hides new pincodes, and pincode validation happens in
    our code (pincode.py later), never in the model.
  * the model may return character spans for the new address line and landmark. offsets are mapped
    back to the original message and sliced here, so the model never writes an address back to us.

what we do not do, and say so in ARCHITECTURE.md: a corrected address typed by the customer
("flat 302, shanti apartments") is free text the model has to read to find the spans. it still reaches
the provider. we cut the exposure (no phone, no name, no pincode, no existing address) but do not claim zero.
"""
from __future__ import annotations

import contextvars
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass(frozen=True)
class KnownPII:
    name: str | None = None
    phone: str | None = None
    line1: str | None = None
    city: str | None = None
    pincode: str | None = None


# indian mobile: optional +91 / 91 / 0 prefix, 10 digits starting 6-9, optional single space or dash
# in the middle ("98765 43210").
_PHONE = re.compile(r"(?<![\d])(?:\+?91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?![\d])")
_DIGIT_RUN = re.compile(r"(?<!\d)\d{5,7}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _flex(phrase: str) -> re.Pattern:
    parts = [re.escape(p) for p in phrase.split()]
    return re.compile(r"(?<![\w])" + r"\s+".join(parts) + r"(?![\w])", re.IGNORECASE)


def _known_patterns(known: KnownPII) -> list[tuple[str, re.Pattern]]:
    pats: list[tuple[str, re.Pattern]] = []
    if known.line1:
        pats.append(("ADDR", _flex(known.line1)))
    if known.city:
        pats.append(("CITY", _flex(known.city)))
    if known.name:
        for part in known.name.split():
            if len(part) >= 3:
                pats.append(("NAME", _flex(part)))
    return pats


@dataclass
class _Seg:
    masked_start: int
    masked_end: int
    orig_start: int
    orig_end: int
    token: bool


@dataclass
class Masked:
    text: str
    # keep originals out of repr so a stray print or log of this object cannot leak them
    original: str = field(repr=False)
    tokens: dict[str, str] = field(default_factory=dict, repr=False)
    _segs: list[_Seg] = field(default_factory=list, repr=False)

    def original_slice(self, start: int, end: int) -> str:
        """map a span in the masked text back to the original text. a span touching a token is
        widened to cover the whole original value, so we never return half of a redacted thing."""
        if not (0 <= start <= end <= len(self.text)):
            raise ValueError("span outside the masked text")
        o_start = o_end = None
        for s in self._segs:
            if o_start is None and start < s.masked_end:
                o_start = s.orig_start if s.token else s.orig_start + max(start - s.masked_start, 0)
            if s.masked_start < end:
                o_end = s.orig_end if s.token else s.orig_start + min(end, s.masked_end) - s.masked_start
        if o_start is None or o_end is None:
            return ""
        return self.original[o_start:o_end]


def tokenise(text: str, known: KnownPII | None = None) -> Masked:
    known = known or KnownPII()
    hits: list[tuple[int, int, str, str]] = []  # start, end, kind, value
    for m in _PHONE.finditer(text):
        hits.append((m.start(), m.end(), "PHONE", m.group(0)))
    for m in _EMAIL.finditer(text):
        hits.append((m.start(), m.end(), "EMAIL", m.group(0)))
    for m in _DIGIT_RUN.finditer(text):
        hits.append((m.start(), m.end(), "PIN", m.group(0)))
    for kind, pat in _known_patterns(known):
        for m in pat.finditer(text):
            hits.append((m.start(), m.end(), kind, m.group(0)))
    if known.phone:
        want = _digits(known.phone)[-10:]
        for m in re.finditer(r"[\d\s+\-]{8,}", text):
            if _digits(m.group(0)).endswith(want):
                hits.append((m.start(), m.end(), "PHONE", m.group(0)))

    # earliest first, longest first on ties; drop anything overlapping a kept hit
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    kept: list[tuple[int, int, str, str]] = []
    last_end = 0
    for h in hits:
        if h[0] >= last_end:
            kept.append(h)
            last_end = h[1]

    out, segs, tokens, counts = [], [], {}, {}
    pos = m_pos = 0
    for start, end, kind, value in kept:
        if start > pos:
            out.append(text[pos:start])
            segs.append(_Seg(m_pos, m_pos + start - pos, pos, start, False))
            m_pos += start - pos
        # same value twice gets the same token, so "411021" repeated stays recognisable
        existing = next((t for t, v in tokens.items() if v == value), None)
        if existing is None:
            counts[kind] = counts.get(kind, 0) + 1
            existing = f"[{kind}_{counts[kind]}]"
            tokens[existing] = value
        out.append(existing)
        segs.append(_Seg(m_pos, m_pos + len(existing), start, end, True))
        m_pos += len(existing)
        pos = end
    if pos < len(text):
        out.append(text[pos:])
        segs.append(_Seg(m_pos, m_pos + len(text) - pos, pos, len(text), False))
    return Masked("".join(out), text, tokens, segs)


# ---- the guard that sits in front of every llm call -------------------------------------------

class PIILeak(Exception):
    pass


def find_leaks(text: str, known: KnownPII) -> list[str]:
    """names the kinds of known pii still present. returns kinds only, never the values, so the
    error message itself is safe to log."""
    leaks = []
    if known.phone and _digits(known.phone)[-10:] in _digits(text):
        leaks.append("phone")
    if _PHONE.search(text):
        leaks.append("phone_pattern")
    for kind, pat in _known_patterns(known):
        if pat.search(text):
            leaks.append(kind.lower())
    if known.pincode and re.search(rf"(?<!\d){re.escape(known.pincode)}(?!\d)", text):
        leaks.append("pincode")
    return sorted(set(leaks))


def assert_clean(text: str, known: KnownPII) -> None:
    leaks = find_leaks(text, known)
    if leaks:
        raise PIILeak("prompt contains " + ", ".join(leaks))


# ---- logs -------------------------------------------------------------------------------------

_current: contextvars.ContextVar[KnownPII | None] = contextvars.ContextVar("pii_scope", default=None)


@contextmanager
def pii_scope(known: KnownPII):
    """inside this block, log records are scrubbed of this case's known values as well as the
    generic phone, email and digit-run patterns."""
    tok = _current.set(known)
    try:
        yield
    finally:
        _current.reset(tok)


def scrub(text: str, known: KnownPII | None = None) -> str:
    return tokenise(text, known if known is not None else _current.get()).text


class RedactingFilter(logging.Filter):
    """masks the formatted message and string args. install on handlers, not just loggers, so
    records from libraries are covered too."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = scrub(record.getMessage())
            record.args = ()
        except Exception:  # never let logging break the request
            record.msg = "[unloggable record]"
            record.args = ()
        return True


def install_log_redaction(handlers: list[logging.Handler] | None = None) -> None:
    targets = handlers if handlers is not None else logging.getLogger().handlers
    for h in targets:
        if not any(isinstance(f, RedactingFilter) for f in h.filters):
            h.addFilter(RedactingFilter())
