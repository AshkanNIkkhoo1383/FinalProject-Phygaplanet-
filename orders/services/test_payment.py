import uuid
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from orders.models import Payment


class TestPaymentService:
    """A local-only fake payment. It never contacts a bank or moves real money."""

    @staticmethod
    def complete(order):
        if not settings.DEBUG and not getattr(settings, "ORDERS_ALLOW_TEST_PAYMENT_IN_PRODUCTION", False):
            raise ImproperlyConfigured(
                "Test payments are disabled when DEBUG is False. Configure a real provider before production."
            )

        paid_at = timezone.now()
        reference = f"TEST-{uuid.uuid4().hex[:16].upper()}"
        return Payment.objects.create(
            order=order,
            provider=Payment.Provider.TEST,
            status=Payment.Status.SUCCEEDED,
            amount=order.total_amount,
            currency_code=order.currency_code,
            transaction_reference=reference,
            is_test=True,
            description="پرداخت آزمایشی؛ هیچ تراکنش بانکی انجام نشده است.",
            raw_response={"mode": "simulation", "result": "success"},
            paid_at=paid_at,
        )
