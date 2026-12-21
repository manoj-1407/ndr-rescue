"""case lifecycle. one table, one function that enforces it.

consent is not a lifecycle state. `opted_out` is a flag on the case that blocks every outbound
message from the moment the customer says stop. it is also a terminal state when no write is in
flight. if a tms write is in flight (write_pending / uncertain) the lifecycle keeps going until the
write is verified, because the customer already confirmed it and the courier may already have it.
"""
from __future__ import annotations

from enum import Enum


class State(str, Enum):
    DETECTED = "detected"            # ndr ingested, nothing sent yet
    CONTACTED = "contacted"          # first message sent
    REMINDED = "reminded"            # the one reminder sent
    COLLECTING = "collecting"        # customer replied, we are gathering slot / address / choice
    CONFIRMING = "confirming"        # we restated the action and wait for yes
    WRITE_PENDING = "write_pending"  # intent persisted, tms write in progress
    UNCERTAIN = "uncertain"          # write outcome unknown, reconcile by reading the tms back
    RESOLVED = "resolved"            # tms read-back confirmed a reattempt / address / prepaid change
    RTO_CONFIRMED = "rto_confirmed"  # tms read-back confirmed return to origin
    ESCALATED = "escalated"          # a human owns it
    CLOSED = "closed"                # customer ended it (abuse) or ops closed it, no write-back
    OPTED_OUT = "opted_out"          # customer said stop


S = State

TRANSITIONS: dict[State, frozenset[State]] = {
    S.DETECTED: frozenset({S.CONTACTED, S.ESCALATED, S.OPTED_OUT}),
    S.CONTACTED: frozenset({S.COLLECTING, S.REMINDED, S.OPTED_OUT, S.CLOSED, S.ESCALATED}),
    S.REMINDED: frozenset({S.COLLECTING, S.ESCALATED, S.OPTED_OUT, S.CLOSED}),
    S.COLLECTING: frozenset({S.CONFIRMING, S.OPTED_OUT, S.CLOSED, S.ESCALATED}),
    S.CONFIRMING: frozenset({S.WRITE_PENDING, S.COLLECTING, S.OPTED_OUT, S.CLOSED, S.ESCALATED}),
    # a rejected write (e.g. unserviceable pincode) goes back to collecting. confirming is only for a
    # changed request while the intent is still unsent. no opted_out edge here, see module docstring.
    S.WRITE_PENDING: frozenset({S.RESOLVED, S.RTO_CONFIRMED, S.UNCERTAIN, S.COLLECTING, S.CONFIRMING, S.ESCALATED}),
    S.UNCERTAIN: frozenset({S.RESOLVED, S.RTO_CONFIRMED, S.WRITE_PENDING, S.ESCALATED}),
    S.ESCALATED: frozenset({S.RESOLVED, S.RTO_CONFIRMED, S.CLOSED}),
    S.RESOLVED: frozenset(),
    S.RTO_CONFIRMED: frozenset(),
    S.CLOSED: frozenset(),
    S.OPTED_OUT: frozenset(),
}

TERMINAL = frozenset(s for s, nxt in TRANSITIONS.items() if not nxt)
# states in which a tms write may already have reached the courier
WRITE_IN_FLIGHT = frozenset({S.WRITE_PENDING, S.UNCERTAIN})
# states where the customer can still be messaged (before opt-out is considered)
OUTBOUND_ALLOWED = frozenset({S.DETECTED, S.CONTACTED, S.REMINDED, S.COLLECTING, S.CONFIRMING})


class IllegalTransition(Exception):
    def __init__(self, src: State, dst: State):
        super().__init__(f"{src.value} -> {dst.value} is not allowed")
        self.src, self.dst = src, dst


def can_transition(src: State, dst: State) -> bool:
    return dst in TRANSITIONS[src]


def check_transition(src: State, dst: State) -> State:
    if not can_transition(src, dst):
        raise IllegalTransition(src, dst)
    return dst


def apply_opt_out(state: State) -> tuple[State, bool]:
    """returns (new_state, opted_out_flag). the flag is always true. the state only moves to
    opted_out when no write is in flight, no human owns the case, and it is not already finished."""
    if state in TERMINAL or state in WRITE_IN_FLIGHT or state is S.ESCALATED:
        return state, True  # a human owns an escalated case; they see the flag and stop messaging
    return check_transition(state, S.OPTED_OUT), True
