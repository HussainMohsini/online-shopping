"""Order business logic: checkout, FSM transitions, cancellation.

Concurrency/locking protocol (shared with ``payments.services``)
----------------------------------------------------------------
Always lock the ``Order`` row first (``select_for_update``), then any payment
or refund rows of that order. A single global order of locks prevents
deadlocks. Stock is changed only with conditional ``UPDATE ... WHERE
stock >= qty`` statements, which cannot oversell even without row locks.

Rejection logging
-----------------
Rejected transitions raise ``TransitionRejected`` inside an ``atomic`` block,
which rolls the block back. The public entry points are decorated with
``persist_rejections`` so the audit row is written *after* that rollback.
Call them outside of an enclosing ``atomic`` block (views do), otherwise the
row would be rolled back together with the outer transaction. Every rejection
is also written to the ``orders.fsm`` logger, which is unaffected by rollbacks.
"""

import logging
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.permissions import is_administrator
from payments.models import Payment, Refund
from products.models import Product

from . import fsm
from .fsm import Event, State
from .models import (
    Order,
    OrderItem,
    OrderStatusHistory,
    RejectedTransition,
)

logger = logging.getLogger("orders.fsm")

# Cancellation policy -------------------------------------------------------
# Customers may cancel before the administrator confirms the order. After
# confirmation (CONFIRMED) only an administrator may cancel, before delivery.
# Final/delivered orders are never cancellable (the FSM has no such edge).
CUSTOMER_CANCELLABLE_STATES = frozenset({State.PENDING_PAYMENT.value, State.PAID.value})

# Events an administrator may trigger directly through ``transition_order``.
# ORDER, PAYMENT and REFUND are only produced by checkout / payment services,
# and CANCEL by ``cancel_order`` (which also restores stock and opens refunds).
STAFF_DIRECT_EVENTS = frozenset({Event.CONFIRM, Event.RECEIVE})


class TransitionRejected(Exception):
    """A state change was refused. ``reason`` is safe to show to users."""

    def __init__(self, reason, *, order_id=None, from_state="", event="", actor=None):
        super().__init__(reason)
        self.reason = reason
        self.order_id = order_id
        self.from_state = str(from_state)
        self.event = str(event)
        self.actor_id = getattr(actor, "pk", None)


class CheckoutError(Exception):
    """Checkout failed; ``messages`` are safe to show to users."""

    def __init__(self, messages):
        if isinstance(messages, str):
            messages = [messages]
        self.messages = list(messages)
        super().__init__("; ".join(self.messages))


# --- Rejection audit ---------------------------------------------------------


def record_rejection(exc):
    logger.warning(
        "Rejected transition: order_id=%s state=%s event=%s actor_id=%s reason=%s",
        exc.order_id,
        exc.from_state,
        exc.event,
        exc.actor_id,
        exc.reason,
    )
    RejectedTransition.objects.create(
        order_id=exc.order_id,
        from_state=exc.from_state[:30],
        event=exc.event[:30],
        actor_id=exc.actor_id,
        reason=exc.reason[:500],
    )


