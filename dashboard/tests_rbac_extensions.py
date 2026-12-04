from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.test_utils import make_admin, make_category, make_product, make_user
from dashboard.models import AdminActionLog, ShopSettings
from products.inventory import adjust_stock
from products.models import StockAdjustment


class RoleRedirectAndResetTests(TestCase):
    def test_customer_cannot_open_new_admin_sections(self):
        self.client.force_login(make_user())
        for name in (
            "dashboard:inventory",
            "dashboard:reports",
            "dashboard:settings",
            "dashboard:activity",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_password_reset_flow_sends_mail_without_leaking_existence(self):
        make_user("alice", email="alice@example.com")
        response = self.client.post(
            reverse("accounts:password_reset"), {"email": "alice@example.com"}
        )
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        # Unknown emails still look the same to the browser.
        unknown = self.client.post(
            reverse("accounts:password_reset"), {"email": "nobody@example.com"}
        )
        self.assertRedirects(unknown, reverse("accounts:password_reset_done"))


class InventoryAndSettingsTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)
        self.product = make_product(stock=10, name="Widget")

    def test_inventory_adjustment_is_audited(self):
        response = self.client.post(
            reverse("dashboard:inventory_adjust"),
            {
                "product": self.product.pk,
                "delta": "-3",
                "reason": StockAdjustment.Reason.MANUAL,
                "note": "damaged sample",
            },
        )
        self.assertRedirects(response, reverse("dashboard:inventory"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 7)
        adj = StockAdjustment.objects.get()
        self.assertEqual(adj.delta, -3)
        self.assertEqual(adj.actor_id, self.admin.pk)
        self.assertTrue(
            AdminActionLog.objects.filter(action="inventory.adjust", actor=self.admin).exists()
        )

    def test_negative_stock_adjustment_is_rejected(self):
        with self.assertRaises(Exception):
            adjust_stock(self.product, -999, actor=self.admin)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_shop_settings_update(self):
        response = self.client.post(
            reverse("dashboard:settings"),
            {
                "store_name": "Test Shop",
                "store_description": "Desc",
                "contact_email": "shop@example.com",
                "contact_phone": "",
                "contact_address": "",
                "currency_code": "AFN",
                "shipping_info": "City delivery",
                "tax_info": "",
                "low_stock_threshold": "3",
                "store_is_open": "on",
            },
        )
        self.assertRedirects(response, reverse("dashboard:settings"))
        shop = ShopSettings.load()
        self.assertEqual(shop.store_name, "Test Shop")
        self.assertEqual(shop.low_stock_threshold, 3)
        self.assertTrue(AdminActionLog.objects.filter(action="settings.update").exists())


class CatalogAndCustomerExtensionTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)

    def test_featured_product_preferred_on_home(self):
        make_product(name="Old")
        featured = make_product(name="Featured Gem", is_featured=True)
        response = Client().get(reverse("products:home"))
        names = [p.name for p in response.context["products"]]
        self.assertEqual(names[0], featured.name)

    def test_category_safe_delete(self):
        empty = make_category("Empty Cat")
        busy = make_category("Busy Cat")
        make_product(category=busy)
        self.client.post(reverse("dashboard:category_delete", args=[busy.pk]))
        self.assertTrue(busy.__class__.objects.filter(pk=busy.pk).exists())
        self.client.post(reverse("dashboard:category_delete", args=[empty.pk]))
        self.assertFalse(empty.__class__.objects.filter(pk=empty.pk).exists())

    def test_customer_detail_hides_password_and_shows_orders_link_target(self):
        customer = make_user("pat")
        response = self.client.get(reverse("dashboard:customer_detail", args=[customer.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, customer.password)
        self.assertContains(response, "Passwords are never shown")
        self.client.force_login(customer)
        self.assertEqual(
            self.client.get(reverse("dashboard:customer_detail", args=[customer.pk])).status_code,
            403,
        )


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class ReportsExportTests(TestCase):
    def test_reports_and_csv_require_admin(self):
        self.client.force_login(make_user())
        self.assertEqual(self.client.get(reverse("dashboard:reports")).status_code, 403)
        self.client.force_login(make_admin())
        self.assertEqual(self.client.get(reverse("dashboard:reports")).status_code, 200)
        csv_response = self.client.get(reverse("dashboard:reports_export"))
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("text/csv", csv_response["Content-Type"])
