import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from accounts.models import AddressFields, phone_validator

from .fsm import Event, State

# Persisted order states: every state except CART (q0 is not an order record).
ORDER_STATE_CHOICES = [(s.value, s.label) for s in State if s is not State.CART]
HISTORY_STATE_CHOICES = [(s.value, s.label) for s in State]
EVENT_CHOICES = [(e.value, e.value) for e in Event]

_ORDER_NUMBER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous chars


def generate_order_number():
    """``ORD-YYYYMMDD-XXXXXXXX`` with an unguessable random suffix."""
    suffix = "".join(secrets.choice(_ORDER_NUMBER_ALPHABET) for _ in range(8))
    return f"ORD-{timezone.now():%Y%m%d}-{suffix}"


class Order(AddressFields):
    """A finalized order. ``state`` is only ever changed via ``orders.services``."""

    number = models.CharField(
        max_length=24, unique=True, default=generate_order_number, editable=False
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders"
    )
    # editable=False keeps it out of every ModelForm/admin form by default.
    state = models.CharField(
        max_length=20,
        choices=ORDER_STATE_CHOICES,
        default=State.PENDING_PAYMENT.value,
        db_index=True,
        editable=False,
    )
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    recipient_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=32, validators=[phone_validator])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(total_amount__gte=0), name="order_total_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(state__in=[v for v, _ in ORDER_STATE_CHOICES]),
                name="order_state_valid",
            ),
        ]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return self.number

    @property
    def state_label(self):
        return State(self.state).label

    @property
    def is_final(self):
        return self.state in {State.COMPLETED.value, State.REFUNDED.value}


class OrderItem(models.Model):
    """A purchased line. Name/SKU/price are frozen at checkout time."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(
        "products.Product", on_delete=models.SET_NULL, null=True, blank=True
    )
    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    class Meta:
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1), name="orderitem_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0), name="orderitem_price_non_negative"
            ),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product_name}"

    @property
    def line_total(self):
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))


class OrderStatusHistory(models.Model):
    """Append-only audit trail of every accepted transition."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_history")
    from_state = models.CharField(max_length=20, choices=HISTORY_STATE_CHOICES)
    to_state = models.CharField(max_length=20, choices=HISTORY_STATE_CHOICES)
    event = models.CharField(max_length=20, choices=EVENT_CHOICES)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")
        verbose_name_plural = "order status history"

    def __str__(self):
        return f"{self.order.number}: {self.from_state} -[{self.event}]-> {self.to_state}"


class RejectedTransition(models.Model):
    """Audit log of transition attempts that the backend refused."""

    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rejected_transitions",
    )
    from_state = models.CharField(max_length=30)
    event = models.CharField(max_length=30)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    reason = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"rejected {self.event} in {self.from_state}: {self.reason}"
