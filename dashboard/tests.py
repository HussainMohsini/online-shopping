import io
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.test_utils import (
    make_admin,
    make_category,
    make_order,
    make_product,
    make_user,
    pay,
)
from orders import services
from orders.models import RejectedTransition
from payments.models import Refund
from products.models import Product

User = get_user_model()

DASHBOARD_GET_URLS = [
    "dashboard:index",
    "dashboard:product_list",
    "dashboard:product_create",
    "dashboard:category_list",
    "dashboard:category_create",
    "dashboard:order_list",
    "dashboard:refund_list",
    "dashboard:payment_list",
    "dashboard:customer_list",
    "dashboard:inventory",
    "dashboard:reports",
    "dashboard:activity",
    "dashboard:settings",
]


class DashboardAccessTests(TestCase):
    def test_anonymous_users_are_sent_to_login(self):
        for name in DASHBOARD_GET_URLS:
            with self.subTest(url=name):
                response = Client().get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("accounts:login"), response["Location"])

    def test_customers_get_403_everywhere(self):
        self.client.force_login(make_user())
        for name in DASHBOARD_GET_URLS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_staff_without_model_permissions_are_refused(self):
        self.client.force_login(make_user(is_staff=True))
        for name in DASHBOARD_GET_URLS[1:]:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_administrators_can_open_every_page(self):
        order = make_order()
        self.client.force_login(make_admin())
        for name in DASHBOARD_GET_URLS:
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("dashboard:order_detail", args=[order.number])).status_code, 200
        )

    def test_inactive_administrator_loses_access(self):
        admin = make_admin()
        self.client.force_login(admin)
        admin.is_active = False
        admin.save()
        self.assertNotEqual(self.client.get(reverse("dashboard:index")).status_code, 200)

    def test_customers_cannot_post_to_dashboard_actions(self):
        customer = make_user()
        order = make_order(customer)
        pay(order)
        self.client.force_login(customer)
        for url in (
            reverse("dashboard:order_action", args=[order.number, "confirm"]),
            reverse("dashboard:order_action", args=[order.number, "cancel"]),
            reverse("dashboard:product_toggle", args=[make_product().pk]),
            reverse("dashboard:customer_toggle", args=[customer.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.state, "PAID")

    @override_settings(DEBUG=False)
    def test_django_admin_is_not_open_to_customers(self):
        self.client.force_login(make_user())
        self.assertEqual(self.client.get("/admin/").status_code, 302)  # to admin login
        self.client.force_login(make_admin())
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_dashboard_actions_require_post_and_csrf(self):
        order = make_order()
        pay(order)
        admin = make_admin()
        self.client.force_login(admin)
        url = reverse("dashboard:order_action", args=[order.number, "confirm"])
        self.assertEqual(self.client.get(url).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(admin)
        self.assertEqual(client.post(url).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.state, "PAID")


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class DashboardOrderTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)
        self.order = make_order(price="50.00")
        pay(self.order)

    def act(self, action, **data):
        return self.client.post(
            reverse("dashboard:order_action", args=[self.order.number, action]), data, follow=True
        )

    def state(self):
        self.order.refresh_from_db()
        return self.order.state

    def test_admin_walks_the_order_through_fulfilment(self):
        self.act("confirm", note="packed")
        self.assertEqual(self.state(), "CONFIRMED")
        self.act("deliver")
        self.assertEqual(self.state(), "DELIVERED")
        self.act("complete")
        self.assertEqual(self.state(), "COMPLETED")
        history = list(self.order.status_history.values_list("actor__username", flat=True))
        self.assertEqual(history[2], self.admin.username)

    def test_out_of_order_actions_are_rejected_and_logged(self):
        response = self.act("deliver")  # PAID -> deliver is invalid
        self.assertContains(response, "not confirmed")
        self.assertEqual(self.state(), "PAID")
        self.act("complete")
        self.assertEqual(self.state(), "PAID")
        self.assertEqual(RejectedTransition.objects.count(), 2)

    def test_repeated_confirm_does_not_skip_ahead(self):
        self.act("confirm")
        self.act("confirm")  # double click / stale page
        self.assertEqual(self.state(), "CONFIRMED")

    def test_unknown_action_is_refused(self):
        response = self.act("explode")
        self.assertContains(response, "Unknown action")
        self.assertEqual(self.state(), "PAID")

    def test_admin_cancel_opens_refund(self):
        self.act("cancel", note="out of stock")
        self.assertEqual(self.state(), "CANCELLED")
        self.assertEqual(Refund.objects.get().status, Refund.Status.REQUESTED)

    def test_order_detail_shows_only_valid_actions(self):
        response = self.client.get(reverse("dashboard:order_detail", args=[self.order.number]))
        self.assertContains(response, "Confirm order")
        self.assertNotContains(response, "Record delivery")
        self.assertNotContains(response, "Complete order")

    def test_read_only_staff_cannot_run_actions(self):
        from django.contrib.auth.models import Permission

        viewer = make_user(is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_order"))
        self.client.force_login(viewer)
        self.assertEqual(
            self.client.get(
                reverse("dashboard:order_detail", args=[self.order.number])
            ).status_code,
            200,
        )
        response = self.client.post(
            reverse("dashboard:order_action", args=[self.order.number, "confirm"])
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.state(), "PAID")

    def test_order_filters(self):
        other = make_order(make_user("zed"))
        response = self.client.get(reverse("dashboard:order_list"), {"state": "PAID"})
        self.assertEqual([o.pk for o in response.context["page"].object_list], [self.order.pk])
        response = self.client.get(reverse("dashboard:order_list"), {"q": "zed"})
        self.assertEqual([o.pk for o in response.context["page"].object_list], [other.pk])


@override_settings(PAYMENT_SIMULATION_ENABLED=True)
class DashboardRefundTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)
        self.order = make_order()
        pay(self.order)
        services.cancel_order(self.order, actor=self.order.user)
        self.refund = Refund.objects.get()

    def act(self, action):
        return self.client.post(
            reverse("dashboard:refund_action", args=[self.refund.pk, action]), follow=True
        )

    def test_refund_lifecycle_through_dashboard(self):
        self.assertContains(self.client.get(reverse("dashboard:refund_list")), "Start processing")
        self.act("start")
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.status, Refund.Status.PROCESSING)
        response = self.act("succeed")
        self.assertContains(response, "order is now refunded")
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "REFUNDED")

    def test_failed_refund_then_retry(self):
        self.act("start")
        self.act("fail")
        self.order.refresh_from_db()
        self.assertEqual(self.order.state, "CANCELLED")
        self.act("retry")
        self.assertEqual(Refund.objects.filter(status=Refund.Status.REQUESTED).count(), 1)

    def test_cannot_complete_without_starting_and_cannot_repeat(self):
        self.assertContains(self.act("succeed"), "not processing")
        self.act("start")
        self.act("succeed")
        self.assertContains(self.act("succeed"), "not processing")
        self.assertEqual(Refund.objects.filter(status=Refund.Status.SUCCESSFUL).count(), 1)

    def test_status_filter(self):
        response = self.client.get(reverse("dashboard:refund_list"), {"status": "FAILED"})
        self.assertEqual(list(response.context["page"].object_list), [])


class DashboardCatalogueTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)
        self.category = make_category("Garden")

    def product_data(self, **extra):
        return {
            "name": "Spade",
            "sku": "GD-1",
            "category": self.category.pk,
            "description": "Digs.",
            "price": "19.90",
            "stock": "7",
            "is_active": "on",
            **extra,
        }

    def test_create_and_edit_product(self):
        response = self.client.post(reverse("dashboard:product_create"), self.product_data())
        self.assertRedirects(response, reverse("dashboard:product_list"))
        product = Product.objects.get(sku="GD-1")
        self.assertEqual(product.stock, 7)
        self.client.post(
            reverse("dashboard:product_edit", args=[product.pk]),
            self.product_data(price="24.00", stock="3"),
        )
        product.refresh_from_db()
        self.assertEqual(str(product.price), "24.00")
        self.assertEqual(product.stock, 3)

    def test_product_validation(self):
        make_product(sku="GD-1")
        for bad in (
            {"price": "0"},
            {"price": "-5"},
            {"stock": "-1"},
            {"sku": "GD-1"},
            {"sku": "has space"},
            {"name": ""},
        ):
            with self.subTest(bad=bad):
                response = self.client.post(
                    reverse("dashboard:product_create"), self.product_data(**bad)
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(Product.objects.filter(name="Spade").count(), 0)

    def test_deactivate_hides_product_from_storefront_but_keeps_it(self):
        product = make_product()
        url = reverse("dashboard:product_toggle", args=[product.pk])
        self.client.post(url)
        product.refresh_from_db()
        self.assertFalse(product.is_active)
        self.assertEqual(Client().get(product.get_absolute_url()).status_code, 404)
        self.client.post(url)
        product.refresh_from_db()
        self.assertTrue(product.is_active)

    def test_product_delete_requires_confirmation_post(self):
        product = make_product()
        self.assertEqual(
            self.client.get(reverse("dashboard:product_delete", args=[product.pk])).status_code,
            405,
        )
        self.assertEqual(
            self.client.post(reverse("dashboard:product_delete", args=[product.pk])).status_code,
            302,
        )
        self.assertFalse(Product.objects.filter(pk=product.pk).exists())

    def test_category_management(self):
        response = self.client.post(
            reverse("dashboard:category_create"),
            {"name": "Pets", "description": "", "is_active": "on"},
        )
        self.assertRedirects(response, reverse("dashboard:category_list"))
        pets = self.category.__class__.objects.get(name="Pets")
        self.client.post(reverse("dashboard:category_toggle", args=[pets.pk]))
        pets.refresh_from_db()
        self.assertFalse(pets.is_active)
        # duplicate name rejected
        dup = self.client.post(
            reverse("dashboard:category_create"), {"name": "Pets", "is_active": "on"}
        )
        self.assertEqual(dup.status_code, 200)

    def test_dashboard_statistics(self):
        order = make_order(price="30.00", quantity=2)
        pay(order)
        cancelled = make_order(price="99.00")
        services.cancel_order(cancelled, actor=cancelled.user)
        make_product(stock=1, name="Almost gone")
        response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.context["revenue"], order.total_amount)  # cancelled excluded
        self.assertEqual(response.context["order_count"], 2)
        self.assertEqual(response.context["top_products"][0]["units_sold"], 2)
        self.assertIn("Almost gone", [p.name for p in response.context["low_stock"]])

    def test_customer_management(self):
        customer = make_user("carol")
        staff = make_user("staffer", is_staff=True)
        self.client.post(reverse("dashboard:customer_toggle", args=[customer.pk]))
        customer.refresh_from_db()
        self.assertFalse(customer.is_active)
        # staff accounts cannot be touched through the customer screen
        self.assertEqual(
            self.client.post(reverse("dashboard:customer_toggle", args=[staff.pk])).status_code, 404
        )
        response = self.client.get(reverse("dashboard:customer_list"), {"q": "carol"})
        self.assertEqual([u.username for u in response.context["page"].object_list], ["carol"])
        self.assertNotIn(self.admin, response.context["page"].object_list)


