from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Profile
from accounts.signals import ADMIN_GROUP_NAME, ensure_administrators_group
from core.test_utils import PASSWORD, make_admin, make_user

User = get_user_model()

VALID_REGISTRATION = {
    "username": "newuser",
    "first_name": "New",
    "last_name": "User",
    "email": "new@example.com",
    "password1": PASSWORD,
    "password2": PASSWORD,
}


class RegistrationTests(TestCase):
    def test_register_creates_customer_logs_in_and_hashes_password(self):
        response = self.client.post(reverse("accounts:register"), VALID_REGISTRATION)
        self.assertRedirects(response, reverse("products:home"))
        user = User.objects.get(username="newuser")
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertTrue(Profile.objects.filter(user=user).exists())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_registration_cannot_grant_staff_privileges(self):
        self.client.post(
            reverse("accounts:register"),
            {**VALID_REGISTRATION, "is_staff": "on", "is_superuser": "on"},
        )
        user = User.objects.get(username="newuser")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_duplicate_email_is_rejected_case_insensitively(self):
        make_user(email="taken@example.com")
        response = self.client.post(
            reverse("accounts:register"), {**VALID_REGISTRATION, "email": "TAKEN@example.com"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")
        self.assertFalse(User.objects.filter(username="newuser").exists())

    def test_weak_and_mismatched_passwords_are_rejected(self):
        for password, confirm in (
            ("12345678", "12345678"),
            ("short", "short"),
            (PASSWORD, "different"),
        ):
            with self.subTest(password=password):
                response = self.client.post(
                    reverse("accounts:register"),
                    {**VALID_REGISTRATION, "password1": password, "password2": confirm},
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(User.objects.filter(username="newuser").exists())

    def test_required_fields(self):
        response = self.client.post(reverse("accounts:register"), {})
        self.assertEqual(response.status_code, 200)
        for field in ("username", "email", "first_name", "last_name", "password1"):
            self.assertIn(field, response.context["form"].errors)

    def test_registration_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(reverse("accounts:register"), VALID_REGISTRATION)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.filter(username="newuser").exists())


class LoginLogoutTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")

    def test_login_success_and_failure(self):
        bad = self.client.post(
            reverse("accounts:login"), {"username": "alice", "password": "wrong"}
        )
        self.assertEqual(bad.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        good = self.client.post(
            reverse("accounts:login"), {"username": "alice", "password": PASSWORD}
        )
        self.assertRedirects(good, reverse("products:home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_administrator_login_redirects_to_dashboard(self):
        admin = make_admin("boss")
        response = self.client.post(
            reverse("accounts:login"), {"username": "boss", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("dashboard:index"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), admin.pk)

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        self.client.post(reverse("accounts:login"), {"username": "alice", "password": PASSWORD})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_next_redirect_only_to_safe_urls(self):
        url = reverse("accounts:login")
        ok = self.client.post(url + "?next=/orders/", {"username": "alice", "password": PASSWORD})
        self.assertRedirects(ok, "/orders/", fetch_redirect_response=False)
        self.client.logout()
        evil = self.client.post(
            url + "?next=https://evil.example/", {"username": "alice", "password": PASSWORD}
        )
        self.assertRedirects(evil, reverse("products:home"), fetch_redirect_response=False)

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:login"), {"username": "alice", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 403)


class ProfileTests(TestCase):
    def test_profile_requires_login(self):
        response = self.client.get(reverse("accounts:profile"))
        self.assertRedirects(
            response, f"{reverse('accounts:login')}?next={reverse('accounts:profile')}"
        )

    def test_update_profile(self):
        user = make_user("alice")
        self.client.force_login(user)
        response = self.client.post(
            reverse("accounts:profile"),
            {
                "user-first_name": "Alice",
                "user-last_name": "Liddell",
                "user-email": "alice.new@example.com",
                "profile-phone": "+44 20 7946 0958",
                "profile-address_line1": "12 Rabbit Hole",
                "profile-address_line2": "",
                "profile-city": "Oxford",
                "profile-region": "",
                "profile-postal_code": "OX1 1AA",
                "profile-country": "UK",
            },
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        user.refresh_from_db()
        self.assertEqual(user.email, "alice.new@example.com")
        self.assertEqual(user.profile.city, "Oxford")

    def test_profile_rejects_invalid_phone_and_duplicate_email(self):
        make_user("bob", email="bob@example.com")
        user = make_user("alice")
        self.client.force_login(user)
        response = self.client.post(
            reverse("accounts:profile"),
            {
                "user-first_name": "A",
                "user-last_name": "B",
                "user-email": "BOB@example.com",
                "profile-phone": "call me maybe",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["user_form"].errors)
        self.assertIn("phone", response.context["profile_form"].errors)

    def test_user_cannot_edit_privileges_via_profile_form(self):
        user = make_user("alice")
        self.client.force_login(user)
        self.client.post(
            reverse("accounts:profile"),
            {
                "user-first_name": "A",
                "user-last_name": "B",
                "user-email": "a@example.com",
                "user-is_staff": "on",
                "user-is_superuser": "on",
                "profile-phone": "",
            },
        )
        user.refresh_from_db()
        self.assertFalse(user.is_staff or user.is_superuser)


class RolesTests(TestCase):
    def test_administrators_group_has_expected_permissions(self):
        group = ensure_administrators_group()
        codenames = set(group.permissions.values_list("codename", flat=True))
        self.assertTrue(
            {
                "add_product",
                "delete_product",
                "change_order",
                "change_refund",
                "view_user",
                "view_adminactionlog",
                "change_shopsettings",
                "add_stockadjustment",
            }
            <= codenames
        )
        # Orders, payments and refunds cannot be created or deleted by hand.
        for forbidden in (
            "add_order",
            "delete_order",
            "add_payment",
            "change_payment",
            "add_refund",
            "delete_refund",
        ):
            self.assertNotIn(forbidden, codenames)
        self.assertEqual(group.name, ADMIN_GROUP_NAME)

    def test_make_admin_helper_creates_staff_in_group(self):
        admin = make_admin()
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.has_perm("orders.change_order"))
        self.assertFalse(admin.has_perm("orders.delete_order"))
