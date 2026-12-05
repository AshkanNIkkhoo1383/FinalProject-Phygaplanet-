from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from shop.services.catalog import to_display_money
from .models import Order


@require_GET
@login_required

def my_orders(request):
    queryset = Order.objects.filter(user=request.user).prefetch_related("items", "payment")
    page_obj = Paginator(queryset, 10).get_page(request.GET.get("page"))
    for order in page_obj.object_list:
        order.total_display = to_display_money(order.total_amount, order.currency_code)
        order.display_currency = "تومان" if order.currency_code.upper() == "IRR" else order.currency_code
    return render(request, "orders/my_orders.html", {"page_obj": page_obj})


@require_GET
def track_order(request, tracking_token):
    # The unguessable UUID acts as a private tracking link for guest checkouts.
    order = get_object_or_404(
        Order.objects.prefetch_related("items", "status_history").select_related("payment", "user"),
        tracking_token=tracking_token,
    )
    display_currency = "تومان" if order.currency_code.upper() == "IRR" else order.currency_code
    for item in order.items.all():
        item.line_total_display = to_display_money(item.line_total, item.currency_code)
        item.display_currency = "تومان" if item.currency_code.upper() == "IRR" else item.currency_code
    return render(request, "orders/order_detail.html", {
        "order": order,
        "display_currency": display_currency,
        "total_display": to_display_money(order.total_amount, order.currency_code),
        "subtotal_display": to_display_money(order.subtotal, order.currency_code),
        "shipping_display": to_display_money(order.shipping_fee, order.currency_code),
        "discount_display": to_display_money(order.discount_amount, order.currency_code),
    })