def _png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "#4f46e5").save(buffer, format="PNG")
    return buffer.getvalue()


class ProductImageUploadTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.client.force_login(make_admin())
        self.category = make_category()

    def post(self, upload):
        return self.client.post(
            reverse("dashboard:product_create"),
            {
                "name": "Pictured",
                "sku": "PIC-1",
                "category": self.category.pk,
                "price": "5.00",
                "stock": "1",
                "is_active": "on",
                "image": upload,
            },
        )

    def test_valid_image_is_stored_and_shown_on_storefront(self):
        with override_settings(MEDIA_ROOT=self.media):
            response = self.post(SimpleUploadedFile("p.png", _png_bytes(), "image/png"))
            self.assertRedirects(response, reverse("dashboard:product_list"))
            product = Product.objects.get(sku="PIC-1")
            self.assertTrue(product.image.name.startswith("products/"))
            page = Client().get(product.get_absolute_url())
            self.assertContains(page, product.image.url)

    def test_non_image_or_disallowed_file_types_are_rejected(self):
        with override_settings(MEDIA_ROOT=self.media):
            for upload in (
                SimpleUploadedFile("p.png", b"not really a png", "image/png"),
                SimpleUploadedFile("p.svg", b"<svg onload=alert(1)/>", "image/svg+xml"),
                SimpleUploadedFile("p.php", _png_bytes(), "image/png"),
            ):
                with self.subTest(name=upload.name):
                    response = self.post(upload)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("image", response.context["form"].errors)
            self.assertFalse(Product.objects.filter(sku="PIC-1").exists())
