from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings

from core.test_utils import make_order, make_user, pay
from orders import services as order_services
from orders.models import OrderStatusHistory, RejectedTransition
from payments import services
from payments.gateway import GatewayUnavailable
from payments.models import Payment, Refund


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class PaymentTests(TestCase):
    def setUp(self):
        self.order = make_order(price="25.00", quantity=2)
        self.user = self.order.user

    def simulate(self, success, user=None):
        return services.simulate_payment(
            self.order,
            user=user or self.user,
            method=Payment.Method.SIMULATED_CARD,
            simulate_success=success,
        )

    def test_successful_payment_marks_order_paid(self):
        payment = self.simulate(True)
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)
        self.assertEqual(self.order.state, "PAID")
        self.assertEqual(payment.amount, self.order.total_amount)
        self.assertTrue(payment.is_simulated)
        self.assertEqual(payment.provider, "simulated")
        self.assertIsNotNone(payment.paid_at)
        self.assertTrue(payment.transaction_reference.startswith("SIMPAY-"))

    def test_failed_payment_leaves_order_unpaid_and_can_be_retried(self):
        payment = self.simulate(False)
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertTrue(payment.failure_reason)
        retry = self.simulate(True)
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PAID")
        self.assertNotEqual(retry.pk, payment.pk)

    def test_duplicate_callback_is_idempotent(self):
        payment = self.simulate(True)
        history_before = OrderStatusHistory.objects.count()
        again, applied = services.apply_payment_result(payment.transaction_reference, success=True)
        self.assertFalse(applied)
        self.assertEqual(again.status, Payment.Status.SUCCESSFUL)
        self.assertEqual(OrderStatusHistory.objects.count(), history_before)
        self.assertEqual(Payment.objects.count(), 1)

    def test_late_failure_callback_cannot_undo_a_successful_payment(self):
        payment = self.simulate(True)
        _, applied = services.apply_payment_result(
            payment.transaction_reference, success=False, failure_reason="x"
        )
        payment.refresh_from_db()
        self.assertFalse(applied)
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)

    def test_paying_twice_is_refused(self):
        self.simulate(True)
        with self.assertRaises(services.PaymentError):
            self.simulate(True)
        self.assertEqual(Payment.objects.count(), 1)

    def test_unknown_reference_is_refused(self):
        with self.assertRaises(services.PaymentError):
            services.apply_payment_result("SIMPAY-DOESNOTEXIST", success=True)

    def test_other_users_cannot_pay_for_the_order(self):
        with self.assertRaises(services.PaymentError):
            self.simulate(True, user=make_user())
        self.assertFalse(Payment.objects.exists())

    def test_cannot_pay_for_cancelled_order(self):
        order_services.cancel_order(self.order, actor=self.user)
        with self.assertRaises(services.PaymentError):
            self.simulate(True)

    def test_late_payment_on_cancelled_order_is_recorded_and_refund_opened(self):
        payment = services.start_payment(
            self.order, user=self.user, method=Payment.Method.SIMULATED_CARD
        )
        order_services.cancel_order(self.order, actor=self.user)  # pending payment stays pending
        applied_payment, applied = services.apply_payment_result(
            payment.transaction_reference, success=True
        )
        self.order.refresh_from_db()
        self.assertTrue(applied)
        self.assertEqual(applied_payment.status, Payment.Status.SUCCESSFUL)
        self.assertEqual(self.order.state, "CANCELLED")
        self.assertEqual(Refund.objects.get().status, Refund.Status.REQUESTED)
        self.assertEqual(RejectedTransition.objects.get().event, "payment")

    def test_database_allows_only_one_settled_payment_per_order(self):
        self.simulate(True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(
                order=self.order,
                amount=self.order.total_amount,
                method=Payment.Method.SIMULATED_CARD,
                status=Payment.Status.SUCCESSFUL,
            )

    @override_settings(PAYMENT_SIMULATION_ENABLED=False)
    def test_without_gateway_configuration_payment_is_unavailable(self):
        with self.assertRaises(GatewayUnavailable):
            self.simulate(True)
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertFalse(Payment.objects.exists())

    def test_invalid_method_is_refused(self):
        with self.assertRaises(services.PaymentError):
            services.start_payment(self.order, user=self.user, method="CARD_NUMBER_4111")


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class PaymentVerificationTests(TestCase):
    def test_order_state_never_becomes_paid_without_server_side_verification(self):
        order = make_order()
        # A pending payment record alone does not pay the order.
        services.start_payment(order, user=order.user, method=Payment.Method.SIMULATED_CARD)
        order.refresh_from_db()
        self.assertEqual(order.state, "PENDING_PAYMENT")
        pay(order)
        order.refresh_from_db()
        self.assertEqual(order.state, "PAID")
