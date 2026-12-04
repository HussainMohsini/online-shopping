from decimal import Decimal

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.test_utils import (
    ADDRESS,
    make_admin,
    make_order,
    make_product,
    make_user,
    pay,
    put_in_cart,
)
from orders import services
from orders.models import Order, RejectedTransition
from payments.models import Refund


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class CheckoutViewTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.product = make_product(price="19.99", stock=4)

    def test_requires_login(self):
        response = Client().get(reverse("orders:checkout"))
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_empty_cart_redirects_to_cart(self):
        self.assertRedirects(self.client.get(reverse("orders:checkout")), reverse("cart:detail"))

    def test_successful_checkout_creates_order_and_redirects_to_it(self):
        put_in_cart(self.user, self.product, 2)
        response = self.client.post(reverse("orders:checkout"), ADDRESS)
        order = Order.objects.get()
        self.assertRedirects(response, reverse("orders:detail", args=[order.number]))
        self.assertEqual(order.total_amount, Decimal("39.98"))
        self.assertEqual(order.user, self.user)
        self.assertEqual(order.state, "PENDING_PAYMENT")

    def test_client_cannot_inject_totals_state_or_owner(self):
        put_in_cart(self.user, self.product, 1)
        other = make_user()
        self.client.post(
            reverse("orders:checkout"),
            {
                **ADDRESS,
                "total_amount": "0.01",
                "state": "COMPLETED",
                "user": other.pk,
                "unit_price": "0",
            },
        )
        order = Order.objects.get()
        self.assertEqual(order.total_amount, Decimal("19.99"))
        self.assertEqual(order.state, "PENDING_PAYMENT")
        self.assertEqual(order.user, self.user)

    def test_invalid_delivery_details_create_no_order(self):
        put_in_cart(self.user, self.product, 1)
        response = self.client.post(
            reverse("orders:checkout"),
            {**ADDRESS, "recipient_name": "", "phone": "abc", "city": ""},
        )
        self.assertEqual(response.status_code, 200)
        for field in ("recipient_name", "phone", "city"):
            self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Order.objects.count(), 0)

    def test_stock_problem_shows_message_and_keeps_cart(self):
        put_in_cart(self.user, self.product, 4)
        self.product.stock = 1
        self.product.save()
        response = self.client.post(reverse("orders:checkout"), ADDRESS, follow=True)
        self.assertContains(response, "only 1 left")
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_requires_csrf_token(self):
        put_in_cart(self.user, self.product, 1)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse("orders:checkout"), ADDRESS).status_code, 403)
        self.assertEqual(Order.objects.count(), 0)

    def test_double_submit_cannot_create_two_orders_from_one_cart(self):
        put_in_cart(self.user, self.product, 1)
        self.client.post(reverse("orders:checkout"), ADDRESS)
        self.client.post(reverse("orders:checkout"), ADDRESS)
        self.assertEqual(Order.objects.count(), 1)


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class OrderAccessControlTests(TestCase):
    """Customers must only ever see and act on their own orders."""

    def setUp(self):
        self.alice, self.mallory = make_user("alice"), make_user("mallory")
        self.order = make_order(self.alice)
        self.client.force_login(self.mallory)

    def test_order_list_shows_only_own_orders(self):
        mine = make_order(self.mallory)
        response = self.client.get(reverse("orders:list"))
        self.assertEqual([o.pk for o in response.context["page"].object_list], [mine.pk])
        self.assertNotContains(response, self.order.number)

    def test_other_customers_order_is_404_on_every_order_url(self):
        for name in ("orders:detail", "orders:cancel", "orders:refund", "payments:pay"):
            with self.subTest(url=name):
                response = self.client.get(reverse(name, args=[self.order.number]))
                self.assertEqual(response.status_code, 404)

    def test_other_customer_cannot_cancel_pay_or_request_refund_via_post(self):
        self.client.post(reverse("orders:cancel", args=[self.order.number]), {"reason": "x"})
        self.client.post(
            reverse("payments:pay", args=[self.order.number]),
            {"method": "SIMULATED_CARD", "outcome": "success"},
        )
        self.client.post(reverse("orders:refund", args=[self.order.number]), {"reason": "x"})
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "PENDING_PAYMENT")
        self.assertFalse(self.order.payments.exists())
        self.assertFalse(Refund.objects.exists())

    def test_anonymous_users_are_redirected_to_login(self):
        anon = Client()
        for name in ("orders:list", "orders:detail", "orders:cancel", "orders:refund"):
            args = [] if name == "orders:list" else [self.order.number]
            response = anon.get(reverse(name, args=args))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_order_number_is_unguessable_not_sequential(self):
        self.assertRegex(self.order.number, r"^ORD-\d{8}-[A-Z2-9]{8}$")


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class CustomerOrderFlowTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)

    def test_detail_shows_items_history_and_actions(self):
        order = make_order(self.user, price="8.00", quantity=3)
        response = self.client.get(reverse("orders:detail", args=[order.number]))
        self.assertContains(response, order.number)
        self.assertContains(response, "24 AFN")
        self.assertContains(response, "Pay now")
        self.assertContains(response, "Cancel order")
        self.assertNotContains(response, "Request refund")

    def test_state_cannot_be_modified_directly_by_customer(self):
        order = make_order(self.user)
        for url, data in (
            (reverse("orders:detail", args=[order.number]), {"state": "COMPLETED"}),
            (reverse("orders:cancel", args=[order.number]), {"state": "COMPLETED", "reason": ""}),
            (reverse("orders:checkout"), {"state": "PAID"}),
        ):
            self.client.post(url, data)
        order.refresh_from_db()
        self.assertNotEqual(order.state, "COMPLETED")
        self.assertNotEqual(order.state, "PAID")

    def test_customer_cancels_unpaid_order(self):
        order = make_order(self.user)
        response = self.client.post(
            reverse("orders:cancel", args=[order.number]), {"reason": "oops"}, follow=True
        )
        self.assertContains(response, "has been cancelled")
        order.refresh_from_db()
        self.assertEqual(order.state, "CANCELLED")

    def test_cancel_page_for_non_cancellable_order_redirects_with_error(self):
        order = make_order(self.user)
        pay(order)
        admin = make_admin()
        services.transition_order(order, "confirm", actor=admin, expected_state="PAID")
        response = self.client.get(reverse("orders:cancel", args=[order.number]), follow=True)
        self.assertContains(response, "can no longer be cancelled")
        post = self.client.post(
            reverse("orders:cancel", args=[order.number]), {"reason": ""}, follow=True
        )
        self.assertContains(post, "can no longer be cancelled")
        order.refresh_from_db()
        self.assertEqual(order.state, "CONFIRMED")
        self.assertEqual(RejectedTransition.objects.filter(actor=self.user).count(), 1)

    def test_cancel_requires_csrf_token(self):
        order = make_order(self.user)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(
            client.post(reverse("orders:cancel", args=[order.number]), {}).status_code, 403
        )
        order.refresh_from_db()
        self.assertEqual(order.state, "PENDING_PAYMENT")

    def test_refund_request_page_flow(self):
        order = make_order(self.user)
        pay(order)
        # Not cancelled yet: not eligible.
        page = self.client.get(reverse("orders:refund", args=[order.number]))
        self.assertContains(page, "cannot be requested")

        services.cancel_order(order, actor=self.user)
        refund = Refund.objects.get()
        refund.status = Refund.Status.FAILED  # simulate a failed first attempt
        refund.save()

        page = self.client.get(reverse("orders:refund", args=[order.number]))
        self.assertContains(page, "Submit request")
        response = self.client.post(
            reverse("orders:refund", args=[order.number]), {"reason": "please retry"}, follow=True
        )
        self.assertContains(response, "refund request has been submitted")
        self.assertEqual(Refund.objects.filter(status=Refund.Status.REQUESTED).count(), 1)

    def test_empty_refund_form_shows_validation_error(self):
        order = make_order(self.user)
        pay(order)
        services.cancel_order(order, actor=self.user)
        Refund.objects.update(status=Refund.Status.FAILED)
        response = self.client.post(reverse("orders:refund", args=[order.number]), {})
        self.assertEqual(response.status_code, 200)
        self.assertIn("reason", response.context["form"].errors)

    def test_refund_request_for_unpaid_order_is_refused(self):
        order = make_order(self.user)
        services.cancel_order(order, actor=self.user)
        response = self.client.post(
            reverse("orders:refund", args=[order.number]), {"reason": "x"}, follow=True
        )
        self.assertContains(response, "never paid")
        self.assertFalse(Refund.objects.exists())

    def test_paid_order_detail_shows_simulated_label(self):
        order = make_order(self.user)
        pay(order)
        response = self.client.get(reverse("orders:detail", args=[order.number]))
        self.assertContains(response, "SIMULATED - not a real transaction")
