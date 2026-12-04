from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from cart.models import CartItem
from core.test_utils import make_product, make_user, put_in_cart


class CartTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.product = make_product(price="12.50", stock=5)

    def add(self, product=None, quantity="1", **extra):
        product = product or self.product
        return self.client.post(
            reverse("cart:add", args=[product.pk]), {"quantity": quantity}, **extra
        )

    def quantity(self):
        item = CartItem.objects.filter(cart__user=self.user, product=self.product).first()
        return item.quantity if item else 0

    def test_login_required(self):
        anon = Client()
        for url in (reverse("cart:detail"), reverse("cart:add", args=[self.product.pk])):
            response = anon.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_add_accumulates_quantity(self):
        self.add(quantity="2")
        self.add(quantity="1")
        self.assertEqual(self.quantity(), 3)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_cannot_add_more_than_stock_even_in_several_steps(self):
        self.add(quantity="4")
        response = self.add(quantity="2", follow=True)
        self.assertContains(response, "Only 5 of")
        self.assertEqual(self.quantity(), 4)

    def test_invalid_quantities_are_rejected(self):
        for value in ("0", "-1", "abc", "", "1.5", "100000"):
            with self.subTest(value=value):
                self.add(quantity=value)
                self.assertEqual(self.quantity(), 0)

    def test_cannot_add_inactive_or_out_of_stock_products(self):
        inactive = make_product(is_active=False)
        empty = make_product(stock=0)
        self.add(inactive)
        self.add(empty)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_add_requires_post(self):
        self.assertEqual(
            self.client.get(reverse("cart:add", args=[self.product.pk])).status_code, 405
        )

    def test_add_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(reverse("cart:add", args=[self.product.pk]), {"quantity": "1"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_update_quantity_within_stock(self):
        item = put_in_cart(self.user, self.product, 1)
        self.client.post(reverse("cart:update", args=[item.pk]), {"quantity": "5"})
        item.refresh_from_db()
        self.assertEqual(item.quantity, 5)

    def test_update_beyond_stock_or_below_one_is_rejected(self):
        item = put_in_cart(self.user, self.product, 2)
        for value in ("6", "0", "-3", "x"):
            with self.subTest(value=value):
                self.client.post(reverse("cart:update", args=[item.pk]), {"quantity": value})
                item.refresh_from_db()
                self.assertEqual(item.quantity, 2)

    def test_remove_item(self):
        item = put_in_cart(self.user, self.product, 2)
        self.client.post(reverse("cart:remove", args=[item.pk]))
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())

    def test_cannot_touch_another_users_cart_item(self):
        other = make_user()
        item = put_in_cart(other, self.product, 2)
        self.client.post(reverse("cart:update", args=[item.pk]), {"quantity": "1"})
        self.client.post(reverse("cart:remove", args=[item.pk]))
        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)

    def test_cart_page_shows_prices_subtotals_and_total(self):
        other = make_product(price="3.25", stock=10, name="Other thing")
        put_in_cart(self.user, self.product, 2)
        put_in_cart(self.user, other, 4)
        response = self.client.get(reverse("cart:detail"))
        self.assertEqual(response.context["total"], Decimal("38.00"))
        self.assertContains(response, "25 AFN")  # 2 x 12.50
        self.assertContains(response, "13 AFN")  # 4 x 3.25
        self.assertContains(response, "38 AFN")

    def test_cart_flags_items_that_became_unavailable(self):
        put_in_cart(self.user, self.product, 5)
        self.product.stock = 2
        self.product.save()
        response = self.client.get(reverse("cart:detail"))
        self.assertTrue(response.context["has_problems"])
        self.assertContains(response, "Only 2 left in stock.")
        self.assertNotContains(response, reverse("orders:checkout"))

    def test_add_redirect_ignores_external_next(self):
        response = self.client.post(
            reverse("cart:add", args=[self.product.pk]),
            {"quantity": "1", "next": "https://evil.example/"},
        )
        self.assertRedirects(response, reverse("cart:detail"), fetch_redirect_response=False)

    def test_cart_count_in_context(self):
        put_in_cart(self.user, self.product, 3)
        response = self.client.get(reverse("products:home"))
        self.assertEqual(response.context["cart_count"], 3)