def persist_rejections(func):
    """Persist ``TransitionRejected`` audit rows after the failed block rolls back."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except TransitionRejected as exc:
            record_rejection(exc)
            raise

    return wrapper


# --- FSM core ------------------------------------------------------------------


def lock_order(order_pk):
    """Re-read the order with a row lock. Must run inside ``atomic``."""
    return Order.objects.select_for_update().get(pk=order_pk)


def _guard_payment(order):
    if not order.payments.filter(status=Payment.Status.SUCCESSFUL).exists():
        return "No verified successful payment exists for this order."
    return None


def _guard_refund(order):
    if not order.refunds.filter(status=Refund.Status.SUCCESSFUL).exists():
        return "No verified successful refund exists for this order."
    return None


# Guards add business conditions on top of the pure automaton.
_GUARDS = {Event.PAYMENT: _guard_payment, Event.REFUND: _guard_refund}


def apply_transition(order, event, *, actor=None, note=""):
    """Validate and apply one FSM step to a *locked* order.

    Raises ``TransitionRejected`` (nothing is written) when the automaton does
    not accept ``event`` in the order's current state or a guard fails. Must be
    called inside ``transaction.atomic`` with ``order`` from ``lock_order``.
    """
    from_state = order.state
    ctx = {"order_id": order.pk, "from_state": from_state, "event": event, "actor": actor}
    try:
        to_state = fsm.next_state(from_state, event)
    except fsm.InvalidTransition as exc:
        raise TransitionRejected(str(exc), **ctx) from exc
    guard = _GUARDS.get(Event(event))
    if guard is not None:
        reason = guard(order)
        if reason:
            raise TransitionRejected(reason, **ctx)

    order.state = to_state.value
    order.save(update_fields=["state", "updated_at"])
    OrderStatusHistory.objects.create(
        order=order,
        from_state=from_state,
        to_state=to_state.value,
        event=Event(event).value,
        actor=actor if getattr(actor, "pk", None) else None,
        note=note[:500],
    )
    logger.info(
        "Order %s: %s -[%s]-> %s (actor_id=%s)",
        order.number,
        from_state,
        Event(event).value,
        to_state.value,
        ctx["actor"].pk if getattr(actor, "pk", None) else None,
    )
    return order


def _is_administrator(actor):
    return is_administrator(actor, "orders.change_order")


@persist_rejections
def transition_order(order, event, *, actor, expected_state=None, note=""):
    """Administrator-driven transitions (``confirm`` / ``receive``).

    ``confirm`` is valid in two states (PAID and DELIVERED), so callers pass
    ``expected_state``: a stale page or double submit then fails instead of
    silently advancing the order a second step.
    """
    try:
        event = Event(event)
    except ValueError:
        raise TransitionRejected(
            f"Unknown input '{event}'.",
            order_id=order.pk,
            from_state=order.state,
            event=event,
            actor=actor,
        ) from None
    with transaction.atomic():
        locked = lock_order(order.pk)
        ctx = {
            "order_id": locked.pk,
            "from_state": locked.state,
            "event": event,
            "actor": actor,
        }
        if not _is_administrator(actor):
            raise TransitionRejected("Only administrators may perform this action.", **ctx)
        if event not in STAFF_DIRECT_EVENTS:
            raise TransitionRejected(f"Input '{event}' cannot be triggered directly.", **ctx)
        if expected_state is not None and locked.state != str(expected_state):
            raise TransitionRejected(
                f"Order is {locked.state_label.lower()}, not "
                f"{State(expected_state).label.lower()}; reload and try again.",
                **ctx,
            )
        apply_transition(locked, event, actor=actor, note=note)
    return locked


# --- Cancellation --------------------------------------------------------------


@persist_rejections
def cancel_order(order, *, actor, reason=""):
    """Cancel an order via the FSM, release its stock, open a refund if paid.

    ``actor``: the owning customer (subject to ``CUSTOMER_CANCELLABLE_STATES``),
    an administrator, or ``None`` for system jobs (expiry of unpaid orders).
    """
    from payments import services as payment_services

    with transaction.atomic():
        locked = lock_order(order.pk)
        ctx = {
            "order_id": locked.pk,
            "from_state": locked.state,
            "event": Event.CANCEL,
            "actor": actor,
        }
        if actor is None or _is_administrator(actor):
            pass
        elif actor.pk == locked.user_id:
            if locked.state not in CUSTOMER_CANCELLABLE_STATES:
                raise TransitionRejected(
                    "This order can no longer be cancelled by you. Please contact support.",
                    **ctx,
                )
        else:
            raise TransitionRejected("You may not cancel this order.", **ctx)

        apply_transition(locked, Event.CANCEL, actor=actor, note=reason)
        _release_stock(locked)
        payment_services.open_refund_if_paid(
            locked, requested_by=actor, reason=reason or "Order cancelled"
        )
    return locked


def _release_stock(order):
    for item in order.items.all():
        if item.product_id:
            Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)


def expire_unpaid_orders(now=None, ttl_hours=None):
    """Cancel PENDING_PAYMENT orders older than the TTL. Returns the count."""
    now = now or timezone.now()
    ttl_hours = settings.UNPAID_ORDER_TTL_HOURS if ttl_hours is None else ttl_hours
    cutoff = now - timedelta(hours=ttl_hours)
    cancelled = 0
    stale = Order.objects.filter(state=State.PENDING_PAYMENT.value, created_at__lt=cutoff)
    for order in stale:
        try:
            cancel_order(order, actor=None, reason="Unpaid order expired")
        except TransitionRejected:
            continue  # state changed concurrently (e.g. just paid); logged
        cancelled += 1
    return cancelled


# --- Checkout ------------------------------------------------------------------

DELIVERY_FIELDS = (
    "recipient_name",
    "phone",
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "country",
)


def products_for_update(product_ids):
    """Queryset locking exactly the given product rows, in primary-key order.

    Deliberately no ``select_related``: a join would make ``FOR UPDATE`` lock the joined
    category rows too, and ``select_for_update(of=("self",))`` cannot restrict that because
    MariaDB has no ``FOR UPDATE OF``. Categories come from one separate, unlocked query.
    """
    return (
        Product.objects.select_for_update()
        .prefetch_related("category")
        .filter(pk__in=product_ids)
        .order_by("pk")
    )


def checkout(user, delivery):
    """Turn the user's cart into an order (CART --order--> PENDING_PAYMENT).

    Everything happens in one transaction: availability is re-validated against
    locked product rows, prices are read from the database (never from the
    client), stock is decremented with a conditional UPDATE, the order, its
    items and its first history row are created, and the cart is emptied.
    """
    from cart.models import CartItem

    try:
        from dashboard.models import ShopSettings

        if not ShopSettings.load().store_is_open:
            raise CheckoutError("The store is temporarily closed. Please try again later.")
    except CheckoutError:
        raise
    except Exception:
        pass

    initial_state = fsm.next_state(State.CART, Event.ORDER)
    with transaction.atomic():
        cart_items = list(CartItem.objects.filter(cart__user=user).order_by("product_id"))
        if not cart_items:
            raise CheckoutError("Your cart is empty.")

        products = {p.pk: p for p in products_for_update([ci.product_id for ci in cart_items])}
        errors, lines = [], []
        for ci in cart_items:
            product = products.get(ci.product_id)
            if product is None or not (product.is_active and product.category.is_active):
                errors.append("An item in your cart is no longer available.")
            elif product.stock < ci.quantity:
                available = f"only {product.stock} left" if product.stock else "out of stock"
                errors.append(f"{product.name}: {available} (you requested {ci.quantity}).")
            else:
                lines.append((product, ci.quantity))
        if errors:
            raise CheckoutError(errors)

        total = Decimal("0.00")
        for product, quantity in lines:
            updated = Product.objects.filter(pk=product.pk, stock__gte=quantity).update(
                stock=F("stock") - quantity
            )
            if updated != 1:  # defensive: lost a race despite the lock
                raise CheckoutError(f"{product.name} just went out of stock.")
            total += product.price * quantity

        order = Order.objects.create(
            user=user,
            state=initial_state.value,
            total_amount=total.quantize(settings.TWOPLACES),
            **{field: delivery.get(field, "") for field in DELIVERY_FIELDS},
        )
        OrderItem.objects.bulk_create(
            OrderItem(
                order=order,
                product=product,
                product_name=product.name,
                sku=product.sku,
                unit_price=product.price,
                quantity=quantity,
            )
            for product, quantity in lines
        )
        OrderStatusHistory.objects.create(
            order=order,
            from_state=State.CART.value,
            to_state=initial_state.value,
            event=Event.ORDER.value,
            actor=user,
            note="Order placed",
        )
        CartItem.objects.filter(cart__user=user).delete()
        logger.info("Order %s placed by user_id=%s total=%s", order.number, user.pk, total)
    return order


__all__ = [
    "CheckoutError",
    "TransitionRejected",
    "apply_transition",
    "cancel_order",
    "checkout",
    "expire_unpaid_orders",
    "lock_order",
    "persist_rejections",
    "transition_order",
]
