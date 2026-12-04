from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DataError, IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from core.test_utils import make_category, make_product
from products.models import Category, Product


class ProductModelTests(TestCase):
    def test_slug_is_generated_and_unique(self):
        category = make_category()
        a = Product.objects.create(name="Blue Mug", sku="A-1", category=category, price=1)
        b = Product.objects.create(name="Blue Mug", sku="A-2", category=category, price=1)
        self.assertEqual(a.slug, "blue-mug")
        self.assertEqual(b.slug, "blue-mug-2")

    def test_slug_is_stable_when_renamed(self):
        product = make_product(name="Old Name")
        slug = product.slug
        product.name = "New Name"
        product.save()
        product.refresh_from_db()
        self.assertEqual(product.slug, slug)

    def test_sku_must_be_unique(self):
        make_product(sku="DUP-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_product(sku="DUP-1")

    def test_price_must_be_positive_in_db_and_validation(self):
        product = make_product()
        product.price = Decimal("0")
        with self.assertRaises(ValidationError):
            product.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=product.pk).update(price=Decimal("-1"))

    def test_stock_cannot_be_negative(self):
        product = make_product()
        # SQLite/PostgreSQL reject it with a CHECK (IntegrityError); MySQL with
        # an out-of-range UNSIGNED value (DataError). Either way the DB refuses.
        with self.assertRaises((IntegrityError, DataError)), transaction.atomic():
            Product.objects.filter(pk=product.pk).update(stock=-1)

    def test_sku_format_validation(self):
        product = make_product()
        product.sku = "bad sku!"
        with self.assertRaises(ValidationError) as ctx:
            product.full_clean()
        self.assertIn("sku", ctx.exception.message_dict)

    def test_image_extension_and_size_validation(self):
        product = make_product()
        product.image = SimpleUploadedFile("x.svg", b"<svg onload=alert(1)/>", "image/svg+xml")
        with self.assertRaises(ValidationError) as ctx:
            product.full_clean()
        self.assertIn("image", ctx.exception.message_dict)

        with override_settings(PRODUCT_IMAGE_MAX_BYTES=10):
            product.image = SimpleUploadedFile("x.png", b"x" * 100, "image/png")
            with self.assertRaises(ValidationError) as ctx:
                product.full_clean()
            self.assertIn("image", ctx.exception.message_dict)

    def test_purchasable_and_low_stock_flags(self):
        product = make_product(stock=3)
        self.assertTrue(product.is_purchasable)
        self.assertTrue(product.is_low_stock)
        product.stock = 0
        self.assertFalse(product.is_purchasable)
        product.stock, product.is_active = 50, False
        self.assertFalse(product.is_purchasable)


class StorefrontTests(TestCase):
    def setUp(self):
        self.books = make_category("Books")
        self.toys = make_category("Toys")
        self.python = make_product(
            name="Learning Python",
            sku="BK-1",
            price="40.00",
            category=self.books,
            description="A thorough guide",
        )
        self.robot = make_product(
            name="Toy Robot", sku="TY-1", price="15.00", category=self.toys, stock=0
        )
        self.hidden = make_product(
            name="Hidden Item", sku="HID-1", is_active=False, category=self.toys
        )

    def names(self, response):
        return [p.name for p in response.context["page"].object_list]

    def test_home_and_listing_show_only_active_products(self):
        self.assertEqual(self.client.get(reverse("products:home")).status_code, 200)
        response = self.client.get(reverse("products:list"))
        self.assertEqual(sorted(self.names(response)), ["Learning Python", "Toy Robot"])
        self.assertNotContains(response, "Hidden Item")

    def test_products_in_inactive_category_are_hidden(self):
        self.toys.is_active = False
        self.toys.save()
        response = self.client.get(reverse("products:list"))
        self.assertEqual(self.names(response), ["Learning Python"])
        self.assertEqual(self.client.get(self.robot.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.toys.get_absolute_url()).status_code, 404)

    def test_search_by_name_sku_description_and_category(self):
        url = reverse("products:list")
        for query, expected in (
            ("python", ["Learning Python"]),
            ("TY-1", ["Toy Robot"]),
            ("thorough", ["Learning Python"]),
            ("toys", ["Toy Robot"]),
            ("nothing-matches", []),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.names(self.client.get(url, {"q": query})), expected)

    def test_search_is_safe_against_injection_and_markup(self):
        response = self.client.get(
            reverse("products:list"), {"q": "' OR 1=1 --<script>alert(1)</script>"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.names(response), [])
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_filter_by_category_and_price(self):
        url = reverse("products:list")
        self.assertEqual(
            self.names(self.client.get(url, {"category": "books"})), ["Learning Python"]
        )
        self.assertEqual(self.names(self.client.get(url, {"min_price": "20"})), ["Learning Python"])
        self.assertEqual(self.names(self.client.get(url, {"max_price": "20"})), ["Toy Robot"])
        self.assertEqual(self.names(self.client.get(url, {"in_stock": "on"})), ["Learning Python"])

    def test_sorting(self):
        url = reverse("products:list")
        self.assertEqual(
            self.names(self.client.get(url, {"sort": "price_asc"})),
            ["Toy Robot", "Learning Python"],
        )
        self.assertEqual(
            self.names(self.client.get(url, {"sort": "price_desc"})),
            ["Learning Python", "Toy Robot"],
        )

    def test_invalid_filters_do_not_crash(self):
        url = reverse("products:list")
        for params in (
            {"min_price": "abc"},
            {"min_price": "50", "max_price": "10"},
            {"category": "does-not-exist"},
            {"sort": "'; DROP TABLE"},
            {"page": "999"},
            {"page": "x"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(url, params).status_code, 200)

    def test_category_page(self):
        response = self.client.get(self.books.get_absolute_url())
        self.assertEqual(self.names(response), ["Learning Python"])
        self.assertEqual(
            self.client.get(reverse("products:category", args=["nope"])).status_code, 404
        )

    def test_detail_page_shows_price_stock_and_hides_inactive(self):
        response = self.client.get(self.python.get_absolute_url())
        self.assertContains(response, "40 AFN")
        self.assertContains(response, "BK-1")
        self.assertContains(response, "In stock")
        self.assertContains(self.client.get(self.robot.get_absolute_url()), "Out of stock")
        self.assertEqual(self.client.get(self.hidden.get_absolute_url()).status_code, 404)

    def test_pagination(self):
        for i in range(15):
            make_product(name=f"Extra {i}", category=self.books)
        response = self.client.get(reverse("products:list"))
        self.assertEqual(len(response.context["page"].object_list), 12)
        self.assertTrue(response.context["page"].has_next())

    def test_category_str_and_ordering(self):
        self.assertEqual(str(self.books), "Books")
        self.assertEqual(list(Category.objects.values_list("name", flat=True)), ["Books", "Toys"])
