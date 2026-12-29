from decimal import Decimal

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from orders.models import Order, OrderStatusHistory
from shop.services.catalog import to_display_money


LOGIN_URL = "/admin/login/"
PAID_PROGRESS_STATUSES = (
    Order.Status.PROCESSING,
    Order.Status.PREPARING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
    Order.Status.CANCELLED,
)


def _paginate(request, queryset, per_page=15):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def _pagination_query(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _decorate_order(order):
    order.total_display = to_display_money(order.total_amount, order.currency_code)
    order.display_currency = (
        "تومان" if order.currency_code.upper() == "IRR" else order.currency_code
    )
    order.items_count = order.items.count()
    return order


def _order_queryset():
    return (
        Order.objects.select_related("user", "payment")
        .prefetch_related("items", "status_history")
        .order_by("-created_at")
    )


@staff_member_required(login_url=LOGIN_URL)
@require_GET
def dashboard(request):
    all_orders = Order.objects.all()
    paid_orders = all_orders.filter(payment_status=Order.PaymentStatus.PAID)
    revenue_rows = []
    for row in paid_orders.values("currency_code").annotate(total=Sum("total_amount")).order_by("currency_code"):
        currency_code = (row["currency_code"] or "IRR").upper()
        revenue_rows.append({
            "amount_display": to_display_money(row["total"] or Decimal("0"), currency_code),
            "currency_display": "تومان" if currency_code == "IRR" else currency_code,
        })
    recent_orders = list(_order_queryset()[:8])
    for order in recent_orders:
        _decorate_order(order)

    context = {
        "orders_total": all_orders.count(),
        "pending_payment_count": all_orders.filter(
            payment_status=Order.PaymentStatus.PENDING
        ).count(),
        "paid_count": paid_orders.count(),
        "processing_count": all_orders.filter(
            status__in=(Order.Status.PROCESSING, Order.Status.PREPARING)
        ).count(),
        "shipping_count": all_orders.filter(
            status=Order.Status.SHIPPED
        ).count(),
        "delivered_count": all_orders.filter(
            status=Order.Status.DELIVERED
        ).count(),
        "cancelled_count": all_orders.filter(
            status=Order.Status.CANCELLED
        ).count(),
        "revenue_rows": revenue_rows,
        "recent_orders": recent_orders,
    }
    return render(request, "orders/admin_panel/dashboard.html", context)


@staff_member_required(login_url=LOGIN_URL)
@require_GET
def order_list(request):
    queryset = _order_queryset()
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    payment_status = request.GET.get("payment", "")

    if query:
        queryset = queryset.filter(
            Q(order_number__icontains=query)
            | Q(full_name__icontains=query)
            | Q(phone__icontains=query)
            | Q(email__icontains=query)
            | Q(city__icontains=query)
            | Q(user__username__icontains=query)
        )
    if status in Order.Status.values:
        queryset = queryset.filter(status=status)
    else:
        status = ""
    if payment_status in Order.PaymentStatus.values:
        queryset = queryset.filter(payment_status=payment_status)
    else:
        payment_status = ""

    page_obj = _paginate(request, queryset)
    for order in page_obj.object_list:
        _decorate_order(order)

    return render(request, "orders/admin_panel/order_list.html", {
        "page_obj": page_obj,
        "q": query,
        "status": status,
        "payment_status": payment_status,
        "status_choices": Order.Status.choices,
        "payment_choices": Order.PaymentStatus.choices,
        "pagination_query": _pagination_query(request),
        "result_count": queryset.count(),
    })


@staff_member_required(login_url=LOGIN_URL)
@require_GET
def order_detail(request, pk):
    order = get_object_or_404(_order_queryset(), pk=pk)
    _decorate_order(order)
    for item in order.items.all():
        item.line_total_display = to_display_money(item.line_total, item.currency_code)
        item.display_currency = (
            "تومان" if item.currency_code.upper() == "IRR" else item.currency_code
        )

    if order.payment_status == Order.PaymentStatus.PAID:
        status_choices = [
            choice for choice in Order.Status.choices
            if choice[0] in PAID_PROGRESS_STATUSES
        ]
    elif order.status == Order.Status.PENDING_PAYMENT:
        status_choices = [
            choice for choice in Order.Status.choices
            if choice[0] in (Order.Status.PENDING_PAYMENT, Order.Status.CANCELLED)
        ]
    else:
        status_choices = [(Order.Status.CANCELLED, Order.Status.CANCELLED.label)]

    return render(request, "orders/admin_panel/order_detail.html", {
        "order": order,
        "status_choices": status_choices,
        "subtotal_display": to_display_money(order.subtotal, order.currency_code),
        "shipping_display": to_display_money(order.shipping_fee, order.currency_code),
        "discount_display": to_display_money(order.discount_amount, order.currency_code),
    })


@staff_member_required(login_url=LOGIN_URL)
@require_POST
@transaction.atomic
def update_order_status(request, pk):
    order = get_object_or_404(
        Order.objects.select_for_update().select_related("user"),
        pk=pk,
    )
    new_status = request.POST.get("status", "")
    note = request.POST.get("note", "").strip()[:500]

    if order.payment_status == Order.PaymentStatus.PAID:
        allowed_statuses = set(PAID_PROGRESS_STATUSES)
    elif order.status == Order.Status.PENDING_PAYMENT:
        allowed_statuses = {
            Order.Status.PENDING_PAYMENT,
            Order.Status.CANCELLED,
        }
    else:
        allowed_statuses = {Order.Status.CANCELLED}

    if new_status not in allowed_statuses:
        messages.error(
            request,
            "این تغییر وضعیت مجاز نیست. سفارش پرداخت‌نشده را نمی‌توان وارد مرحله ارسال یا پردازش کرد.",
        )
        return redirect("orders_admin:detail", pk=order.pk)

    if new_status == order.status:
        messages.info(request, "وضعیت سفارش تغییری نکرد.")
        return redirect("orders_admin:detail", pk=order.pk)

    previous_status = order.status
    order.status = new_status
    order.save(update_fields=["status", "updated_at"])
    OrderStatusHistory.objects.create(
        order=order,
        from_status=previous_status,
        to_status=new_status,
        note=note or "وضعیت سفارش توسط مدیر در پنل سفارش‌ها تغییر کرد.",
        changed_by=request.user,
    )
    messages.success(request, "وضعیت سفارش با موفقیت به‌روزرسانی شد.")
    return redirect("orders_admin:detail", pk=order.pk)
