"""Tests for idempotent default-catalogue seeding."""

from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from products import catalog_data, catalog_seed
from products.models import Category, Product


@override_settings(SEED_DEFAULT_PRODUCTS_ON_MIGRATE=False)
class EnsureCatalogTests(TestCase):
    def test_creates_active_products_with_required_fields(self):
        result = catalog_seed.ensure_catalog(24)

        self.assertEqual(result["created"], 24)
        self.assertEqual(Product.objects.count(), 24)
        self.assertTrue(Category.objects.filter(is_active=True).exists())

        for product in Product.objects.select_related("category"):
            self.assertTrue(product.is_active)
            self.assertTrue(product.category.is_active)
            self.assertTrue(product.name)
            self.assertTrue(product.sku)
            self.assertTrue(product.slug)
            self.assertTrue(product.description)
            self.assertGreater(product.price, 0)
            self.assertGreaterEqual(product.stock, 0)
            self.assertTrue(product.image)
            self.assertTrue(product.image.storage.exists(product.image.name))

    def test_second_run_is_idempotent_and_preserves_admin_edits(self):
        catalog_seed.ensure_catalog(16)
        product = Product.objects.order_by("sku").first()
        original_sku = product.sku
        product.name = "Admin Edited Name"
        product.price = Decimal("9999.00")
        product.stock = 42
        product.description = "Edited by administrator"
        product.is_active = True
        product.save()

        result = catalog_seed.ensure_catalog(16)

        self.assertEqual(result["created"], 0)
        self.assertEqual(Product.objects.count(), 16)
        product.refresh_from_db()
        self.assertEqual(product.sku, original_sku)
        self.assertEqual(product.name, "Admin Edited Name")
        self.assertEqual(product.price, Decimal("9999.00"))
        self.assertEqual(product.stock, 42)
        self.assertEqual(product.description, "Edited by administrator")

    def test_does_not_delete_or_replace_unrelated_products(self):
        custom = Product.objects.create(
            name="Custom Admin Product",
            sku="CUSTOM-ADMIN-1",
            category=Category.objects.create(name="Custom Category"),
            price=Decimal("12.50"),
            stock=3,
            description="Keep me",
        )
        catalog_seed.ensure_catalog(8)
        catalog_seed.ensure_catalog(8)

        custom.refresh_from_db()
        self.assertEqual(custom.name, "Custom Admin Product")
        self.assertEqual(custom.stock, 3)
        self.assertEqual(custom.price, Decimal("12.50"))
        self.assertTrue(Product.objects.filter(sku="CUSTOM-ADMIN-1").exists())
        self.assertEqual(Product.objects.count(), 9)

    def test_seeded_products_appear_on_storefront_with_filters(self):
        catalog_seed.ensure_catalog(40)
        response = self.client.get(reverse("products:list"))
        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.context["page"].paginator.count, 0)
        self.assertGreater(len(response.context["page"].object_list), 0)

        first = (
            Product.objects.available()
            .filter(stock__gt=0)
            .select_related("category")
            .order_by("sku")
            .first()
        )
        self.assertIsNotNone(first)
        listed = self.client.get(
            reverse("products:list"),
            {"category": first.category.slug, "q": first.sku, "in_stock": "on"},
        )
        self.assertEqual(listed.status_code, 200)
        names = [p.name for p in listed.context["page"].object_list]
        self.assertIn(first.name, names)

        sorted_resp = self.client.get(reverse("products:list"), {"sort": "price_asc"})
        self.assertEqual(sorted_resp.status_code, 200)
        prices = [p.price for p in sorted_resp.context["page"].object_list]
        self.assertEqual(prices, sorted(prices))

    def test_management_command_is_idempotent(self):
        out = StringIO()
        call_command("seed_catalog", count=12, stdout=out)
        call_command("seed_catalog", count=12, stdout=out)
        self.assertEqual(
            Product.objects.filter(
                sku__in=[item["sku"] for item in catalog_data.build_catalog(12)]
            ).count(),
            12,
        )

    def test_image_urls_are_served_for_seeded_products(self):
        catalog_seed.ensure_catalog(4)
        product = Product.objects.filter(image__gt="").first()
        self.assertIsNotNone(product)
        self.assertTrue(product.image.storage.exists(product.image.name))
        with product.image.open("rb") as fh:
            self.assertEqual(fh.read(3), b"\xff\xd8\xff")
        detail = self.client.get(product.get_absolute_url())
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, product.image.url)
