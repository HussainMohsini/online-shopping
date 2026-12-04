from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.test_utils import make_order, make_user
from payments.models import Payment


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class PayViewTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.order = make_order(self.user, price="15.00")
        self.url = reverse("payments:pay", args=[self.order.number])

    def post(self, outcome="success", method="SIMULATED_CARD", **extra):
        return self.client.post(self.url, {"method": method, "outcome": outcome}, **extra)

    def test_page_is_clearly_labelled_as_simulation_and_collects_no_card_data(self):
        response = self.client.get(self.url)
        self.assertContains(response, "SIMULATED PAYMENT")
        self.assertContains(response, "no card details are collected")
        for forbidden in ("card_number", "cvv", "cvc", "expiry"):
            self.assertNotContains(response, forbidden)

    def test_successful_simulated_payment(self):
        response = self.post("success", follow=True)
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PAID")
        self.assertContains(response, "Simulated payment verified")
        self.assertEqual(Payment.objects.get().is_simulated, True)

    def test_failed_simulated_payment_keeps_order_pending(self):
        response = self.post("failure")
        self.assertContains(response, "simulated payment failed")
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertEqual(Payment.objects.get().status, Payment.Status.FAILED)

    def test_invalid_outcome_or_method_is_rejected(self):
        self.post("hacked")
        self.post("success", method="BITCOIN")
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertFalse(Payment.objects.exists())

    def test_cannot_pay_twice(self):
        self.post("success")
        response = self.client.get(self.url, follow=True)
        self.assertContains(response, "not awaiting payment")
        self.post("success")
        self.assertEqual(Payment.objects.count(), 1)

    @override_settings(PAYMENT_SIMULATION_ENABLED=False)
    def test_payment_cannot_be_forged_when_simulation_is_disabled(self):
        # Production-like config without a real gateway: a browser-submitted
        # "success" must never mark an order paid.
        response = self.post("success")
        self.assertContains(response, "not available")
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertFalse(Payment.objects.exists())

    def test_pay_requires_csrf_and_login(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(
            client.post(self.url, {"method": "SIMULATED_CARD", "outcome": "success"}).status_code,
            403,
        )
        self.assertIn(reverse("accounts:login"), Client().get(self.url)["Location"])
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
