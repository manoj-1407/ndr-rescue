"""the only place a model prompt is assembled.

nothing else in the codebase should build prompt text, so the pii guard in front of it cannot be
bypassed by accident. no model call happens here; this module returns what would be sent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .pii import KnownPII, Masked, assert_clean, tokenise

SYSTEM = (
    "you interpret one customer message about a failed cash-on-delivery shipment. "
    "reply with the requested json only. never decide dates; report the customer's own words. "
    "tokens like [PHONE_1] or [PIN_1] stand for redacted values; do not guess them. "
    "never promise refunds, discounts or free delivery."
)


@dataclass(frozen=True)
class CaseContext:
    reason_code: str
    brand: str
    attempt_no: int
    language_hint: str | None
    known: KnownPII = field(repr=False)


@dataclass(frozen=True)
class LLMInput:
    system: str
    context: str
    history: list[tuple[str, str]]
    message: Masked


class LLMClient(Protocol):
    def interpret(self, payload: LLMInput) -> dict: ...


def build_llm_input(ctx: CaseContext, history: list[tuple[str, str]], message: str) -> LLMInput:
    """history is (speaker, text) with speaker in {"agent", "customer"}."""
    masked_history = [(who, tokenise(text, ctx.known).text) for who, text in history]
    masked_message = tokenise(message, ctx.known)
    context = (
        f"brand: {ctx.brand}; failure reason: {ctx.reason_code}; attempt: {ctx.attempt_no}; "
        f"language hint: {ctx.language_hint or 'unknown'}"
    )
    flat = "\n".join([SYSTEM, context, *(t for _, t in masked_history), masked_message.text])
    assert_clean(flat, ctx.known)
    return LLMInput(SYSTEM, context, masked_history, masked_message)
