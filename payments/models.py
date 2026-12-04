import uuid

from django.conf import settings
from django.db import models
from django.db.models import Case, F, Q, Value, When


def _new_reference(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:20].upper()}"


def new_payment_reference():
    return _new_reference("SIMPAY")


def new_refund_reference():
    return _new_reference("SIMREF")


class Payment(models.Model):
    """A payment attempt for an order.

    ``is_simulated`` records are NOT real financial transactions. No card data
    is ever collected or stored by this application.
    """

    class Method(models.TextChoices):
        SIMULATED_CARD = "SIMULATED_CARD", "Simulated card"
        SIMULATED_BANK = "SIMULATED_BANK", "Simulated bank transfer"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        FAILED = "FAILED", "Failed"
        REFUNDED = "REFUNDED", "Refunded"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=20, choices=Method.choices)
    provider = models.CharField(max_length=30, default="simulated")
    is_simulated = models.BooleanField(default=True)
    transaction_reference = models.CharField(
        max_length=64, unique=True, default=new_payment_reference
    )
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    failure_reason = models.CharField(max_length=300, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # At most one payment per order may hold the customer's money. Computed by
    # the database: the order id while the payment is settled, otherwise NULL
    # (NULLs never collide in a unique index). A generated column is used
    # instead of a conditional UniqueConstraint because MySQL/MariaDB do not
    # support those, and Django would silently skip the constraint there.
    settled_order_key = models.GeneratedField(
        expression=Case(
            When(Q(status__in=["SUCCESSFUL", "REFUNDED"]), then=F("order")),
            default=Value(None),
            output_field=models.BigIntegerField(null=True),
        ),
        output_field=models.BigIntegerField(null=True),
        db_persist=True,
        unique=True,
    )

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
        ]

    def __str__(self):
        return f"{self.transaction_reference} ({self.status})"

    @property
    def is_settled(self):
        return self.status in (self.Status.SUCCESSFUL, self.Status.REFUNDED)


class Refund(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        PROCESSING = "PROCESSING", "Processing"
        SUCCESSFUL = "SUCCESSFUL", "Successful"
        FAILED = "FAILED", "Failed"

    ACTIVE_STATUSES = ("REQUESTED", "PROCESSING", "SUCCESSFUL")

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="refunds")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    transaction_reference = models.CharField(max_length=64, unique=True, null=True, blank=True)
    failure_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    # A payment can have only one live or completed refund: this makes
    # repeated/duplicate refunds impossible at the database level. Same
    # generated-column technique as ``Payment.settled_order_key``.
    active_payment_key = models.GeneratedField(
        expression=Case(
            When(Q(status__in=["REQUESTED", "PROCESSING", "SUCCESSFUL"]), then=F("payment")),
            default=Value(None),
            output_field=models.BigIntegerField(null=True),
        ),
        output_field=models.BigIntegerField(null=True),
        db_persist=True,
        unique=True,
    )

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="refund_amount_positive"),
        ]

    def __str__(self):
        return f"Refund #{self.pk} for {self.order_id} ({self.status})"
