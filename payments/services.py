"""Payment and refund workflows.

Follows the locking protocol documented in ``orders.services``: lock the order
first, then payment/refund rows. Result-application functions are idempotent so
duplicate provider callbacks and repeated clicks cannot double-apply.
"""

import logging

from django.db import transaction
from django.utils import timezone

from core.permissions import is_administrator
from orders.fsm import Event, State
from orders.models import RejectedTransition
from orders.services import (
    apply_transition,
    lock_order,
    persist_rejections,
)

from .gateway import get_gateway
from .models import Payment, Refund

logger = logging.getLogger("payments")


class PaymentError(Exception):
    """Payment operation refused; message is safe to show to users."""


class RefundError(Exception):
    """Refund operation refused; message is safe to show to users."""


def _real_user(user):
    return user if getattr(user, "pk", None) else None


# --- Payments ------------------------------------------------------------------


def start_payment(order, *, user, method):
    """Create (or reuse) the PENDING payment for an order awaiting payment."""
    if method not in Payment.Method.values:
        raise PaymentError("Choose a valid payment method.")
    with transaction.atomic():
        locked = lock_order(order.pk)
        if locked.user_id != user.pk:
            raise PaymentError("You may not pay for this order.")
        if locked.state != State.PENDING_PAYMENT.value:
            raise PaymentError("This order is not awaiting payment.")
        if locked.payments.filter(
            status__in=[Payment.Status.SUCCESSFUL, Payment.Status.REFUNDED]
        ).exists():
            raise PaymentError("This order has already been paid.")
        payment = locked.payments.select_for_update().filter(status=Payment.Status.PENDING).first()
        if payment is None:
            payment = Payment.objects.create(
                order=locked,
                amount=locked.total_amount,
                method=method,
                provider="simulated",
                is_simulated=True,
            )
        elif payment.method != method:
            payment.method = method
            payment.save(update_fields=["method", "updated_at"])
    return payment


@persist_rejections
def apply_payment_result(reference, *, success, failure_reason="", actor=None):
    """Record a *server-verified* payment outcome. Idempotent.

    Returns ``(payment, applied)``; ``applied`` is False when the payment had
    already been resolved (duplicate callback) and nothing was changed.
    This is the only function that may move an order PENDING_PAYMENT -> PAID.
    """
    try:
        known = Payment.objects.get(transaction_reference=reference)
    except Payment.DoesNotExist:
        raise PaymentError("Unknown payment reference.") from None

    with transaction.atomic():
        order = lock_order(known.order_id)
        payment = Payment.objects.select_for_update().get(pk=known.pk)
        if payment.status != Payment.Status.PENDING:
            logger.info(
                "Ignoring duplicate result for payment %s (already %s)",
                payment.transaction_reference,
                payment.status,
            )
            return payment, False

        if not success:
            payment.status = Payment.Status.FAILED
            payment.failure_reason = failure_reason[:300]
            payment.save(update_fields=["status", "failure_reason", "updated_at"])
            logger.info("Payment %s failed: %s", payment.transaction_reference, failure_reason)
            return payment, True

        if order.state == State.PENDING_PAYMENT.value:
            payment.status = Payment.Status.SUCCESSFUL
            payment.paid_at = timezone.now()
            payment.save(update_fields=["status", "paid_at", "updated_at"])
            apply_transition(
                order,
                Event.PAYMENT,
                actor=_real_user(actor),
                note=f"Payment {payment.transaction_reference} verified",
            )
        elif order.state == State.CANCELLED.value:
            # Money arrived after the order was cancelled. The FSM has no
            # (CANCELLED, payment) edge, so record the rejection, keep the
            # payment record truthful and open the refund the customer is owed.
            payment.status = Payment.Status.SUCCESSFUL
            payment.paid_at = timezone.now()
            payment.save(update_fields=["status", "paid_at", "updated_at"])
            RejectedTransition.objects.create(
                order=order,
                from_state=order.state,
                event=Event.PAYMENT.value,
                actor=_real_user(actor),
                reason="Payment received after cancellation; refund opened.",
            )
            logger.warning(
                "Late payment %s for cancelled order %s; opening refund",
                payment.transaction_reference,
                order.number,
            )
            open_refund_if_paid(
                order, requested_by=None, reason="Payment received after cancellation"
            )
        else:
            logger.error(
                "Payment %s verified for order %s in unexpected state %s",
                payment.transaction_reference,
                order.number,
                order.state,
            )
            raise PaymentError("This order can no longer accept a payment.")
    return payment, True


def simulate_payment(order, *, user, method, simulate_success):
    """Run the clearly-labelled simulated payment flow for the order owner."""
    gateway = get_gateway()
    payment = start_payment(order, user=user, method=method)
    result = gateway.charge(payment, simulate_success=simulate_success)
    payment, _ = apply_payment_result(
        payment.transaction_reference,
        success=result.success,
        failure_reason=result.message,
        actor=user,
    )
    return payment


