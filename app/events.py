"""what is allowed into the immutable event log. every kind has a model, unknown kinds and unknown
fields are rejected, and no field is free text: values are ids, enums, counts or short codes that
cannot hold a phone number, an address, a pincode or a sentence. raw customer words live only in
`messages`, which can be purged.

a rejected payload raises `InvalidEvent` that names the kind and the offending field paths, never
the values, so a bad write cannot leak what it was trying to store into logs or tracebacks.
"""
from __future__ import annotations

import uuid
from typing import Annotated, Literal

import re

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .states import State

# letters, digits, underscore and hyphen, starts with a letter, and never five digits in a row
# (the length of the shortest pincode). no spaces, so no sentences.
def _no_long_digit_run(v: str) -> str:
    if re.search(r"\d{5}", v):
        raise ValueError("digit run")
    return v


Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"), AfterValidator(_no_long_digit_run)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
IntentKind = Literal["reschedule", "address_update", "prepaid", "rto"]


class InvalidEvent(ValueError):
    def __init__(self, kind: str, problems: list[str]):
        self.kind, self.problems = kind, problems
        super().__init__(f"invalid event payload for {kind!r}: " + ", ".join(problems))


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, strict=False)


class CaseCreated(_M):
    reason_code: Code


class StateChange(_M):
    from_: State = Field(alias="from")
    to: State
    reason: Code | None = None


class IntentCreated(_M):
    intent_id: uuid.UUID
    kind: IntentKind
    supersedes: uuid.UUID | None = None


class IntentSuperseded(_M):
    intent_id: uuid.UUID


class IntentSettled(_M):
    """sent, unknown, confirmed, failed. evidence is the shape of what happened, never the body."""
    intent_id: uuid.UUID
    status_code: int | None = Field(default=None, ge=100, le=599)
    readback: Literal["present", "absent", "inconclusive"] | None = None
    request_hash: Sha256 | None = None
    tms_ref: Code | None = None
    error_code: Code | None = None
    operator_id: int | None = Field(default=None, ge=1)    # who decided, for outcomes settled by hand


class IntentReadback(_M):
    intent_id: uuid.UUID
    readback: Literal["present", "absent", "inconclusive"]
    reconcile_attempts: int = Field(ge=0)


class OptOut(_M):
    state_before: State
    state_after: State
    # what stop did to messages, in the same transaction
    cancelled: int = Field(default=0, ge=0)        # queued sends that will never start
    withheld: int = Field(default=0, ge=0)         # accepted but unreleased, now never shown
    dispatching: int = Field(default=0, ge=0)      # already handed to a channel, cannot be recalled


class ReleaseRecorded(_M):
    released: list[int] = []
    withheld: list[int] = []


class Outbound(_M):
    reply_key: Code


class MessageReceived(_M):
    message_id: int
    seq: int
    language: Code | None = None


class MessageSent(_M):
    message_id: int
    seq: int
    reply_key: Code | None = None


class InterpretationRecorded(_M):
    message_id: int
    intent: Code
    confidence: float = Field(ge=0, le=1)
    language: Code | None = None
    fields_present: list[Code] = []


class DecisionRecorded(_M):
    message_id: int | None = None
    rule: Code
    action: Code
    to_state: State | None = None


class JobDead(_M):
    job_id: uuid.UUID
    job_kind: Code
    error_code: Code
    attempts: int = Field(ge=0)


class PiiPurged(_M):
    messages: int = Field(ge=0)
    contacts: int = Field(ge=0)
    intents: int = Field(ge=0)
    proposal_cleared: bool


KINDS: dict[str, type[_M]] = {
    "case_created": CaseCreated,
    "state_change": StateChange,
    "intent_created": IntentCreated,
    "intent_superseded": IntentSuperseded,
    "intent_sent": IntentSettled,
    "intent_unknown": IntentSettled,
    "intent_confirmed": IntentSettled,
    "intent_failed": IntentSettled,
    "intent_needs_review": IntentSettled,
    "intent_write_acked": IntentSettled,
    "intent_readback": IntentReadback,
    "opt_out": OptOut,
    "outbound": Outbound,
    "message_received": MessageReceived,
    "message_sent": MessageSent,
    "interpretation": InterpretationRecorded,
    "decision": DecisionRecorded,
    "pii_purged": PiiPurged,
    "job_dead": JobDead,
    "release": ReleaseRecorded,
}


def validate(kind: str, data: dict | None) -> dict:
    model = KINDS.get(kind)
    if model is None:
        raise InvalidEvent(kind, ["unknown_kind"])
    try:
        return model.model_validate(data or {}).model_dump(mode="json", by_alias=True)
    except ValidationError as e:
        # loc and error type only: e.errors() also carries the rejected input
        raise InvalidEvent(kind, [".".join(str(p) for p in err["loc"]) + ":" + err["type"] for err in e.errors()]) from None
