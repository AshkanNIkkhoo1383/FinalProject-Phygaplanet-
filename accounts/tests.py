from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import UserProfile

User = get_user_model()


class AccountFlowTests(TestCase):
    def test_register_creates_user_profile_and_logs_user_in(self):
        response = self.client.post(reverse("accounts:register"), {
            "username": "new-user",
            "email": "  NEW.USER@example.com ",
            "first_name": "New",
            "last_name": "User",
            "password1": "PhygaPlanet-Test-2026!",
            "password2": "PhygaPlanet-Test-2026!",
        })
        self.assertRedirects(response, reverse("accounts:profile"))
        user = User.objects.get(username="new-user")
        self.assertEqual(user.email, "new.user@example.com")
        self.assertTrue(UserProfile.objects.filter(user=user).exists())
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_register_rejects_case_insensitive_duplicate_email(self):
        User.objects.create_user(
            username="existing", email="person@example.com",
            password="PhygaPlanet-Test-2026!",
        )
        response = self.client.post(reverse("accounts:register"), {
            "username": "another-user",
            "email": "PERSON@EXAMPLE.COM",
            "first_name": "Another",
            "last_name": "User",
            "password1": "PhygaPlanet-Test-2026!",
            "password2": "PhygaPlanet-Test-2026!",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form"].errors)
        self.assertEqual(User.objects.count(), 1)

    def test_login_and_registration_use_the_neon_site_shell(self):
        for route_name in ("accounts:login", "accounts:register"):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "shop_ui/base.html")
                self.assertContains(response, "accounts/css/auth-neon.css?v=20261230-night-1")
                self.assertContains(response, 'class="shop-site"')

    def test_login_supports_next_parameter(self):
        User.objects.create_user(
            username="listener", email="listener@example.com",
            password="PhygaPlanet-Test-2026!",
        )
        response = self.client.post(
            reverse("accounts:login") + "?next=/shop/",
            {"username": "listener", "password": "PhygaPlanet-Test-2026!"},
        )
        self.assertRedirects(response, "/shop/", fetch_redirect_response=False)

    def test_profile_requires_login(self):
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_profile_update_normalizes_email(self):
        user = User.objects.create_user(
            username="listener", email="listener@example.com",
            password="PhygaPlanet-Test-2026!",
        )
        self.client.force_login(user)
        response = self.client.post(reverse("accounts:profile"), {
            "first_name": "Test",
            "last_name": "Listener",
            "email": "NEW.ADDRESS@example.com",
            "display_name": "Test Listener",
        })
        self.assertRedirects(response, reverse("accounts:profile"))
        user.refresh_from_db()
        self.assertEqual(user.email, "new.address@example.com")
        self.assertEqual(user.profile.display_name, "Test Listener")

    def test_profile_renders_personalized_dashboard_sections(self):
        user = User.objects.create_user(
            username="profile-user",
            email="profile-user@example.com",
            password="PhygaPlanet-Test-2026!",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/profile.html")
        self.assertTemplateUsed(response, "shop_ui/base.html")
        self.assertContains(response, 'class="shop-site"')
        self.assertContains(response, "accounts/css/profile.css?v=20261230-neon-1")
        self.assertContains(response, "ردپای سلیقه‌ات")
        self.assertContains(response, "آخرین سفارش")
        self.assertContains(response, "اطلاعات حساب و نام نمایشی")
        self.assertIn("recommendation_cards", response.context)
        self.assertEqual(response.context["orders_count"], 0)

    def test_logout_is_post_only(self):
        user = User.objects.create_user(
            username="listener", email="listener@example.com",
            password="PhygaPlanet-Test-2026!",
        )
        self.client.force_login(user)
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)


class AdminLoginIntegrationTests(TestCase):
    def test_admin_login_page_is_available(self):
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/login.html")

    def test_staff_login_redirects_back_to_shop_memory(self):
        staff = User.objects.create_user(
            username="staff-user", email="staff@example.com",
            password="PhygaPlanet-Test-2026!", is_staff=True,
        )
        response = self.client.post(
            reverse("admin:login") + "?next=/staff/shop-memory/",
            {
                "username": "staff-user",
                "password": "PhygaPlanet-Test-2026!",
                "next": "/staff/shop-memory/",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/staff/shop-memory/")

    def test_non_staff_user_cannot_login_to_admin(self):
        User.objects.create_user(
            username="normal-user", email="normal@example.com",
            password="PhygaPlanet-Test-2026!", is_staff=False,
        )
        response = self.client.post(reverse("admin:login"), {
            "username": "normal-user",
            "password": "PhygaPlanet-Test-2026!",
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
