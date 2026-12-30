from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.core.paginator import Paginator
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from shop.services.catalog import to_display_money
from .models import Order
from .services.checkout import OrderCreationError, pay_order_with_test_payment


def _can_manage_order_payment(request, order):
    if request.user.is_authenticated and order.user_id == request.user.pk:
        return True
    return bool(
        order.user_id is None
        and order.session_key
        and request.session.session_key
        and order.session_key == request.session.session_key
    )


@require_GET
@login_required

def my_orders(request):
    queryset = Order.objects.filter(user=request.user).prefetch_related("items", "payment")
    page_obj = Paginator(queryset, 10).get_page(request.GET.get("page"))
    for order in page_obj.object_list:
        order.total_display = to_display_money(order.total_amount, order.currency_code)
        order.display_currency = "تومان" if order.currency_code.upper() == "IRR" else order.currency_code
    return render(request, "orders/my_orders.html", {
        "page_obj": page_obj,
        "orders_total": queryset.count(),
        "pending_payment_count": queryset.filter(
            payment_status=Order.PaymentStatus.PENDING
        ).count(),
        "paid_count": queryset.filter(
            payment_status=Order.PaymentStatus.PAID
        ).count(),
    })


@require_GET
def track_order(request, tracking_token):
    # The unguessable UUID acts as a private tracking link for guest checkouts.
    order = get_object_or_404(
        Order.objects.prefetch_related("items", "status_history").select_related("payment", "user"),
        tracking_token=tracking_token,
    )
    can_pay = (
        _can_manage_order_payment(request, order)
        and order.status == Order.Status.PENDING_PAYMENT
        and order.payment_status == Order.PaymentStatus.PENDING
    )
    display_currency = "تومان" if order.currency_code.upper() == "IRR" else order.currency_code
    for item in order.items.all():
        item.line_total_display = to_display_money(item.line_total, item.currency_code)
        item.display_currency = "تومان" if item.currency_code.upper() == "IRR" else item.currency_code
    return render(request, "orders/order_detail.html", {
        "order": order,
        "can_pay": can_pay,
        "display_currency": display_currency,
        "total_display": to_display_money(order.total_amount, order.currency_code),
        "subtotal_display": to_display_money(order.subtotal, order.currency_code),
        "shipping_display": to_display_money(order.shipping_fee, order.currency_code),
        "discount_display": to_display_money(order.discount_amount, order.currency_code),
    })



@require_POST
def pay_test_order(request, tracking_token):
    order = get_object_or_404(Order, tracking_token=tracking_token)
    if not _can_manage_order_payment(request, order):
        return HttpResponseForbidden(
            "برای پرداخت این سفارش باید با همان حساب یا نشست ثبت‌کننده سفارش وارد شده باشی."
        )

    try:
        paid_order = pay_order_with_test_payment(
            order,
            changed_by=request.user if request.user.is_authenticated else None,
        )
    except (OrderCreationError, ImproperlyConfigured) as exc:
        messages.error(request, str(exc))
    else:
        if paid_order.payment_status == Order.PaymentStatus.PAID:
            messages.success(request, "پرداخت آزمایشی با موفقیت ثبت شد؛ هیچ تراکنش بانکی واقعی انجام نشده است.")
        else:
            messages.error(request, "پرداخت آزمایشی تکمیل نشد.")

    return redirect("orders:track", tracking_token=tracking_token)
