from orders.models import Order


PAID_ORDER_STATUS_TRANSITIONS = {
    Order.Status.PROCESSING: (
        Order.Status.PROCESSING,
        Order.Status.PREPARING,
    ),
    Order.Status.PREPARING: (
        Order.Status.PREPARING,
        Order.Status.SHIPPED,
    ),
    Order.Status.SHIPPED: (
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
    ),
    Order.Status.DELIVERED: (Order.Status.DELIVERED,),
    Order.Status.CANCELLED: (Order.Status.CANCELLED,),
}


def allowed_order_statuses(order):
    """Return safe status choices based on payment and current fulfillment state."""
    if order.payment_status != Order.PaymentStatus.PAID:
        if order.status == Order.Status.PENDING_PAYMENT:
            return (
                Order.Status.PENDING_PAYMENT,
                Order.Status.CANCELLED,
            )
        return (order.status,)

    return PAID_ORDER_STATUS_TRANSITIONS.get(order.status, (order.status,))