# --- Refunds -------------------------------------------------------------------


def _active_refund(payment):
    return payment.refunds.filter(status__in=Refund.ACTIVE_STATUSES).first()


def open_refund_if_paid(order, *, requested_by, reason):
    """Open a REQUESTED refund when the order holds a settled payment.

    Never creates one for unpaid orders. Must run inside ``atomic`` with
    ``order`` locked. Returns the refund or ``None``.
    """
    payment = order.payments.select_for_update().filter(status=Payment.Status.SUCCESSFUL).first()
    if payment is None:
        return None
    existing = _active_refund(payment)
    if existing is not None:
        return existing
    return Refund.objects.create(
        order=order,
        payment=payment,
        amount=payment.amount,
        reason=reason[:500],
        requested_by=_real_user(requested_by),
    )


def request_refund(order, *, user, reason):
    """Customer asks for a refund of a cancelled, paid order."""
    with transaction.atomic():
        locked = lock_order(order.pk)
        if locked.user_id != user.pk:
            raise RefundError("You may not request a refund for this order.")
        if locked.state != State.CANCELLED.value:
            raise RefundError(
                "Refunds can only be requested for cancelled orders. "
                "Cancel the order first if it is still eligible."
            )
        payment = (
            locked.payments.select_for_update().filter(status=Payment.Status.SUCCESSFUL).first()
        )
        if payment is None:
            raise RefundError("This order was never paid, so there is nothing to refund.")
        if _active_refund(payment) is not None:
            raise RefundError("A refund for this order is already in progress or completed.")
        return Refund.objects.create(
            order=locked,
            payment=payment,
            amount=payment.amount,
            reason=reason[:500],
            requested_by=user,
        )


def _require_refund_admin(actor):
    if not is_administrator(actor, "payments.change_refund"):
        raise RefundError("Only administrators may process refunds.")


def start_refund_processing(refund, *, actor):
    """REQUESTED -> PROCESSING."""
    _require_refund_admin(actor)
    with transaction.atomic():
        lock_order(refund.order_id)
        locked = Refund.objects.select_for_update().get(pk=refund.pk)
        if locked.status != Refund.Status.REQUESTED:
            raise RefundError(f"Refund is {locked.get_status_display().lower()}, not requested.")
        locked.status = Refund.Status.PROCESSING
        locked.processed_by = actor
        locked.save(update_fields=["status", "processed_by", "updated_at"])
    return locked


@persist_rejections
def complete_refund(refund, *, actor, simulate_success):
    """PROCESSING -> SUCCESSFUL/FAILED; success also moves the order to REFUNDED.

    The order is marked REFUNDED only here, after the refund result has been
    verified server-side, and only if the refund is still PROCESSING (so a
    refund can never be applied twice).
    """
    _require_refund_admin(actor)
    gateway = get_gateway()
    current = Refund.objects.get(pk=refund.pk)
    if current.status != Refund.Status.PROCESSING:
        raise RefundError(f"Refund is {current.get_status_display().lower()}, not processing.")
    # Provider call happens outside the DB lock. A real gateway must be called
    # with an idempotency key derived from the refund id.
    result = gateway.refund(current, simulate_success=simulate_success)

    with transaction.atomic():
        order = lock_order(current.order_id)
        locked = Refund.objects.select_for_update().get(pk=current.pk)
        if locked.status != Refund.Status.PROCESSING:
            raise RefundError("This refund was already completed.")
        payment = Payment.objects.select_for_update().get(pk=locked.payment_id)
        locked.processed_by = actor
        locked.completed_at = timezone.now()
        if result.success:
            locked.status = Refund.Status.SUCCESSFUL
            locked.transaction_reference = result.reference
            locked.save()
            payment.status = Payment.Status.REFUNDED
            payment.save(update_fields=["status", "updated_at"])
            apply_transition(
                order,
                Event.REFUND,
                actor=actor,
                note=f"Refund {result.reference} verified",
            )
        else:
            locked.status = Refund.Status.FAILED
            locked.failure_reason = result.message[:300]
            locked.save()
    return locked


def retry_refund(refund, *, actor):
    """Open a fresh refund request after a FAILED one."""
    _require_refund_admin(actor)
    with transaction.atomic():
        order = lock_order(refund.order_id)
        failed = Refund.objects.select_for_update().get(pk=refund.pk)
        if failed.status != Refund.Status.FAILED:
            raise RefundError("Only failed refunds can be retried.")
        payment = Payment.objects.select_for_update().get(pk=failed.payment_id)
        if payment.status != Payment.Status.SUCCESSFUL or order.state != State.CANCELLED.value:
            raise RefundError("This order is not eligible for a refund.")
        if _active_refund(payment) is not None:
            raise RefundError("Another refund is already in progress.")
        return Refund.objects.create(
            order=order,
            payment=payment,
            amount=payment.amount,
            reason=failed.reason,
            requested_by=failed.requested_by,
        )
