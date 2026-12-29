from contextlib import contextmanager
from contextvars import ContextVar

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from shop.models import Product

from .manager import ShopMemoryManager


_PRODUCT_MEMORY_SYNC_ENABLED = ContextVar(
    "shop_memory_product_sync_enabled",
    default=True,
)


@contextmanager
def suspend_product_memory_sync():
    token = _PRODUCT_MEMORY_SYNC_ENABLED.set(False)
    try:
        yield
    finally:
        _PRODUCT_MEMORY_SYNC_ENABLED.reset(token)


@receiver(post_save, sender=Product)
def sync_product_memory(sender, instance, created, **kwargs):
    if not _PRODUCT_MEMORY_SYNC_ENABLED.get():
        return

    product_id = instance.pk
    transaction.on_commit(
        lambda: ShopMemoryManager.sync_product(product_id=product_id)
    )
