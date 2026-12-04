"""Pure unit tests for the automaton (no database)."""

import itertools

from django.test import SimpleTestCase

from orders import fsm
from orders.fsm import Event, InvalidTransition, State

EXPECTED = {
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


class FsmDefinitionTests(SimpleTestCase):
    def test_alphabet_and_states_match_specification(self):
        self.assertEqual(
            {e.value for e in Event},
            {"order", "payment", "cancel", "receive", "confirm", "refund"},
        )
        self.assertEqual(len(State), 8)
        self.assertEqual(fsm.STATE_INDEX[State.CART], "q0")
        self.assertEqual(fsm.STATE_INDEX[State.REFUNDED], "q7")
        self.assertEqual(fsm.INITIAL_STATE, State.CART)
        self.assertEqual(fsm.FINAL_STATES, {State.COMPLETED, State.REFUNDED})

    def test_transition_table_is_exactly_the_nine_required_edges(self):
        self.assertEqual(fsm.TRANSITIONS, EXPECTED)

    def test_every_valid_transition_is_accepted(self):
        for (state, event), target in EXPECTED.items():
            with self.subTest(state=state, event=event):
                self.assertEqual(fsm.next_state(state, event), target)

    def test_every_other_pair_is_rejected(self):
        for state, event in itertools.product(State, Event):
            if (state, event) in EXPECTED:
                continue
            with self.subTest(state=state, event=event):
                with self.assertRaises(InvalidTransition):
                    fsm.next_state(state, event)
                self.assertFalse(fsm.can_transition(state, event))

    def test_final_states_accept_nothing(self):
        for state in fsm.FINAL_STATES:
            self.assertEqual(fsm.allowed_events(state), [])
            self.assertTrue(fsm.is_final(state))

    def test_unknown_inputs_are_rejected(self):
        with self.assertRaises(InvalidTransition):
            fsm.next_state(State.PAID, "teleport")
        with self.assertRaises(InvalidTransition):
            fsm.next_state("NOT_A_STATE", Event.ORDER)

    def test_accepted_words(self):
        self.assertEqual(
            fsm.run(["order", "payment", "confirm", "receive", "confirm"]),
            State.COMPLETED,
        )
        self.assertEqual(fsm.run(["order", "cancel"]), State.CANCELLED)
        self.assertEqual(fsm.run(["order", "payment", "cancel", "refund"]), State.REFUNDED)

    def test_unpaid_cancelled_order_cannot_reach_refunded_via_payment_path(self):
        # order, cancel, refund is accepted by the bare automaton; the
        # "never paid => never refunded" rule is enforced by the refund guard
        # (see test_transitions.GuardTests).
        self.assertEqual(fsm.run(["order", "cancel", "refund"]), State.REFUNDED)
