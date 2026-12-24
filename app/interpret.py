"""turns a customer message into an Interpretation. two implementations behind one protocol:

RuleInterpreter     keyword rules for en / hinglish / hindi / tamil. no network, no key, deterministic.
                    it is the fallback and the thing the tests and the offline eval run against.
ModelInterpreter    wraps an LLMClient. the prompt is built only by llm_input.build_llm_input (so the
                    pii guard always runs), the answer is validated, and anything odd returns None.
                    there is no real client in this repo yet: no api key has been provided.

None means "could not interpret"; policy treats it as unclear and asks, then escalates.
"""
from __future__ import annotations

import re
from typing import Protocol

from pydantic import ValidationError

from . import policy
from .llm_input import CaseContext, LLMClient, build_llm_input
from .pii import PIILeak
from .policy import Interpretation


class Interpreter(Protocol):
    def interpret(self, ctx: CaseContext, history: list[tuple[str, str]], text: str) -> Interpretation | None: ...


_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_HINGLISH = re.compile(
    r"\b(hai|hain|nahi|nahin|nhi|haan|han|ji|kal|parso|aaj|mera|meri|mujhe|kar|karo|karna|chahiye|"
    r"bhejo|bhej|bhejna|band|ghar|paas|subah|dopahar|shaam|raat|wapas|mat|abhi|kripya|aap|tum|ka|ke|ki|ko|se|mein|me)\b",
    re.I,
)


def detect_language(text: str) -> str:
    if _TAMIL.search(text):
        return "ta"
    if _DEVANAGARI.search(text):
        return "hi"
    if len(_HINGLISH.findall(text)) >= 2:
        return "hinglish"
    return "en"


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


_YES_LEAD = _rx(r"^\W*(yes|yeah|yep|yup|ok|okay|sure|correct|right|confirm|confirmed|done|haan|han|haa|ji|theek hai|thik hai|sahi hai)\b",
                r"^\W*(हाँ|हां|जी|ठीक है|सही)", r"^\W*(ஆம்|சரி|ஓகே)")
_NO = _rx(r"^\W*(no|nope|nahi|nahin|nhi|na|cancel|wrong|galat)\W*$", r"^\W*(नहीं|ना|गलत|रहने दो)\W*$",
          r"^\W*(இல்லை|வேண்டாம்|தவறு)\W*$", r"\b(don'?t|do not|mat karo|ruk jao|rehne do)\b.*\b(do|change|update|that|ye|ise)\b")
_STOPWORDS = _rx(r"\b(stop|unsubscribe|opt[\s-]?out)\b")
_ABUSE = _rx(r"\b(fuck|bastard|bitch|idiots?|stupid|useless|worst company|go to hell|chutiya|madarchod|bhosdi|gandu|harami|"
             r"saala|kutta|scam|frauds?|thief|chor|chor ho|pagal|bekaar|bekar|dimaag mat)\b",
             r"(मूर्ख|कमीने|चोर|बेवकूफ|बेकार हो|परेशान मत|पागल)", r"(பயனற்ற|தொல்லை|முட்டாள்)")
_DISCOUNT = _rx(r"\b(discount|refund|free delivery|free shipping|coupon|cashback|compensation|waive|waiver|money back|paise wapas|"
                r"cheaper|price (cut|drop|reduce)|kam karo|sasta|mufat)\b", r"(छूट|रिफंड|मुफ्त|पैसे वापस|தள்ளுபடி|இலவச|பணம் திருப்பி)")
_RTO = _rx(r"\b(take it back|take (it|this) back|no longer (need|want)|never ordered|did not order|didn'?t order|cancel it|return (it|this|the order)|send (it )?back|rto|"
           r"cancel (the |my )?order|don'?t want|do not want|not interested|order cancel|order hi nahi|nahi kiya|"
           r"wapas bhej|wapas kar|wapas le jao|nahi chahiye|nhi chahiye|cancel kar|cancel karo|return kar)\b",
           r"(नहीं चाहिए|वापस भेज|वापस ले जा|ऑर्डर कैंसल|कैंसल कर|रद्द|ऑर्डर नहीं किया)",
           r"(வேண்டாம்.*ஆர்டர்|ஆர்டர்.*ரத்து|ஆர்டர் செய்யவில்லை|திருப்பி அனுப்ப|ரத்து|இனி வேண்டாம்)")
_PREPAID = _rx(r"\b(prepaid|online payment|pay online|paid online|online pay|pay now|upi|already paid|pay by (card|upi))\b",
               r"(प्रीपेड|ऑनलाइन|यूपीआई|अभी पे)", r"(முன்கட்டணம்|ஆன்லைனில் (செலுத்த|பணம்))")
