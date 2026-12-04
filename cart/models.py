from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q


class Cart(models.Model):
    """Persistent shopping cart (state q0). It is NOT an order."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Cart of {self.user.get_username()}"

    @property
    def total(self):
        return sum((item.subtotal for item in self.items.all()), Decimal("0.00"))


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("products.Product", on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(
                fields=["cart", "product"], name="cartitem_unique_product_per_cart"
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="cartitem_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product.name}"

    @property
    def unit_price(self):
        # Always the current catalogue price; the price is frozen at checkout.
        return self.product.price

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    @property
    def problem(self):
        """Why this line cannot currently be purchased, or ``None``."""
        product = self.product
        if not (product.is_active and product.category.is_active):
            return "This product is no longer available."
        if product.stock <= 0:
            return "Out of stock."
        if self.quantity > product.stock:
            return f"Only {product.stock} left in stock."
        return None
