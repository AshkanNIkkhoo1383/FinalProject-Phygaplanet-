from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from shop.models import Product, ProductInteraction
from orders.models import Order, OrderItem, OrderStatusHistory
from orders.services.test_payment import TestPaymentService


class OrderCreationError(Exception):
    """A safe, user-displayable checkout/order validation error."""


@transaction.atomic
def create_order_from_checkout(*, request, buyer_data, items, subtotal_raw, currency_code):
    """Adapter called by shop.services.checkout through SHOP_ORDER_CREATOR.

    Prices and stock are checked again from the database. The values posted by
    localStorage are never trusted. Payment is simulated and is always clearly
    marked as a test payment.
    """
    checkout_key = buyer_data.get("checkout_key")
    if checkout_key:
        existing = Order.objects.filter(checkout_key=checkout_key).first()
        if existing:
            same_user = bool(request.user.is_authenticated and existing.user_id == request.user.pk)
            same_session = bool(existing.session_key and existing.session_key == request.session.session_key)
            if same_user or same_session:
                return existing
            raise OrderCreationError("این درخواست پرداخت قبلاً استفاده شده است. صفحه را تازه‌سازی کن.")

    if buyer_data.get("payment_method") != "test":
        raise OrderCreationError("روش پرداخت انتخاب‌شده در نسخه آزمایشی پشتیبانی نمی‌شود.")

    if not items:
        raise OrderCreationError("سبد خرید خالی است.")

    if not request.session.session_key:
        request.session.create()

    product_ids = [int(item["product_id"]) for item in items]
    locked_products = {
        product.pk: product
        for product in Product.objects.select_for_update().select_related("category")
        .filter(pk__in=product_ids).order_by("pk")
    }

    prepared = []
    calculated_subtotal = Decimal("0")
    currency_set = set()
    for item in items:
        product_id = int(item["product_id"])
        quantity = int(item["quantity"])
        product = locked_products.get(product_id)
        if product is None or product.status != "published" or not product.category.is_active:
            raise OrderCreationError("یکی از کالاها دیگر برای خرید فعال نیست. سبد را دوباره بررسی کن.")
        if quantity < 1 or quantity > 50:
            raise OrderCreationError("تعداد درخواستی یکی از کالاها معتبر نیست.")
        if not product.allow_backorder and quantity > product.stock_quantity:
            raise OrderCreationError(f"موجودی «{product.name}» کافی نیست.")

        current_price = Decimal(product.current_price)
        submitted_price = Decimal(item["unit_price"])
        if current_price != submitted_price:
            raise OrderCreationError(f"قیمت «{product.name}» تغییر کرده است. سبد را تازه‌سازی و دوباره بررسی کن.")

        line_total = current_price * quantity
        currency = (product.currency_code or "IRR").upper()
        currency_set.add(currency)
        calculated_subtotal += line_total
        prepared.append({"product": product, "quantity": quantity, "unit_price": current_price, "line_total": line_total})

    if len(currency_set) != 1 or next(iter(currency_set)) != (currency_code or "").upper():
        raise OrderCreationError("واحد پول سبد خرید تغییر کرده است. لطفاً دوباره تلاش کن.")
    if calculated_subtotal != Decimal(subtotal_raw):
        raise OrderCreationError("مبلغ سبد خرید تغییر کرده است. لطفاً دوباره بررسی کن.")

    shipping_fee = Decimal("0")  # Test version: shipping is not calculated yet.
    discount_amount = Decimal("0")
    total_amount = calculated_subtotal + shipping_fee - discount_amount
    user = request.user if request.user.is_authenticated else None

    order = Order.objects.create(
        checkout_key=checkout_key,
        user=user,
        session_key=request.session.session_key or "",
        full_name=buyer_data["full_name"],
        phone=buyer_data["phone"],
        email=(getattr(user, "email", "") if user else ""),
        city=buyer_data["city"],
        address=buyer_data["address"],
        postal_code=buyer_data.get("postal_code", ""),
        customer_note=buyer_data.get("note", ""),
        currency_code=next(iter(currency_set)),
        subtotal=calculated_subtotal,
        shipping_fee=shipping_fee,
        discount_amount=discount_amount,
        total_amount=total_amount,
        status=Order.Status.PENDING_PAYMENT,
        payment_status=Order.PaymentStatus.PENDING,
        payment_method="test",
    )

    OrderStatusHistory.objects.create(
        order=order, from_status="", to_status=Order.Status.PENDING_PAYMENT,
        note="سفارش ایجاد شد و در انتظار پرداخت آزمایشی بود."
    )

    for row in prepared:
        product = row["product"]
        quantity = row["quantity"]
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            product_slug=product.slug,
            sku=product.sku,
            product_type=product.product_type,
            artist_name=product.artist_name,
            album_name=product.album_name,
            quantity=quantity,
            unit_price=row["unit_price"],
            line_total=row["line_total"],
            currency_code=product.currency_code,
        )

    # Test-only payment: create a clearly-labelled simulation record.
    payment = TestPaymentService.complete(order)
    if payment.status != payment.Status.SUCCEEDED:
        order.payment_status = Order.PaymentStatus.FAILED
        order.save(update_fields=["payment_status", "updated_at"])
        raise OrderCreationError("پرداخت آزمایشی ناموفق بود.")

    # Reduce stock only after the simulated payment succeeded.
    for row in prepared:
        product = row["product"]
        quantity = row["quantity"]
        product.stock_quantity = max(0, product.stock_quantity - quantity)
        product.purchase_count += quantity
        product.save(update_fields=["stock_quantity", "purchase_count", "updated_at"])
        ProductInteraction.objects.create(
            user=user,
            product=product,
            event_type="purchase",
            source="direct",
            session_key=request.session.session_key or "",
            quantity=quantity,
            price_at_event=row["unit_price"],
            metadata={"order_number": order.order_number, "payment_mode": "test"},
        )

    previous_status = order.status
    order.status = Order.Status.PROCESSING
    order.payment_status = Order.PaymentStatus.PAID
    order.paid_at = timezone.now()
    order.save(update_fields=["status", "payment_status", "paid_at", "updated_at"])
    OrderStatusHistory.objects.create(
        order=order,
        from_status=previous_status,
        to_status=Order.Status.PROCESSING,
        note="پرداخت آزمایشی با موفقیت شبیه‌سازی شد؛ سفارش وارد مرحله پردازش شد.",
    )
    return order
