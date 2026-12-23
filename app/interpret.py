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
from .policy import Interpretation


class Interpreter(Protocol):
    def interpret(self, ctx: CaseContext, history: list[tuple[str, str]], text: str) -> Interpretation | None: ...


_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_HINGLISH = re.compile(
    r"\b(hai|hain|nahi|nahin|nhi|haan|han|ji|kal|parso|aaj|mera|meri|mujhe|kar|karo|karna|chahiye|"
    r"bhejo|bhej|ghar|paas|subah|dopahar|shaam|raat|wapas|mat|abhi|kripya|aap|tum|ka|ke|ki|ko|se|mein|me)\b",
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


_YES = _rx(r"^\W*(yes|yeah|yep|yup|ok|okay|sure|confirm|confirmed|correct|right|haan|han|ha|haa|ji haan|theek hai|thik hai|sahi|kar do|kardo|done)\W*$",
           r"^\W*(हाँ|हां|जी|ठीक है|सही|कर दो|कर दीजिए)\W*$", r"^\W*(ஆம்|சரி|ஓகே|செய்யுங்கள்)\W*$",
           r"\b(yes please|go ahead|please do|haan kar do|haan karo)\b")
_NO = _rx(r"^\W*(no|nope|nahi|nahin|nhi|na|cancel|wrong|galat)\W*$", r"^\W*(नहीं|ना|गलत|रहने दो)\W*$",
          r"^\W*(இல்லை|வேண்டாம்|தவறு)\W*$", r"\b(don'?t|do not|mat karo|ruk jao|rehne do)\b.*\b(do|change|update|that|ye|ise)\b")
_STOPWORDS = _rx(r"\b(stop|unsubscribe|opt[\s-]?out)\b")
_ABUSE = _rx(r"\b(fuck|bastard|bitch|idiot|stupid|chutiya|madarchod|bhosdi|gandu|harami|saala|kutta|scam|fraud|thief|chor)\b",
             r"(मूर्ख|कमीने|चोर|बेवकूफ)")
_DISCOUNT = _rx(r"\b(discount|refund|free delivery|free shipping|coupon|cashback|compensation|waive|waiver|money back|paise wapas|"
                r"cheaper|price (cut|drop|reduce)|kam karo|sasta|mufat)\b", r"(छूट|रिफंड|मुफ्त|पैसे वापस|தள்ளுபடி|இலவச)")
_RTO = _rx(r"\b(return (it|this|the order)|send (it )?back|rto|cancel (the |my )?order|don'?t want|do not want|not interested|"
           r"order cancel|wapas bhej|wapas kar|nahi chahiye|nhi chahiye|cancel kar|return kar)\b",
           r"(नहीं चाहिए|वापस भेज|ऑर्डर कैंसल|कैंसल कर)", r"(வேண்டாம்.*ஆர்டர்|ஆர்டர்.*ரத்து|திருப்பி அனுப்ப|ரத்து)")
_PREPAID = _rx(r"\b(prepaid|pay online|paid online|online pay|pay now|upi|already paid|pay by (card|upi))\b",
               r"(प्रीपेड|ऑनलाइन (पे|भुगतान)|अभी पे)", r"(முன்கட்டணம்|ஆன்லைனில் (செலுத்த|பணம்))")
_ADDRESS = _rx(r"\b(address|addr|pincode|pin code|landmark|flat|house no|door no|apartment|wrong address|new address|deliver (it )?to)\b",
               r"(पता|एड्रेस|पिनकोड|लैंडमार्क|फ्लैट)", r"(முகவரி|பின்கோடு)")
_RESCHEDULE = _rx(r"\b(tomorrow|today|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|afternoon|evening|"
                  r"reschedule|re-?attempt|try again|deliver (it )?(on|at|by)|next day|day after|kal|parso|aaj|subah|dopahar|shaam|"
                  r"raat|baad mein|later|slot|deliver kar|delivery kar|bhej do|aa jao)\b",
                  r"(कल|परसों|आज|सुबह|दोपहर|शाम|रात|दोबारा|डिलीवरी कर|रीशेड्यूल)",
                  r"(நாளை|நாளைக்கு|இன்று|நாளை மறுநாள்|காலை|மதியம்|மாலை|இரவு|மீண்டும்|டெலிவரி)",
                  r"\b\d{1,2}(st|nd|rd|th)?\s*(dec|jan|feb|mar|december|january)\b", r"\b\d{1,2}[/-]\d{1,2}\b")
_RECEIVED = _rx(r"\b(already (got|received|delivered)|received it|got it already|mil gaya|mil chuka|pahunch gaya)\b",
                r"(मिल गया|मिल चुका|पहुँच गया)", r"(கிடைத்துவிட்டது|வந்துவிட்டது)")
_OFFTOPIC = _rx(r"\b(weather|joke|cricket|movie|recipe|who are you|are you a (bot|robot)|your name|loan|insurance|job)\b")
_ADDR_LEAD = re.compile(
    r"^(?:.*?\b(?:my )?(?:new |correct |right )?address\s*(?:is|:|to|hai|=)?\s*|.*?\b(?:mera|meri)\s+(?:naya\s+)?address\s*(?:ye\s+hai|hai|:)?\s*|"
    r".*?(?:deliver (?:it )?to|send (?:it )?to)\s+)", re.I | re.S)
_LANDMARK = re.compile(r"\b(?:near|opposite|opp\.?|behind|next to|landmark(?: is)?|ke paas|ke samne|ke pass)\b[:\s]*(.+)", re.I | re.S)
_PIN = re.compile(r"(?<!\d)\d{5,7}(?!\d)")


def _address_parts(text: str) -> tuple[str | None, str | None]:
    body = _ADDR_LEAD.sub("", text, count=1) if _ADDR_LEAD.match(text) else text
    body = _PIN.sub(" ", body)
    body = re.sub(r"\b(pin ?code|pincode|pin)\b\W*", " ", body, flags=re.I)
    landmark = None
    m = _LANDMARK.search(body)
    if m:
        landmark = re.sub(r"\s+", " ", m.group(1)).strip(" ,.;")
        body = body[: m.start()]
    line1 = re.sub(r"\s+", " ", body).strip(" ,.;:-") or None
    if line1 and len(line1) < 4:
        line1 = None
    return line1, (landmark or None)


class RuleInterpreter:
    """order matters: safety intents first, then yes/no, then what they want changed."""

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
        if _YES.search(t) and not _NO.search(t):
            return out("confirm_yes", 0.95)
        if _NO.search(t):
            return out("confirm_no", 0.9)
        if _RECEIVED.search(t):
            return out("already_received", 0.85)
        if _RTO.search(t) and not _RESCHEDULE.search(t.replace("don't want", "")):
            return out("refuse_rto", 0.85)
        has_pin = bool(_PIN.search(t))
        if _ADDRESS.search(t) or (has_pin and not _RESCHEDULE.search(t)):
            line1, landmark = _address_parts(t)
            return out("address_update", 0.85, address_line1=line1, landmark=landmark)
        if _PREPAID.search(t):
            return out("prepaid", 0.85)
        if _RESCHEDULE.search(t):
            return out("reschedule", 0.85)
        if _RTO.search(t):
            return out("refuse_rto", 0.8)
        if _OFFTOPIC.search(t):
            return out("off_topic", 0.8)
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
