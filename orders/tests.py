from decimal import Decimal

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, RequestFactory, TestCase, override_settings
from django.contrib.sessions.backends.db import SessionStore
from django.urls import reverse

from orders.models import Order, OrderItem, OrderStatusHistory, Payment
from orders.services.checkout import (
    OrderCreationError,
    create_order_from_checkout,
    pay_order_with_test_payment,
)
from orders.services.test_payment import TestPaymentService
from shop.models import Category, Product, ProductInteraction


class TestPaymentServiceTests(TestCase):
    def make_order(self):
        return Order.objects.create(
            full_name="Test Buyer", phone="09123456789", city="Kerman",
            address="Test address", currency_code="IRR", subtotal=Decimal("100000"),
            total_amount=Decimal("100000"),
        )

    @override_settings(DEBUG=True)
    def test_test_payment_is_marked_as_simulation(self):
        order = self.make_order()
        payment = TestPaymentService.complete(order)
        self.assertTrue(payment.is_test)
        self.assertEqual(payment.provider, Payment.Provider.TEST)
        self.assertEqual(payment.status, Payment.Status.SUCCEEDED)
        self.assertTrue(payment.transaction_reference.startswith("TEST-"))

    @override_settings(DEBUG=False, ORDERS_ALLOW_TEST_PAYMENT_IN_PRODUCTION=False)
    def test_test_payment_is_blocked_outside_debug(self):
        order = self.make_order()
        with self.assertRaises(ImproperlyConfigured):
            TestPaymentService.complete(order)



class OrderPaymentFlowTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name="Order Test Category",
            slug="order-test-category",
            is_active=True,
        )
        self.product = Product.objects.create(
            name="Test Music Poster",
            category=self.category,
            product_type="poster",
            status="published",
            price=Decimal("125000"),
            currency_code="IRR",
            stock_quantity=5,
            allow_backorder=False,
        )

    def make_order(self, *, session_key="", quantity=2, user=None):
        order = Order.objects.create(
            user=user,
            session_key=session_key,
            full_name="Test Buyer",
            phone="09123456789",
            city="Kerman",
            address="Test address",
            currency_code="IRR",
            subtotal=self.product.current_price * quantity,
            total_amount=self.product.current_price * quantity,
            status=Order.Status.PENDING_PAYMENT,
            payment_status=Order.PaymentStatus.PENDING,
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            product_slug=self.product.slug,
            quantity=quantity,
            unit_price=self.product.current_price,
            line_total=self.product.current_price * quantity,
            currency_code="IRR",
        )
        return order

    @override_settings(DEBUG=True)
    def test_explicit_test_payment_updates_order_stock_and_purchase_event(self):
        order = self.make_order(quantity=2)

        result = pay_order_with_test_payment(order)

        result.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(result.status, Order.Status.PROCESSING)
        self.assertEqual(result.payment_status, Order.PaymentStatus.PAID)
        self.assertIsNotNone(result.paid_at)
        self.assertTrue(result.payment.is_test)
        self.assertEqual(self.product.stock_quantity, 3)
        self.assertEqual(self.product.purchase_count, 2)
        self.assertEqual(
            ProductInteraction.objects.filter(
                product=self.product,
                event_type="purchase",
                metadata__order_number=order.order_number,
            ).count(),
            1,
        )
        self.assertTrue(
            OrderStatusHistory.objects.filter(
                order=order,
                to_status=Order.Status.PROCESSING,
            ).exists()
        )

    @override_settings(DEBUG=True)
    def test_repeated_test_payment_is_idempotent(self):
        order = self.make_order(quantity=2)

        pay_order_with_test_payment(order)
        pay_order_with_test_payment(order)

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 3)
        self.assertEqual(Payment.objects.filter(order=order).count(), 1)
        self.assertEqual(
            ProductInteraction.objects.filter(
                product=self.product,
                event_type="purchase",
                metadata__order_number=order.order_number,
            ).count(),
            1,
        )

    @override_settings(DEBUG=True)
    def test_insufficient_stock_blocks_payment_without_changing_order(self):
        order = self.make_order(quantity=2)
        self.product.stock_quantity = 1
        self.product.save(update_fields=["stock_quantity", "updated_at"])

        with self.assertRaises(OrderCreationError):
            pay_order_with_test_payment(order)

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
        self.assertEqual(self.product.stock_quantity, 1)
        self.assertFalse(Payment.objects.filter(order=order).exists())

    @override_settings(DEBUG=True)
    def test_order_creation_stays_pending_until_customer_confirms_payment(self):
        factory = RequestFactory()
        request = factory.post("/shop/checkout/")
        request.user = AnonymousUser()
        request.session = SessionStore()
        request.session.create()

        order = create_order_from_checkout(
            request=request,
            buyer_data={
                "checkout_key": None,
                "payment_method": "test",
                "full_name": "Checkout Buyer",
                "phone": "09123456789",
                "city": "Kerman",
                "address": "Checkout address",
                "postal_code": "",
                "note": "",
            },
            items=[{
                "product": self.product,
                "product_id": self.product.pk,
                "quantity": 1,
                "unit_price": self.product.current_price,
                "line_total": self.product.current_price,
                "currency_code": self.product.currency_code,
            }],
            subtotal_raw=self.product.current_price,
            currency_code="IRR",
        )

        self.product.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
        self.assertFalse(Payment.objects.filter(order=order).exists())
        self.assertEqual(self.product.stock_quantity, 5)

    @override_settings(DEBUG=True)
    def test_guest_can_pay_only_from_the_order_session(self):
        client = Client()
        session = client.session
        session.create()
        session.save()
        order = self.make_order(session_key=session.session_key, quantity=1)

        response = client.post(
            reverse("orders:pay_test", kwargs={"tracking_token": order.tracking_token})
        )

        order.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)

    @override_settings(DEBUG=True)
    def test_another_guest_session_cannot_pay_order(self):
        order = self.make_order(session_key="original-order-session", quantity=1)
        other_client = Client()
        session = other_client.session
        session.create()
        session.save()

        response = other_client.post(
            reverse("orders:pay_test", kwargs={"tracking_token": order.tracking_token})
        )

        order.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
        self.assertFalse(Payment.objects.filter(order=order).exists())
