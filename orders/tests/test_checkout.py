import threading
from decimal import Decimal
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, TransactionTestCase

from cart.models import CartItem
from core.test_utils import ADDRESS, make_product, make_user, put_in_cart
from orders import services
from orders.models import Order, OrderStatusHistory


class CheckoutTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def test_checkout_creates_order_items_history_and_empties_cart(self):
        p1 = make_product(price="12.50", stock=5, name="Lamp")
        p2 = make_product(price="3.00", stock=9, name="Bulb")
        put_in_cart(self.user, p1, 2)
        put_in_cart(self.user, p2, 3)

        order = services.checkout(self.user, ADDRESS)

        self.assertEqual(order.state, "PENDING_PAYMENT")
        self.assertEqual(order.total_amount, Decimal("34.00"))
        self.assertTrue(order.number.startswith("ORD-"))
        self.assertEqual(order.user, self.user)
        self.assertEqual(order.city, "Springfield")
        self.assertEqual(order.items.count(), 2)
        self.assertFalse(CartItem.objects.filter(cart__user=self.user).exists())
        p1.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual((p1.stock, p2.stock), (3, 6))
        history = OrderStatusHistory.objects.get(order=order)
        self.assertEqual(
            (history.from_state, history.event, history.to_state, history.actor),
            ("CART", "order", "PENDING_PAYMENT", self.user),
        )

    def test_cart_is_not_an_order_record(self):
        put_in_cart(self.user, make_product(), 1)
        self.assertEqual(Order.objects.count(), 0)

    def test_order_item_preserves_name_sku_and_price_after_catalogue_change(self):
        product = make_product(price="20.00", name="Original", sku="ORIG-1")
        put_in_cart(self.user, product, 2)
        order = services.checkout(self.user, ADDRESS)

        product.name, product.price, product.sku = "Renamed", Decimal("99.00"), "NEW-1"
        product.save()

        item = order.items.get()
        self.assertEqual(
            (item.product_name, item.sku, item.unit_price, item.quantity),
            ("Original", "ORIG-1", Decimal("20.00"), 2),
        )
        order.refresh_from_db()
        self.assertEqual(order.total_amount, Decimal("40.00"))

    def test_empty_cart_is_rejected(self):
        with self.assertRaises(services.CheckoutError):
            services.checkout(self.user, ADDRESS)
        self.assertEqual(Order.objects.count(), 0)

    def test_quantity_above_stock_is_rejected_and_nothing_changes(self):
        ok = make_product(stock=5)
        short = make_product(stock=2)
        put_in_cart(self.user, ok, 1)
        put_in_cart(self.user, short, 3)
        with self.assertRaises(services.CheckoutError) as ctx:
            services.checkout(self.user, ADDRESS)
        self.assertIn("only 2 left", ctx.exception.messages[0])
        ok.refresh_from_db()
        self.assertEqual(ok.stock, 5)  # atomic: no partial decrement
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.filter(cart__user=self.user).count(), 2)

    def test_stock_reduced_after_adding_to_cart_is_caught_at_checkout(self):
        product = make_product(stock=3)
        put_in_cart(self.user, product, 3)
        product.stock = 1  # someone else bought it meanwhile
        product.save()
        with self.assertRaises(services.CheckoutError):
            services.checkout(self.user, ADDRESS)

    def test_inactive_product_or_category_cannot_be_ordered(self):
        product = make_product()
        put_in_cart(self.user, product, 1)
        product.is_active = False
        product.save()
        with self.assertRaises(services.CheckoutError):
            services.checkout(self.user, ADDRESS)

        product.is_active = True
        product.save()
        product.category.is_active = False
        product.category.save()
        with self.assertRaises(services.CheckoutError):
            services.checkout(self.user, ADDRESS)

    def test_price_is_taken_from_database_not_client(self):
        # checkout() takes no price input at all; totals derive from Product.price.
        product = make_product(price="5.00", stock=4)
        put_in_cart(self.user, product, 2)
        product.price = Decimal("6.00")
        product.save()
        order = services.checkout(self.user, {**ADDRESS, "total_amount": "0.01"})
        self.assertEqual(order.total_amount, Decimal("12.00"))


class ProductLockPortabilityTests(TestCase):
    """The stock lock must work on MariaDB, which has no ``SELECT ... FOR UPDATE OF``.

    The query is compiled (not executed) under MariaDB's capabilities so the check is
    meaningful on every backend, including SQLite where ``FOR UPDATE`` is normally a no-op.
    """

    def test_product_lock_compiles_without_for_update_of(self):
        product = make_product()
        queryset = services.products_for_update([product.pk])

        with (
            patch.object(connection.features, "has_select_for_update", True),
            patch.object(connection.features, "has_select_for_update_of", False),
        ):
            sql, _params = queryset.query.get_compiler(using=queryset.db).as_sql()

        self.assertTrue(sql.endswith("FOR UPDATE"))
        # Only product rows may be locked; a category join would lock those rows too.
        self.assertNotIn("products_category", sql)

    def test_categories_are_loaded_by_one_extra_query_not_one_per_product(self):
        products = [make_product() for _ in range(4)]

        with self.assertNumQueries(2):  # products, then all their categories together
            locked = list(services.products_for_update([p.pk for p in products]))
            self.assertEqual([p.category.is_active for p in locked], [True] * 4)


class SequentialOversellTests(TestCase):
    def test_second_buyer_cannot_take_the_last_unit(self):
        product = make_product(stock=1)
        alice, bob = make_user(), make_user()
        put_in_cart(alice, product, 1)
        put_in_cart(bob, product, 1)
        services.checkout(alice, ADDRESS)
        with self.assertRaises(services.CheckoutError):
            services.checkout(bob, ADDRESS)
        product.refresh_from_db()
        self.assertEqual(product.stock, 0)
        self.assertEqual(Order.objects.count(), 1)


class ConcurrentCheckoutTests(TransactionTestCase):
    """Real threads racing for the last units.

    SQLite serialises writers (BEGIN IMMEDIATE); PostgreSQL relies on
    ``select_for_update`` plus the conditional stock UPDATE.
    """

    def test_concurrent_checkouts_never_oversell(self):
        product = make_product(stock=3)
        buyers = [make_user() for _ in range(8)]
        for buyer in buyers:
            put_in_cart(buyer, product, 1)

        results, barrier = [], threading.Barrier(len(buyers))

        def attempt(user):
            try:
                barrier.wait()
                services.checkout(user, ADDRESS)
                results.append("ok")
            except services.CheckoutError:
                results.append("rejected")
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt, args=(b,)) for b in buyers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        product.refresh_from_db()
        self.assertEqual(results.count("ok"), 3)
        self.assertEqual(results.count("rejected"), 5)
        self.assertEqual(product.stock, 0)
        self.assertEqual(Order.objects.count(), 3)
