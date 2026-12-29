from django import forms
from django.contrib import admin
from django.utils.html import format_html

from shop.services.catalog import to_display_money

from .models import Order, OrderItem, OrderStatusHistory, Payment


PAID_ORDER_STATUSES = (
    Order.Status.PROCESSING,
    Order.Status.PREPARING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
    Order.Status.CANCELLED,
)


class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        status_field = self.fields.get("status")
        if not status_field or not self.instance.pk:
            return

        if self.instance.payment_status == Order.PaymentStatus.PAID:
            allowed = set(PAID_ORDER_STATUSES)
        elif self.instance.status == Order.Status.PENDING_PAYMENT:
            allowed = {Order.Status.PENDING_PAYMENT, Order.Status.CANCELLED}
        else:
            allowed = {Order.Status.CANCELLED}

        status_field.choices = [
            (value, label)
            for value, label in Order.Status.choices
            if value in allowed
        ]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = (
        "product", "product_name", "product_slug", "sku", "product_type",
        "artist_name", "album_name", "quantity", "unit_price",
        "line_total", "currency_code",
    )


class PaymentInline(admin.StackedInline):
    model = Payment
    extra = 0
    can_delete = False
    max_num = 1
    readonly_fields = (
        "provider", "status", "amount", "currency_code",
        "transaction_reference", "is_test", "description",
        "raw_response", "paid_at", "created_at",
    )


class OrderStatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ("from_status", "to_status", "note", "changed_by", "created_at")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    list_display = (
        "order_number", "customer_display", "total_display",
        "status_badge", "payment_badge", "created_at",
    )
    list_display_links = ("order_number",)
    list_filter = ("status", "payment_status", "payment_method", "created_at")
    search_fields = (
        "order_number", "full_name", "phone", "email",
        "user__username", "user__email", "items__product_name",
    )
    list_select_related = ("user", "payment")
    date_hierarchy = "created_at"
    list_per_page = 25
    show_full_result_count = False
    save_on_top = True
    inlines = (OrderItemInline, PaymentInline, OrderStatusHistoryInline)
    readonly_fields = (
        "order_number", "tracking_token", "checkout_key", "session_key",
        "payment_status", "payment_method", "currency_code", "subtotal",
        "shipping_fee", "discount_amount", "total_amount", "paid_at",
        "created_at", "updated_at",
    )
    fieldsets = (
        ("شناسه سفارش", {
            "fields": ("order_number", "tracking_token", "checkout_key", "user", "session_key")
        }),
        ("گیرنده و تحویل", {
            "fields": ("full_name", "phone", "email", "city", "address", "postal_code", "customer_note")
        }),
        ("مبالغ سفارش", {
            "fields": ("currency_code", "subtotal", "shipping_fee", "discount_amount", "total_amount")
        }),
        ("وضعیت و پرداخت", {
            "fields": ("status", "payment_status", "payment_method", "paid_at", "created_at", "updated_at")
        }),
    )

    @admin.display(description="مشتری", ordering="full_name")
    def customer_display(self, obj):
        return format_html(
            '<strong>{}</strong><br><span class="order-admin-subtle">{}</span>',
            obj.full_name,
            obj.phone,
        )

    @admin.display(description="مبلغ سفارش", ordering="total_amount")
    def total_display(self, obj):
        amount = to_display_money(obj.total_amount, obj.currency_code)
        currency = "تومان" if obj.currency_code.upper() == "IRR" else obj.currency_code
        return format_html(
            '<strong class="order-admin-amount">{} <small>{}</small></strong>',
            amount,
            currency,
        )

    @admin.display(description="وضعیت سفارش", ordering="status")
    def status_badge(self, obj):
        return format_html(
            '<span class="order-admin-badge order-admin-status-{}">{}</span>',
            obj.status,
            obj.get_status_display(),
        )

    @admin.display(description="وضعیت پرداخت", ordering="payment_status")
    def payment_badge(self, obj):
        return format_html(
            '<span class="order-admin-badge order-admin-payment-{}">{}</span>',
            obj.payment_status,
            obj.get_payment_status_display(),
        )

    def save_model(self, request, obj, form, change):
        old_status = None
        if change:
            old_status = (
                Order.objects.filter(pk=obj.pk)
                .values_list("status", flat=True)
                .first()
            )

        super().save_model(request, obj, form, change)

        if change and old_status and old_status != obj.status:
            OrderStatusHistory.objects.create(
                order=obj,
                from_status=old_status,
                to_status=obj.status,
                note="وضعیت توسط مدیر در Django Admin تغییر کرد.",
                changed_by=request.user,
            )

    def has_add_permission(self, request):
        # Orders must be created through the validated checkout flow.
        return False

    def has_delete_permission(self, request, obj=None):
        # Keep order, payment and tracking history intact.
        return False

    class Media:
        css = {"all": ("orders/css/orders-admin.css",)}


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_reference", "order", "provider", "status",
        "amount", "currency_code", "is_test", "paid_at",
    )
    list_filter = ("provider", "status", "is_test", "created_at")
    search_fields = ("transaction_reference", "order__order_number", "order__phone")
    list_select_related = ("order",)
    date_hierarchy = "created_at"
    readonly_fields = tuple(field.name for field in Payment._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    class Media:
        css = {"all": ("orders/css/orders-admin.css",)}


@admin.register(OrderStatusHistory)
class OrderStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("order", "from_status", "to_status", "changed_by", "created_at")
    list_filter = ("to_status", "created_at")
    search_fields = ("order__order_number", "order__full_name", "note", "changed_by__username")
    list_select_related = ("order", "changed_by")
    date_hierarchy = "created_at"
    readonly_fields = tuple(field.name for field in OrderStatusHistory._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    class Media:
        css = {"all": ("orders/css/orders-admin.css",)}
