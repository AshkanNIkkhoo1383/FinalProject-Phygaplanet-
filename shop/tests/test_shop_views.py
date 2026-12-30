from decimal import Decimal

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from shop.models import Category, Product, ProductInteraction


class ShopPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name="آلبوم فیزیکی")
        cls.product = Product.objects.create(
            name="Test Album",
            product_type="album",
            category=cls.category,
            status="published",
            artist_name="The Example Band",
            music_genres=["rock", "alternative"],
            tags=["classic"],
            price=Decimal("1200000"),
            currency_code="IRR",
            stock_quantity=4,
        )

    def test_shop_home_renders(self):
        response = self.client.get(reverse("shop:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "فروشگاه")

    def test_guest_home_uses_the_current_session_recommendation_profile(self):
        candidate = Product.objects.create(
            name="Another Test Album",
            product_type="album",
            category=self.category,
            status="published",
            artist_name="The Example Band",
            music_genres=["rock", "alternative"],
            tags=["classic"],
            price=Decimal("950000"),
            stock_quantity=3,
        )
        session = self.client.session
        session["recommendation_test"] = True
        session.save()
        session_key = session.session_key
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session_key

        ProductInteraction.objects.create(
            user=None,
            product=self.product,
            event_type="view",
            source="direct",
            session_key=session_key,
        )

        response = self.client.get(reverse("shop:home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, candidate.name)
        self.assertContains(response, "پیشنهاد شخصی")

    def test_catalog_recommended_sort_uses_weighted_engagement(self):
        Product.objects.filter(pk=self.product.pk).update(purchase_count=2)
        newer_product = Product.objects.create(
            name="Newer Viewed Album",
            product_type="album",
            category=self.category,
            status="published",
            price=Decimal("800000"),
            stock_quantity=2,
            view_count=5,
        )

        response = self.client.get(reverse("shop:product_list"))

        self.assertEqual(response.status_code, 200)
        names = [item["name"] for item in response.context["products"]]
        self.assertLess(names.index(self.product.name), names.index(newer_product.name))

    def test_product_detail_records_view_interaction(self):
        response = self.client.get(reverse("shop:product_detail", kwargs={"slug": self.product.slug}))
        self.assertEqual(response.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.view_count, 1)

    def test_product_view_dwell_is_attached_to_the_exact_view_event(self):
        self.client.get(
            reverse("shop:product_detail", kwargs={"slug": self.product.slug})
        )
        event = ProductInteraction.objects.get(
            product=self.product,
            event_type="view",
        )

        response = self.client.post(
            reverse("shop:track_view_dwell"),
            data=(
                '{"product_id": %s, "interaction_id": %s, '
                '"dwell_time_seconds": 47}'
            ) % (self.product.pk, event.pk),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        event.refresh_from_db()
        self.assertEqual(event.dwell_time_seconds, 47)

    def test_view_dwell_cannot_update_another_session_event(self):
        from django.test import Client

        other_client = Client()
        other_client.get(reverse("shop:home"))
        other_session = other_client.session.session_key
        event = ProductInteraction.objects.create(
            user=None,
            product=self.product,
            event_type="view",
            source="direct",
            session_key=other_session,
            dwell_time_seconds=5,
        )

        response = self.client.post(
            reverse("shop:track_view_dwell"),
            data=(
                '{"product_id": %s, "interaction_id": %s, '
                '"dwell_time_seconds": 90}'
            ) % (self.product.pk, event.pk),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        event.refresh_from_db()
        self.assertEqual(event.dwell_time_seconds, 5)
        self.assertFalse(response.json()["recorded"])

    def test_cart_interaction_records_event(self):
        response = self.client.post(
            reverse("shop:track_cart"),
            data='{"product_id": %s, "quantity": 2}' % self.product.pk,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.cart_add_count, 1)

    def test_catalog_search_combines_words_across_product_and_artist(self):
        response = self.client.get(
            reverse("shop:product_list"),
            {"q": "Test Example"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["search_query"], "Test Example")
        self.assertEqual(
            [item["name"] for item in response.context["products"]],
            [self.product.name],
        )
        self.assertContains(response, "نتیجه جستجوی شما")
        self.assertContains(response, "Test Example")

    def test_apparel_category_includes_tshirts_and_hoodies(self):
        hoodie = Product.objects.create(
            name="Test Hoodie",
            product_type="hoodie",
            category=self.category,
            status="published",
            price=Decimal("950000"),
            stock_quantity=2,
        )

        response = self.client.get(
            reverse("shop:product_list"),
            {"type": "apparel"},
        )

        self.assertEqual(response.status_code, 200)
        names = [item["name"] for item in response.context["products"]]
        self.assertIn(hoodie.name, names)
        self.assertNotIn(self.product.name, names)
        self.assertEqual(response.context["selected_category"], "apparel")

    def test_draft_products_are_not_public(self):
        draft = Product.objects.create(
            name="Draft Album",
            product_type="album",
            category=self.category,
            status="draft",
            price=Decimal("500000"),
        )
        response = self.client.get(reverse("shop:product_detail", kwargs={"slug": draft.slug}))
        self.assertEqual(response.status_code, 404)
