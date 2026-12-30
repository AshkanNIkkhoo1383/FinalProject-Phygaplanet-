from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.staticfiles import finders
from django.template.loader import get_template
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, RequestFactory, TestCase, override_settings
from django.contrib.sessions.backends.db import SessionStore
from django.urls import reverse

from orders.admin import OrderAdmin, OrderAdminForm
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

        response = other_client.post(
            reverse("orders:pay_test", kwargs={"tracking_token": order.tracking_token})
        )

        order.refresh_from_db()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
        self.assertFalse(Payment.objects.filter(order=order).exists())



class OrdersAdminPanelTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.staff_user = user_model.objects.create_user(
            username="orders-staff",
            email="orders-staff@example.com",
            password="StrongTestPassword123!",
            is_staff=True,
        )
        self.customer = user_model.objects.create_user(
            username="orders-customer",
            email="orders-customer@example.com",
            password="StrongTestPassword123!",
            is_staff=False,
        )
        self.order = Order.objects.create(
            full_name="Admin Panel Buyer",
            phone="09120000000",
            city="Kerman",
            address="Admin panel test address",
            currency_code="IRR",
            subtotal=Decimal("125000"),
            total_amount=Decimal("125000"),
            status=Order.Status.PENDING_PAYMENT,
            payment_status=Order.PaymentStatus.PENDING,
        )


    def test_orders_admin_templates_and_stylesheet_are_discoverable(self):
        for template_name in (
            "orders/admin_panel/base.html",
            "orders/admin_panel/dashboard.html",
            "orders/admin_panel/order_list.html",
            "orders/admin_panel/order_detail.html",
        ):
            with self.subTest(template=template_name):
                self.assertIsNotNone(get_template(template_name))
        self.assertIsNotNone(finders.find("orders/css/orders-admin.css"))
        self.assertIsNotNone(finders.find("orders/css/orders.css"))

    def test_my_orders_page_loads_its_versioned_stylesheet(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("orders:my_orders"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "orders/css/orders.css?v=20261230-2")

    def test_staff_can_open_orders_dashboard_list_and_detail(self):
        self.client.force_login(self.staff_user)
        urls = [
            reverse("orders_admin:dashboard"),
            reverse("orders_admin:list"),
            reverse("orders_admin:detail", kwargs={"pk": self.order.pk}),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_non_staff_cannot_open_orders_admin_panel(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("orders_admin:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_unpaid_order_cannot_be_advanced_to_shipping(self):
        self.client.force_login(self.staff_user)
        response = self.client.post(
            reverse("orders_admin:status_update", kwargs={"pk": self.order.pk}),
            {"status": Order.Status.SHIPPED, "note": "این وضعیت نباید ثبت شود."},
        )
        self.order.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(self.order.payment_status, Order.PaymentStatus.PENDING)
        self.assertFalse(OrderStatusHistory.objects.filter(order=self.order).exists())

    def test_unpaid_order_can_be_cancelled_and_history_is_recorded(self):
        self.client.force_login(self.staff_user)
        self.client.post(
            reverse("orders_admin:status_update", kwargs={"pk": self.order.pk}),
            {"status": Order.Status.CANCELLED, "note": "لغو به درخواست مشتری"},
        )
        self.order.refresh_from_db()
        history = OrderStatusHistory.objects.get(order=self.order)
        self.assertEqual(self.order.status, Order.Status.CANCELLED)
        self.assertEqual(history.from_status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(history.to_status, Order.Status.CANCELLED)
        self.assertEqual(history.changed_by, self.staff_user)

    def test_paid_order_can_move_to_shipping_and_history_is_recorded(self):
        self.order.status = Order.Status.PREPARING
        self.order.payment_status = Order.PaymentStatus.PAID
        self.order.save(update_fields=["status", "payment_status", "updated_at"])
        Payment.objects.create(
            order=self.order,
            status=Payment.Status.SUCCEEDED,
            amount=self.order.total_amount,
            currency_code=self.order.currency_code,
            transaction_reference="TEST-ADMIN-PANEL-0001",
            is_test=True,
        )
        self.client.force_login(self.staff_user)
        self.client.post(
            reverse("orders_admin:status_update", kwargs={"pk": self.order.pk}),
            {"status": Order.Status.SHIPPED, "note": "مرسوله تحویل پست شد."},
        )
        self.order.refresh_from_db()
        history = OrderStatusHistory.objects.get(order=self.order)
        self.assertEqual(self.order.status, Order.Status.SHIPPED)
        self.assertEqual(history.to_status, Order.Status.SHIPPED)
        self.assertEqual(history.changed_by, self.staff_user)

    def test_native_admin_form_hides_shipping_status_for_unpaid_orders(self):
        form = OrderAdminForm(instance=self.order)
        choices = [value for value, label in form.fields["status"].choices]
        self.assertIn(Order.Status.CANCELLED, choices)
        self.assertNotIn(Order.Status.SHIPPED, choices)

    def test_paid_order_cannot_skip_fulfillment_stage(self):
        self.order.status = Order.Status.PROCESSING
        self.order.payment_status = Order.PaymentStatus.PAID
        self.order.save(update_fields=["status", "payment_status", "updated_at"])
        self.client.force_login(self.staff_user)
        self.client.post(
            reverse("orders_admin:status_update", kwargs={"pk": self.order.pk}),
            {"status": Order.Status.SHIPPED, "note": "پرش غیرمجاز"},
        )
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PROCESSING)
        self.assertFalse(OrderStatusHistory.objects.filter(order=self.order).exists())

    def test_native_admin_does_not_allow_manual_order_creation(self):
        model_admin = OrderAdmin(Order, admin.site)
        request = RequestFactory().get("/admin/orders/order/add/")
        self.assertFalse(model_admin.has_add_permission(request))

    def test_order_filters_and_search_are_preserved(self):
        self.client.force_login(self.staff_user)
        response = self.client.get(
            reverse("orders_admin:list"),
            {"q": "Admin Panel Buyer", "payment": "pending"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.order.order_number)
        self.assertEqual(response.context["payment_status"], "pending")
