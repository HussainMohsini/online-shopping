from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import get_profile
from cart.models import CartItem
from core.pagination import paginate
from payments import services as payment_services
from payments.models import Payment, Refund

from . import fsm, services
from .forms import CancelForm, CheckoutForm, RefundRequestForm
from .models import Order


def _own_order(request, number):
    """Object-level authorization: users can only ever load their own orders.

    Other users' orders (and unknown numbers) are indistinguishable: both 404.
    """
    return get_object_or_404(Order, number=number, user=request.user)


@login_required
@require_http_methods(["GET", "POST"])
def checkout(request):
    items = list(
        CartItem.objects.filter(cart__user=request.user).select_related("product__category")
    )
    if not items:
        messages.info(request, "Your cart is empty.")
        return redirect("cart:detail")
    problems = [f"{i.product.name}: {i.problem}" for i in items if i.problem]
    total = sum(i.subtotal for i in items)

    if request.method == "POST":
        form = CheckoutForm(request.POST)
        if form.is_valid():
            try:
                order = services.checkout(request.user, form.cleaned_data)
            except services.CheckoutError as exc:
                for message in exc.messages:
                    messages.error(request, message)
                return redirect("cart:detail")
            messages.success(request, f"Order {order.number} placed. Please complete payment.")
            return redirect("orders:detail", number=order.number)
    else:
        profile = get_profile(request.user)
        user = request.user
        form = CheckoutForm(
            initial={
                "recipient_name": user.get_full_name(),
                "phone": profile.phone,
                "address_line1": profile.address_line1,
                "address_line2": profile.address_line2,
                "city": profile.city,
                "region": profile.region,
                "postal_code": profile.postal_code,
                "country": profile.country,
            }
        )
    return render(
        request,
        "orders/checkout.html",
        {"form": form, "items": items, "total": total, "problems": problems},
    )


@login_required
def order_list(request):
    orders = Order.objects.filter(user=request.user)
    page = paginate(request, orders, 10)
    return render(request, "orders/list.html", {"page": page})


def _order_context(order):
    payments = list(order.payments.all())
    refunds = list(order.refunds.all())
    can_pay = order.state == fsm.State.PENDING_PAYMENT.value and settings.PAYMENT_SIMULATION_ENABLED
    can_cancel = order.state in services.CUSTOMER_CANCELLABLE_STATES
    paid = any(p.status == Payment.Status.SUCCESSFUL for p in payments)
    has_live_refund = any(r.status in Refund.ACTIVE_STATUSES for r in refunds)
    can_request_refund = order.state == fsm.State.CANCELLED.value and paid and not has_live_refund
    history = list(order.status_history.select_related("actor"))
    return {
        "order": order,
        "items": list(order.items.all()),
        "history": history,
        "history_states": {h.to_state for h in history},
        "payments": payments,
        "refunds": refunds,
        "can_pay": can_pay,
        "can_cancel": can_cancel,
        "can_request_refund": can_request_refund,
        "steps": TRACKING_STEPS,
    }


# Happy-path steps shown on the tracking bar.
TRACKING_STEPS = [
    fsm.State.PENDING_PAYMENT,
    fsm.State.PAID,
    fsm.State.CONFIRMED,
    fsm.State.DELIVERED,
    fsm.State.COMPLETED,
]


@login_required
def order_detail(request, number):
    order = _own_order(request, number)
    return render(request, "orders/detail.html", _order_context(order))


@login_required
@require_http_methods(["GET", "POST"])
def order_cancel(request, number):
    order = _own_order(request, number)
    form = CancelForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            services.cancel_order(order, actor=request.user, reason=form.cleaned_data["reason"])
        except services.TransitionRejected as exc:
            messages.error(request, exc.reason)
        else:
            messages.success(request, f"Order {order.number} has been cancelled.")
        return redirect("orders:detail", number=order.number)
    if order.state not in services.CUSTOMER_CANCELLABLE_STATES:
        messages.error(request, "This order can no longer be cancelled by you.")
        return redirect("orders:detail", number=order.number)
    return render(
        request,
        "orders/cancel.html",
        {"order": order, "form": form, "will_refund": order.state == fsm.State.PAID.value},
    )


@login_required
@require_http_methods(["GET", "POST"])
def refund_request(request, number):
    order = _own_order(request, number)
    form = RefundRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            payment_services.request_refund(
                order, user=request.user, reason=form.cleaned_data["reason"]
            )
        except payment_services.RefundError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Your refund request has been submitted.")
        return redirect("orders:detail", number=order.number)
    return render(
        request,
        "orders/refund_request.html",
        {**_order_context(order), "form": form},
    )
