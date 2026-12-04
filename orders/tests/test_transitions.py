from django.test import TestCase, override_settings

from core.test_utils import make_admin, make_order, make_product, make_user, pay
from orders import services
from orders.fsm import Event
from orders.models import Order, OrderStatusHistory, RejectedTransition
from payments.models import Payment, Refund


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class TransitionTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.order = make_order()

    def state(self):
        self.order.refresh_from_db()
        return self.order.state

    def test_full_happy_path_records_history(self):
        pay(self.order)
        self.assertEqual(self.state(), "PAID")
        services.transition_order(
            self.order, Event.CONFIRM, actor=self.admin, expected_state="PAID"
        )
        self.assertEqual(self.state(), "CONFIRMED")
        services.transition_order(
            self.order, Event.RECEIVE, actor=self.admin, expected_state="CONFIRMED"
        )
        self.assertEqual(self.state(), "DELIVERED")
        services.transition_order(
            self.order, Event.CONFIRM, actor=self.admin, expected_state="DELIVERED"
        )
        self.assertEqual(self.state(), "COMPLETED")

        trail = list(
            OrderStatusHistory.objects.filter(order=self.order).values_list(
                "from_state", "event", "to_state"
            )
        )
        self.assertEqual(
            trail,
            [
                ("CART", "order", "PENDING_PAYMENT"),
                ("PENDING_PAYMENT", "payment", "PAID"),
                ("PAID", "confirm", "CONFIRMED"),
                ("CONFIRMED", "receive", "DELIVERED"),
                ("DELIVERED", "confirm", "COMPLETED"),
            ],
        )

    def test_invalid_transition_is_rejected_logged_and_state_unchanged(self):
        # PENDING_PAYMENT --confirm--> is not an edge of the automaton.
        with self.assertLogs("orders.fsm", level="WARNING") as logs:
            with self.assertRaises(services.TransitionRejected):
                services.transition_order(self.order, Event.CONFIRM, actor=self.admin)
        self.assertIn("not allowed in state PENDING_PAYMENT", logs.output[0])
        self.assertEqual(self.state(), "PENDING_PAYMENT")
        rejected = RejectedTransition.objects.get()
        self.assertEqual(
            (rejected.order, rejected.from_state, rejected.event, rejected.actor),
            (self.order, "PENDING_PAYMENT", "confirm", self.admin),
        )

    def test_skipping_states_is_impossible(self):
        pay(self.order)
        with self.assertRaises(services.TransitionRejected):
            services.transition_order(
                self.order, Event.RECEIVE, actor=self.admin
            )  # PAID -x-> DELIVERED
        self.assertEqual(self.state(), "PAID")

    def test_stale_confirm_cannot_advance_a_second_step(self):
        pay(self.order)
        services.transition_order(
            self.order, Event.CONFIRM, actor=self.admin, expected_state="PAID"
        )
        # Double submit of "Confirm": order is CONFIRMED now, so it must not
        # be treated as the DELIVERED->COMPLETED "confirm".
        with self.assertRaises(services.TransitionRejected):
            services.transition_order(
                self.order, Event.CONFIRM, actor=self.admin, expected_state="PAID"
            )
        self.assertEqual(self.state(), "CONFIRMED")

    def test_customers_cannot_trigger_admin_transitions(self):
        pay(self.order)
        for actor in (self.order.user, make_user(), None):
            with self.subTest(actor=actor):
                with self.assertRaises(services.TransitionRejected):
                    services.transition_order(self.order, Event.CONFIRM, actor=actor)
        self.assertEqual(self.state(), "PAID")

    def test_staff_without_permission_is_refused(self):
        pay(self.order)
        staff_without_perms = make_user(is_staff=True)
        with self.assertRaises(services.TransitionRejected):
            services.transition_order(self.order, Event.CONFIRM, actor=staff_without_perms)

    def test_payment_refund_order_and_cancel_inputs_cannot_be_forced(self):
        for event in (Event.PAYMENT, Event.REFUND, Event.ORDER, Event.CANCEL, "bogus"):
            with self.subTest(event=event):
                with self.assertRaises(services.TransitionRejected):
                    services.transition_order(self.order, event, actor=self.admin)
        self.assertEqual(self.state(), "PENDING_PAYMENT")

    def test_final_states_accept_no_further_input(self):
        pay(self.order)
        for event, expected in (
            (Event.CONFIRM, "PAID"),
            (Event.RECEIVE, "CONFIRMED"),
            (Event.CONFIRM, "DELIVERED"),
        ):
            services.transition_order(self.order, event, actor=self.admin, expected_state=expected)
        self.assertEqual(self.state(), "COMPLETED")
        with self.assertRaises(services.TransitionRejected):
            services.cancel_order(self.order, actor=self.admin)
        with self.assertRaises(services.TransitionRejected):
            services.transition_order(self.order, Event.CONFIRM, actor=self.admin)
        self.assertEqual(self.state(), "COMPLETED")


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class GuardTests(TestCase):
    def test_apply_transition_payment_requires_verified_payment(self):
        order = make_order()
        with self.assertRaises(services.TransitionRejected) as ctx:
            from django.db import transaction

            with transaction.atomic():
                services.apply_transition(services.lock_order(order.pk), Event.PAYMENT)
        self.assertIn("No verified successful payment", ctx.exception.reason)
        order.refresh_from_db()
        self.assertEqual(order.state, "PENDING_PAYMENT")

    def test_unpaid_cancelled_order_can_never_be_marked_refunded(self):
        from django.db import transaction

        order = make_order()
        services.cancel_order(order, actor=order.user)
        with self.assertRaises(services.TransitionRejected):
            with transaction.atomic():
                services.apply_transition(services.lock_order(order.pk), Event.REFUND)
        order.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")
        self.assertFalse(Refund.objects.exists())


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class CancellationTests(TestCase):
    def setUp(self):
        self.admin = make_admin()

    def test_customer_cancels_unpaid_order_stock_restored_no_refund(self):
        product = make_product(stock=5)
        order = make_order(product=product, quantity=2)
        product.refresh_from_db()
        self.assertEqual(product.stock, 3)

        services.cancel_order(order, actor=order.user, reason="changed my mind")

        order.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")
        self.assertEqual(product.stock, 5)
        self.assertFalse(Refund.objects.exists())  # never paid => no refund
        self.assertEqual(
            OrderStatusHistory.objects.filter(order=order).last().note, "changed my mind"
        )

    def test_cancelling_paid_order_opens_a_refund_request(self):
        order = make_order(price="40.00")
        pay(order)
        services.cancel_order(order, actor=order.user)
        order.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")  # NOT refunded yet
        refund = Refund.objects.get()
        self.assertEqual(refund.status, Refund.Status.REQUESTED)
        self.assertEqual(refund.amount, order.total_amount)
        self.assertEqual(refund.requested_by, order.user)

    def test_customer_cannot_cancel_after_admin_confirmation(self):
        order = make_order()
        pay(order)
        services.transition_order(order, Event.CONFIRM, actor=self.admin, expected_state="PAID")
        with self.assertRaises(services.TransitionRejected):
            services.cancel_order(order, actor=order.user)
        order.refresh_from_db()
        self.assertEqual(order.state, "CONFIRMED")
        self.assertEqual(RejectedTransition.objects.count(), 1)

    def test_admin_may_cancel_confirmed_order(self):
        order = make_order()
        pay(order)
        services.transition_order(order, Event.CONFIRM, actor=self.admin, expected_state="PAID")
        services.cancel_order(order, actor=self.admin, reason="stock damaged")
        order.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")
        self.assertEqual(Refund.objects.get().status, Refund.Status.REQUESTED)

    def test_delivered_order_cannot_be_cancelled_by_anyone(self):
        order = make_order()
        pay(order)
        services.transition_order(order, Event.CONFIRM, actor=self.admin, expected_state="PAID")
        services.transition_order(
            order, Event.RECEIVE, actor=self.admin, expected_state="CONFIRMED"
        )
        for actor in (order.user, self.admin):
            with self.assertRaises(services.TransitionRejected):
                services.cancel_order(order, actor=actor)

    def test_other_customer_cannot_cancel(self):
        order = make_order()
        with self.assertRaises(services.TransitionRejected):
            services.cancel_order(order, actor=make_user())
        order.refresh_from_db()
        self.assertEqual(order.state, "PENDING_PAYMENT")

    def test_double_cancel_is_rejected_and_stock_restored_once(self):
        product = make_product(stock=5)
        order = make_order(product=product, quantity=2)
        services.cancel_order(order, actor=order.user)
        with self.assertRaises(services.TransitionRejected):
            services.cancel_order(order, actor=order.user)
        product.refresh_from_db()
        self.assertEqual(product.stock, 5)

    def test_expire_unpaid_orders(self):
        from datetime import timedelta

        from django.utils import timezone

        old, fresh, paid = make_order(), make_order(), make_order()
        pay(paid)
        Order.objects.filter(pk__in=[old.pk, paid.pk]).update(
            created_at=timezone.now() - timedelta(hours=100)
        )
        self.assertEqual(services.expire_unpaid_orders(ttl_hours=48), 1)
        for order, expected in ((old, "CANCELLED"), (fresh, "PENDING_PAYMENT"), (paid, "PAID")):
            order.refresh_from_db()
            self.assertEqual(order.state, expected)
        self.assertEqual(Payment.objects.filter(status="SUCCESSFUL").count(), 1)