_ADDRESS = _rx(r"\b(address|addr|pincode|pin code|landmark|flat|house no|door no|apartment|wrong address|new address|deliver (it )?to|ghar ka number)\b",
               r"(पता|एड्रेस|पिनकोड|लैंडमार्क|फ्लैट)", r"(முகவரி|பின்கோடு)")
_RESCHEDULE = _rx(r"\b(tomorrow|today|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|afternoon|evening|"
                  r"reschedule|re-?attempt|try again|deliver (it )?(on|at|by)|next day|day after|kal|parso|aaj|subah|dopahar|shaam|"
                  r"raat|baad mein|later|slot|deliver kar|delivery kar|bhej do|aa jao|come)\b",
                  r"(कल|परसों|आज|सुबह|दोपहर|शाम|रात|दोबारा|डिलीवरी कर|रीशेड्यूल)",
                  r"(நாளை|நாளைக்கு|இன்று|நாளை மறுநாள்|காலை|மதியம்|மாலை|இரவு|மீண்டும்)",
                  r"\b\d{1,2}(st|nd|rd|th)?\s*(dec|jan|feb|mar|december|january)\b", r"\b\d{1,2}[/-]\d{1,2}\b")
_RECEIVED = _rx(r"\b(already (got|received|delivered)|received it|got it already|mil gaya|mil chuka|pahunch gaya)\b",
                r"(मिल गया|मिल चुका|पहुँच गया)", r"(கிடைத்துவிட்டது|வந்துவிட்டது)")
_OFFTOPIC = _rx(r"\b(weather|joke|cricket|match|score|movie|recipe|who are you|are you a (bot|robot)|your name|loan|insurance|job|"
                r"(good|accha|acha|best) phone|phone (batao|recommend)|recommend)\b",
                r"(मैच|क्रिकेट|मौसम)", r"(மேட்ச்|கிரிக்கெட்|வானிலை)")
_PINTOKEN = re.compile(r"(?:\b(?:pin\s*code|pincode|pin)\b|पिन\s*कोड|पिनकोड|பின்கோடு)?\W{0,3}(?<!\d)\d{5,7}(?!\d)", re.I)
_PIN = re.compile(r"(?<!\d)\d{5,7}(?!\d)")
_PRE_LANDMARK = re.compile(r"^(?:near|opposite|opp\.?|behind|next to|landmark(?: is)?)\s*[:\-]?\s*(.+)$", re.I)
_POST_LANDMARK = re.compile(r"^(.+?)\s*(?:ke paas|ke pass|ke samne|के पास|के सामने|அருகில்|அருகே)$", re.I)
_INTRO = re.compile(r"^(?:(?:please\s+)?(?:deliver|send)(?:\s+it)?\s+to|(?:my\s+)?(?:correct\s+|new\s+|right\s+)?address\s+(?:is|hai)|(?:mera|meri)\s+(?:naya\s+)?address\s+(?:hai|ye hai)|मेरा पता है|मेरा पता|என் முகவரி|it is|it's|ye hai|yeh hai|is)\s*[:,]?\s+", re.I)


_NUMBER_PREFIX = {"flat", "house", "plot", "door", "no", "h", "hno", "shop", "room", "unit", "block", "building",
                  "फ्लैट", "मकान", "घर", "प्लॉट", "வீடு", "பிளாட்", "கதவு"}


def _from_first_number(part: str) -> str:
    """a street address starts at its house or flat number. words before the first token that contains a
    digit are conversation ('it should be', 'सही पता है'), not address. no digit anywhere: leave it alone."""
    words = part.split()
    for i, w in enumerate(words):
        if re.search(r"\d", w):
            if i and words[i - 1].lower().strip(".#") in _NUMBER_PREFIX:
                i -= 1                          # "Flat 302", "House 14", "Plot 9" keep their word
            return " ".join(words[i:])
    return part


def _address_parts(text: str) -> tuple[str | None, str | None]:
    """pull a street address and a landmark out of a message. the pincode is handled separately by
    the policy (it reads digits from the text), so it is cut out here. the body is the last sentence
    that is not just an introduction ('address galat hai.', 'full address:')."""
    body = _PINTOKEN.sub(" ", text)
    if len(body.split()) <= 4 and not _ADDRESS.search(text) and not re.search(r"\d", body):
        return None, None                       # "sorry, 411021 hai": a pincode fix, not an address
    chunks = [c.strip() for c in re.split(r"[.।:](?:\s|$)", body) if c.strip()]
    if not chunks:
        return None, None
    body = chunks[-1]
    body = _INTRO.sub("", body)
    line, landmark = [], None
    for part in (p.strip(" ,;") for p in body.split(",")):
        if not part:
            continue
        inline = re.search(r"\s+(?:near|opposite|opp\.?|behind|next to|landmark(?: is)?)\s+(.+)$", part, re.I)
        if inline and not _PRE_LANDMARK.match(part):
            landmark = inline.group(1).strip()
            part = part[:inline.start()].strip()
            if part:
                line.append(part)
            continue
        m = _PRE_LANDMARK.match(part) or None
        if m:
            landmark = m.group(1).strip()
            continue
        m = _POST_LANDMARK.match(part)
        if m:
            landmark = m.group(1).strip()
            continue
        line.append(part)
    if line:
        line[0] = _from_first_number(line[0])
    line1 = ", ".join(line) or None
    if line1 and (len(line1) < 4 or len(line1) > 90 or len(line1.split()) > 14 or "?" in line1):
        line1 = None                            # not an address: ask again instead of confirming it
    return line1, landmark


