"""Finite State Machine for the order lifecycle.

This module is pure Python (no Django, no database) so the automaton can be
reasoned about and unit-tested in isolation. Persistence, locking, permission
checks and side effects live in ``orders.services``.

Formally a DFA  M = (Q, Sigma, delta, q0, F)  with

    Q     = {q0 CART, q1 PENDING_PAYMENT, q2 PAID, q3 CONFIRMED,
             q4 DELIVERED, q5 COMPLETED, q6 CANCELLED, q7 REFUNDED}
    Sigma = {order, payment, cancel, receive, confirm, refund}
    q0    = CART
    F     = {COMPLETED, REFUNDED}

``delta`` is *partial*: any (state, input) pair not in ``TRANSITIONS`` is
rejected (``InvalidTransition``) rather than ignored.
"""

from enum import StrEnum


class State(StrEnum):
    CART = "CART"  # q0 - not a database order, the shopping stage
    PENDING_PAYMENT = "PENDING_PAYMENT"  # q1
    PAID = "PAID"  # q2
    CONFIRMED = "CONFIRMED"  # q3
    DELIVERED = "DELIVERED"  # q4
    COMPLETED = "COMPLETED"  # q5 (final)
    CANCELLED = "CANCELLED"  # q6
    REFUNDED = "REFUNDED"  # q7 (final)

    @property
    def label(self):
        return self.value.replace("_", " ").capitalize()


class Event(StrEnum):
    """The input alphabet Sigma."""

    ORDER = "order"
    PAYMENT = "payment"
    CANCEL = "cancel"
    RECEIVE = "receive"
    CONFIRM = "confirm"
    REFUND = "refund"


# q-index of each state, for documentation / display.
STATE_INDEX = {state: f"q{i}" for i, state in enumerate(State)}

INITIAL_STATE = State.CART
FINAL_STATES = frozenset({State.COMPLETED, State.REFUNDED})

# delta: (state, input) -> next state.
#
# The brief fixes the nine transitions but not which input letter labels
# CONFIRMED->DELIVERED and DELIVERED->COMPLETED. Assignment used here:
#   receive : CONFIRMED -> DELIVERED   (goods received by the customer,
#                                       recorded by an administrator)
#   confirm : DELIVERED -> COMPLETED   (delivery confirmation closes the order)
# Changing the labels only requires editing this table.
TRANSITIONS = {
    (State.CART, Event.ORDER): State.PENDING_PAYMENT,
    (State.PENDING_PAYMENT, Event.PAYMENT): State.PAID,
    (State.PENDING_PAYMENT, Event.CANCEL): State.CANCELLED,
    (State.PAID, Event.CONFIRM): State.CONFIRMED,
    (State.PAID, Event.CANCEL): State.CANCELLED,
    (State.CONFIRMED, Event.RECEIVE): State.DELIVERED,
    (State.CONFIRMED, Event.CANCEL): State.CANCELLED,
    (State.DELIVERED, Event.CONFIRM): State.COMPLETED,
    (State.CANCELLED, Event.REFUND): State.REFUNDED,
}


class InvalidTransition(Exception):
    """The input is not accepted in the given state."""

    def __init__(self, state, event):
        self.state = state
        self.event = event
        super().__init__(f"Input '{event}' is not allowed in state {state}.")


def next_state(state, event):
    """Return delta(state, event) or raise ``InvalidTransition``."""
    try:
        state = State(state)
        event = Event(event)
    except ValueError:
        raise InvalidTransition(state, event) from None
    try:
        return TRANSITIONS[(state, event)]
    except KeyError:
        raise InvalidTransition(state, event) from None


def can_transition(state, event):
    try:
        next_state(state, event)
    except InvalidTransition:
        return False
    return True


def allowed_events(state):
    """Inputs accepted in ``state`` (empty for final states)."""
    state = State(state)
    return [event for (src, event) in TRANSITIONS if src == state]


def is_final(state):
    return State(state) in FINAL_STATES


def run(inputs, start=INITIAL_STATE):
    """Feed a word over Sigma to the automaton; return the resulting state.

    Convenience for tests and documentation, e.g.
    ``run(["order", "payment", "confirm", "receive", "confirm"]) == COMPLETED``.
    """
    state = State(start)
    for event in inputs:
        state = next_state(state, event)
    return state
