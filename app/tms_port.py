"""what the application needs from a tms, written before the real tms docs are read. this is our
side of the contract, not a description of their api: an adapter will have to map the real
endpoints onto it, and where the real api cannot honour a rule here, that is a finding to report.

write():
  ACCEPTED   the tms said it took the write. never proof the change is in place.
  REJECTED   a definitive refusal that cannot have changed anything (validation, unserviceable pincode).
  UNKNOWN    anything else: timeout, dropped connection, 5xx, 429, a body we cannot parse. a lost
             response is not a failed write, so none of these may be reported as REJECTED.
read_back():
  PRESENT       the change is visible in the tms
  ABSENT        the tms answered and the change is not there (may be stale or expired)
  INCONCLUSIVE  the read itself failed or the tms cannot say
writes carry the intent id as the idempotency key, and the same key on every attempt.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol


class WriteOutcome(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class Verdict(str, Enum):
    PRESENT = "present"
    ABSENT = "absent"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class IntentRequest:
    tenant_id: int
    intent_id: uuid.UUID
    kind: str
    awb: str
    payload: dict = field(repr=False)     # may hold an address: never printed, never logged

    @property
    def idempotency_key(self) -> str:
        return str(self.intent_id)


@dataclass(frozen=True)
class WriteResult:
    outcome: WriteOutcome
    status_code: int | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class ReadResult:
    verdict: Verdict
    error_code: str | None = None


@dataclass(frozen=True)
class NdrCase:
    """what we need to know about a failed delivery to talk to the customer. these are the fields the
    application wants, not the tms schema: the adapter fills them from whatever the tms really returns."""
    awb: str
    attempt_no: int
    reason_code: str
    payment_mode: str
    brand: str | None = None
    preferred_language: str | None = None
    customer_name: str | None = field(default=None, repr=False)
    phone: str | None = field(default=None, repr=False)
    line1: str | None = field(default=None, repr=False)
    city: str | None = field(default=None, repr=False)
    pincode: str | None = field(default=None, repr=False)


class TmsUnavailable(Exception):
    """the tms could not be asked right now (timeout, 5xx, throttled). says nothing about the awb."""


class TmsPort(Protocol):
    def write(self, request: IntentRequest) -> WriteResult: ...
    def read_back(self, request: IntentRequest) -> ReadResult: ...
    def get_ndr_case(self, awb: str) -> NdrCase | None:
        """the current failed attempt for an awb, None if the tms has no such shipment or no open failure.
        raises TmsUnavailable when it could not be asked."""
    def check_pincode(self, pincode: str) -> bool | None:
        """True serviceable, False not serviceable, None if the tms could not say."""


class TmsNotConfigured(Exception):
    """no adapter for the real tms exists yet (the official spec has not been supplied)."""
