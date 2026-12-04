"""Inventory helpers — stock adjustments with an audit trail."""

from django.db import transaction
from django.core.exceptions import ValidationError

from .models import Product, StockAdjustment


@transaction.atomic
def adjust_stock(product, delta, *, actor=None, reason=StockAdjustment.Reason.MANUAL, note=""):
    """Apply ``delta`` to ``product.stock`` and record a ``StockAdjustment``.

    Raises ``ValidationError`` if the resulting stock would be negative.
    """
    product = Product.objects.select_for_update().get(pk=product.pk)
    before = product.stock
    after = before + int(delta)
    if after < 0:
        raise ValidationError("Stock cannot be negative.")
    product.stock = after
    product.save(update_fields=["stock", "updated_at"])
    return StockAdjustment.objects.create(
        product=product,
        actor=actor,
        delta=int(delta),
        stock_before=before,
        stock_after=after,
        reason=reason,
        note=note or "",
    )
