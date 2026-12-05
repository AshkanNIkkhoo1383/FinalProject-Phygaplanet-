from decimal import Decimal
from django.test import TestCase, override_settings
from django.core.exceptions import ImproperlyConfigured
from orders.models import Order, Payment
from orders.services.test_payment import TestPaymentService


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