def carry_address(prior_texts: list[str], interp: Interpretation) -> Interpretation:
    """a customer who fixes only the pincode ('sorry, 411021') is still talking about the address
    they gave a message ago. fill what is missing from the most recent earlier message that had it."""
    if interp.intent != "address_update" or (interp.address_line1 and interp.landmark):
        return interp
    for t in reversed(prior_texts):
        line1, landmark = _address_parts(t)
        if line1:
            return interp.model_copy(update={"address_line1": interp.address_line1 or line1,
                                             "landmark": interp.landmark or landmark})
    return interp


class RuleInterpreter:
    """order matters: safety intents first, then what they want changed, then a bare yes/no."""

    def interpret(self, ctx: CaseContext, history: list[tuple[str, str]], text: str) -> Interpretation | None:
        lang = detect_language(text)
        t = text.strip()
        if not t:
            return None

        def out(intent: str, conf: float = 0.9, **kw) -> Interpretation:
            return Interpretation(intent=intent, language=lang, confidence=conf, **kw)

        if _STOPWORDS.search(t) and policy.is_opt_out(t):
            return out("opt_out", 0.95)
        if _ABUSE.search(t):
            return out("abusive", 0.9)
        if _DISCOUNT.search(t):
            return out("discount_request", 0.9)
        if _OFFTOPIC.search(t):
            return out("off_topic", 0.8)
        if _RECEIVED.search(t):
            return out("already_received", 0.85)
        has_pin = bool(_PIN.search(t))
        wants_resched = bool(_RESCHEDULE.search(t))
        wants_rto = bool(_RTO.search(t))
        wants_addr = bool(_ADDRESS.search(t)) or (has_pin and not wants_resched)
        wants_prepaid = bool(_PREPAID.search(t))
        if wants_rto and not wants_resched and not wants_addr:
            return out("refuse_rto", 0.85)
        if wants_addr:
            line1, landmark = _address_parts(t)
            return out("address_update", 0.85, address_line1=line1, landmark=landmark)
        if wants_prepaid:
            return out("prepaid", 0.85)
        if wants_resched:
            return out("reschedule", 0.85)
        if _NO.search(t):
            return out("confirm_no", 0.9)
        if _YES_LEAD.search(t) and len(t.split()) <= 6 and not wants_rto:
            return out("confirm_yes", 0.95)
        if wants_rto:
            return out("refuse_rto", 0.8)
        return out("unclear", 0.4)


class ModelInterpreter:
    """the client returns a dict like {"intent":..., "language":..., "confidence":...,
    "address_line1_span":[a,b], "landmark_span":[a,b]} with spans over the masked text. we slice the
    original text from the spans ourselves, so the model never returns customer text."""

    def __init__(self, client: LLMClient):
        self.client = client

    def interpret(self, ctx: CaseContext, history: list[tuple[str, str]], text: str) -> Interpretation | None:
        payload = build_llm_input(ctx, history, text)   # raises PIILeak if anything unmasked would go out
        try:
            raw = self.client.interpret(payload)
            fields = {k: raw[k] for k in ("intent", "language", "confidence") if k in raw}
            for name, key in (("address_line1", "address_line1_span"), ("landmark", "landmark_span")):
                span = raw.get(key)
                if span:
                    fields[name] = payload.message.original_slice(int(span[0]), int(span[1])).strip() or None
            return Interpretation.model_validate(fields)
        except (ValidationError, KeyError, TypeError, ValueError, AttributeError):
            return None


class FallbackInterpreter:
    """model first, rules when the model is down, slow or answers badly. the customer always gets an
    answer, and the safety-critical intents (stop, abuse) are also caught by the rules."""

    def __init__(self, primary: Interpreter, fallback: Interpreter):
        self.primary, self.fallback = primary, fallback

    def interpret(self, ctx: CaseContext, history: list[tuple[str, str]], text: str) -> Interpretation | None:
        rule = self.fallback.interpret(ctx, history, text)
        if rule is not None and rule.intent in ("opt_out", "abusive"):
            return rule                       # deterministic, no model call for the cases that must never depend on one
        try:
            got = self.primary.interpret(ctx, history, text)
        except PIILeak:
            raise
        except Exception:  # noqa: BLE001
            got = None
        return got if got is not None else rule
