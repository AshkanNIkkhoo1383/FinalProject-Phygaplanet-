from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from orders.models import Order, OrderItem
from shop.models import Category, Product, ProductInteraction
from shop.services.recommendations import (
    content_similarity,
    get_content_recommendations,
    get_frequently_bought_together,
    get_personalized_recommendations,
)


class RecommendationServiceTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Physical Albums")
        self.product_a = Product.objects.create(
            name="Rock Album A",
            product_type="album",
            category=self.category,
            status="published",
            artist_name="The Example Band",
            album_name="First Record",
            music_genres=["rock", "alternative"],
            tags=["classic", "band"],
            target_audience=["collector"],
            price=Decimal("1000"),
            stock_quantity=10,
        )
        self.product_b = Product.objects.create(
            name="Rock Album B",
            product_type="album",
            category=self.category,
            status="published",
            artist_name="The Example Band",
            album_name="Second Record",
            music_genres=["rock", "alternative"],
            tags=["classic"],
            target_audience=["collector"],
            price=Decimal("1200"),
            stock_quantity=5,
        )
        self.product_c = Product.objects.create(
            name="Jazz Album C",
            product_type="album",
            category=self.category,
            status="published",
            artist_name="A Different Artist",
            music_genres=["jazz"],
            tags=["modern"],
            price=Decimal("900"),
            stock_quantity=5,
        )

    def test_content_similarity_prefers_shared_artist_and_genre(self):
        self.assertGreater(
            content_similarity(self.product_a, self.product_b),
            content_similarity(self.product_a, self.product_c),
        )

    def test_content_recommendations_exclude_the_source_product(self):
        results = get_content_recommendations(self.product_a, limit=4)
        result_ids = [item.pk for item in results]
        self.assertNotIn(self.product_a.pk, result_ids)
        self.assertIn(self.product_b.pk, result_ids)

    def test_personalized_recommendations_use_recent_user_interactions(self):
        user = get_user_model().objects.create_user(
            username="recommendation-user",
            email="recommendation@example.test",
            password="Safe-test-password-123",
        )
        ProductInteraction.objects.create(
            user=user,
            product=self.product_a,
            event_type="view",
            source="direct",
        )
        results = get_personalized_recommendations(user, limit=4)
        result_ids = [item.pk for item in results]
        self.assertNotIn(self.product_a.pk, result_ids)
        self.assertIn(self.product_b.pk, result_ids)

    def _create_paid_order(self, products):
        order = Order.objects.create(
            full_name="Test Customer",
            phone="09120000000",
            city="Kerman",
            address="Test address",
            currency_code="IRR",
            subtotal=Decimal("1000") * len(products),
            total_amount=Decimal("1000") * len(products),
            status=Order.Status.PROCESSING,
            payment_status=Order.PaymentStatus.PAID,
        )
        for product in products:
            OrderItem.objects.create(
                order=order,
                product=product,
                product_name=product.name,
                product_slug=product.slug,
                product_type=product.product_type,
                artist_name=product.artist_name,
                album_name=product.album_name,
                quantity=1,
                unit_price=Decimal("1000"),
                line_total=Decimal("1000"),
                currency_code="IRR",
            )
        return order

    def test_frequently_bought_together_uses_paid_order_pairs(self):
        self._create_paid_order([self.product_a, self.product_b])
        self._create_paid_order([self.product_a, self.product_b])
        self._create_paid_order([self.product_c])
        self._create_paid_order([self.product_c])

        results = get_frequently_bought_together(self.product_a, limit=4, min_orders=2)
        self.assertEqual([item.pk for item in results], [self.product_b.pk])
        self.assertEqual(results[0].association_confidence, 1.0)
        self.assertEqual(results[0].association_lift, 2.0)
