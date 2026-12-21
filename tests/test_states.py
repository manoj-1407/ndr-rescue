import itertools
import random

import pytest

from app.states import (
    TERMINAL, TRANSITIONS, WRITE_IN_FLIGHT, IllegalTransition, State, apply_opt_out,
    can_transition, check_transition,
)

ALL = list(State)


def test_every_state_has_a_row_in_the_table():
    assert set(TRANSITIONS) == set(ALL)


@pytest.mark.parametrize("src,dst", list(itertools.product(ALL, ALL)))
def test_every_pair_is_allowed_only_if_listed(src, dst):
    if dst in TRANSITIONS[src]:
        assert check_transition(src, dst) is dst
    else:
        with pytest.raises(IllegalTransition):
            check_transition(src, dst)
        assert not can_transition(src, dst)


def test_terminal_states_have_no_way_out():
    assert TERMINAL == {State.RESOLVED, State.RTO_CONFIRMED, State.CLOSED, State.OPTED_OUT}
    for t in TERMINAL:
        assert all(not can_transition(t, other) for other in ALL)


def test_nothing_skips_confirmation_before_a_write():
    # the only way into write_pending is from confirming
    entries = [s for s in ALL if State.WRITE_PENDING in TRANSITIONS[s]]
    assert entries == [State.CONFIRMING, State.UNCERTAIN]  # uncertain -> write_pending is the same-key retry


def test_a_verified_outcome_is_only_reachable_after_a_write_or_by_a_human():
    for goal in (State.RESOLVED, State.RTO_CONFIRMED):
        sources = {s for s in ALL if goal in TRANSITIONS[s]}
        assert sources == {State.WRITE_PENDING, State.UNCERTAIN, State.ESCALATED}


def test_random_walks_never_leave_the_table():
    rng = random.Random(7)
    for _ in range(500):
        s = State.DETECTED
        for _ in range(30):
            options = list(TRANSITIONS[s])
            if not options:
                break
            nxt = rng.choice(options)
            assert check_transition(s, nxt) is nxt
            s = nxt


@pytest.mark.parametrize("state", [State.DETECTED, State.CONTACTED, State.REMINDED, State.COLLECTING, State.CONFIRMING])
def test_stop_before_a_write_moves_to_opted_out(state):
    assert apply_opt_out(state) == (State.OPTED_OUT, True)


@pytest.mark.parametrize("state", sorted(WRITE_IN_FLIGHT, key=lambda s: s.value))
def test_stop_during_an_in_flight_write_keeps_the_state_and_sets_the_flag(state):
    assert apply_opt_out(state) == (state, True)


@pytest.mark.parametrize("state", [State.ESCALATED, *sorted(TERMINAL, key=lambda s: s.value)])
def test_stop_never_forces_an_illegal_move(state):
    assert apply_opt_out(state) == (state, True)
