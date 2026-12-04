from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings

from core.test_utils import make_admin, make_order, make_user, pay
from orders import services as order_services
from payments import services
from payments.models import Payment, Refund


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class RefundTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.order = make_order(price="30.00")
        pay(self.order)
        order_services.cancel_order(self.order, actor=self.order.user, reason="no longer needed")
        self.refund = Refund.objects.get()

    def reload(self):
        self.order.refresh_from_db()
        self.refund.refresh_from_db()
        self.refund.payment.refresh_from_db()

    def test_full_refund_flow_ends_in_refunded(self):
        self.assertEqual(self.refund.status, Refund.Status.REQUESTED)
        services.start_refund_processing(self.refund, actor=self.admin)
        self.reload()
        self.assertEqual(self.refund.status, Refund.Status.PROCESSING)
        self.assertEqual(self.order.state, "CANCELLED")  # not refunded yet

        services.complete_refund(self.refund, actor=self.admin, simulate_success=True)
        self.reload()
        self.assertEqual(self.refund.status, Refund.Status.SUCCESSFUL)
        self.assertEqual(self.order.state, "REFUNDED")
        self.assertEqual(self.refund.payment.status, Payment.Status.REFUNDED)
        self.assertTrue(self.refund.transaction_reference.startswith("SIMREF-"))
        self.assertIsNotNone(self.refund.completed_at)

    def test_failed_refund_does_not_mark_order_refunded_and_can_be_retried(self):
        services.start_refund_processing(self.refund, actor=self.admin)
        services.complete_refund(self.refund, actor=self.admin, simulate_success=False)
        self.reload()
        self.assertEqual(self.refund.status, Refund.Status.FAILED)
        self.assertTrue(self.refund.failure_reason)
        self.assertEqual(self.order.state, "CANCELLED")
        self.assertEqual(self.refund.payment.status, Payment.Status.SUCCESSFUL)

        new_refund = services.retry_refund(self.refund, actor=self.admin)
        self.assertEqual(new_refund.status, Refund.Status.REQUESTED)
        services.start_refund_processing(new_refund, actor=self.admin)
        services.complete_refund(new_refund, actor=self.admin, simulate_success=True)
        self.reload()
        self.assertEqual(self.order.state, "REFUNDED")

    def test_refund_cannot_be_applied_twice(self):
        services.start_refund_processing(self.refund, actor=self.admin)
        services.complete_refund(self.refund, actor=self.admin, simulate_success=True)
        with self.assertRaises(services.RefundError):
            services.complete_refund(self.refund, actor=self.admin, simulate_success=True)
        with self.assertRaises(services.RefundError):
            services.start_refund_processing(self.refund, actor=self.admin)
        self.assertEqual(Refund.objects.filter(status=Refund.Status.SUCCESSFUL).count(), 1)

    def test_cannot_complete_a_refund_that_was_not_started(self):
        with self.assertRaises(services.RefundError):
            services.complete_refund(self.refund, actor=self.admin, simulate_success=True)
        self.reload()
        self.assertEqual(self.order.state, "CANCELLED")

    def test_customers_and_unprivileged_staff_cannot_process_refunds(self):
        for actor in (self.order.user, make_user(is_staff=True), None):
            with self.subTest(actor=actor):
                with self.assertRaises(services.RefundError):
                    services.start_refund_processing(self.refund, actor=actor)
        self.reload()
        self.assertEqual(self.refund.status, Refund.Status.REQUESTED)

    def test_only_one_active_refund_per_payment_at_database_level(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Refund.objects.create(
                order=self.order, payment=self.refund.payment, amount=self.refund.amount
            )

    def test_customer_cannot_request_a_second_refund_while_one_is_active(self):
        with self.assertRaises(services.RefundError):
            services.request_refund(self.order, user=self.order.user, reason="again")

    def test_customer_can_re_request_after_failure(self):
        services.start_refund_processing(self.refund, actor=self.admin)
        services.complete_refund(self.refund, actor=self.admin, simulate_success=False)
        new_refund = services.request_refund(
            self.order, user=self.order.user, reason="please retry"
        )
        self.assertEqual(new_refund.status, Refund.Status.REQUESTED)
        self.assertEqual(new_refund.requested_by, self.order.user)

    def test_other_customers_cannot_request_refunds_for_my_order(self):
        services.start_refund_processing(self.refund, actor=self.admin)
        services.complete_refund(self.refund, actor=self.admin, simulate_success=False)
        with self.assertRaises(services.RefundError):
            services.request_refund(self.order, user=make_user(), reason="not mine")


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class RefundEligibilityTests(TestCase):
    def test_unpaid_cancelled_order_is_not_refundable(self):
        order = make_order()
        order_services.cancel_order(order, actor=order.user)
        with self.assertRaises(services.RefundError):
            services.request_refund(order, user=order.user, reason="x")
        self.assertFalse(Refund.objects.exists())
        order.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")  # never REFUNDED

    def test_refund_cannot_be_requested_for_active_order(self):
        order = make_order()
        pay(order)
        with self.assertRaises(services.RefundError):
            services.request_refund(order, user=order.user, reason="x")
