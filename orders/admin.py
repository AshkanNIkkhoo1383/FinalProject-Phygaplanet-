from django.contrib import admin
from .models import Order, OrderItem, Payment, OrderStatusHistory


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = (
        "product", "product_name", "sku", "product_type", "quantity",
        "unit_price", "line_total", "currency_code",
    )


class PaymentInline(admin.StackedInline):
    model = Payment
    extra = 0
    can_delete = False
    readonly_fields = (
        "provider", "status", "amount", "currency_code", "transaction_reference",
        "is_test", "description", "raw_response", "paid_at", "created_at",
    )
    max_num = 1


class OrderStatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ("from_status", "to_status", "note", "changed_by", "created_at")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "order_number", "full_name", "phone", "total_amount", "currency_code",
        "status", "payment_status", "created_at",
    )
    list_filter = ("status", "payment_status", "payment_method", "created_at")
    search_fields = ("order_number", "full_name", "phone", "user__username", "user__email")
    readonly_fields = (
        "order_number", "tracking_token", "checkout_key", "session_key", "subtotal",
        "shipping_fee", "discount_amount", "total_amount", "paid_at", "created_at", "updated_at",
    )
    inlines = (OrderItemInline, PaymentInline, OrderStatusHistoryInline)
    fieldsets = (
        ("شناسه سفارش", {"fields": ("order_number", "tracking_token", "checkout_key", "user", "session_key")}),
        ("گیرنده", {"fields": ("full_name", "phone", "email", "city", "address", "postal_code", "customer_note")}),
        ("مبالغ", {"fields": ("currency_code", "subtotal", "shipping_fee", "discount_amount", "total_amount")}),
        ("وضعیت", {"fields": ("status", "payment_status", "payment_method", "paid_at", "created_at", "updated_at")}),
    )

    def save_model(self, request, obj, form, change):
        old_status = None
        if change:
            old_status = Order.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
        super().save_model(request, obj, form, change)
        if change and old_status and old_status != obj.status:
            OrderStatusHistory.objects.create(
                order=obj,
                from_status=old_status,
                to_status=obj.status,
                note="وضعیت توسط مدیر در پنل مدیریت تغییر کرد.",
                changed_by=request.user,
            )
