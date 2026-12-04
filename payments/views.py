from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from orders.fsm import State
from orders.models import Order
from orders.services import TransitionRejected

from . import services
from .forms import PaymentForm
from .gateway import GatewayUnavailable
from .models import Payment


@login_required
@require_http_methods(["GET", "POST"])
def pay(request, number):
    """Simulated payment page. No card data is collected or stored."""
    order = get_object_or_404(Order, number=number, user=request.user)
    if order.state != State.PENDING_PAYMENT.value:
        messages.info(request, "This order is not awaiting payment.")
        return redirect("orders:detail", number=order.number)

    form = PaymentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        # In simulation mode the *customer* picks the outcome so the full
        # workflow can be exercised. This is only reachable when
        # PAYMENT_SIMULATION_ENABLED is on (see get_gateway); a real gateway
        # must verify results server-side instead.
        outcome = request.POST.get("outcome")
        if outcome not in {"success", "failure"}:
            messages.error(request, "Choose how to simulate the payment.")
        else:
            try:
                payment = services.simulate_payment(
                    order,
                    user=request.user,
                    method=form.cleaned_data["method"],
                    simulate_success=(outcome == "success"),
                )
            except GatewayUnavailable as exc:
                messages.error(request, str(exc))
            except (services.PaymentError, TransitionRejected) as exc:
                messages.error(request, getattr(exc, "reason", None) or str(exc))
            else:
                if payment.status == Payment.Status.SUCCESSFUL:
                    messages.success(request, "Simulated payment verified. Your order is paid.")
                    return redirect("orders:detail", number=order.number)
                messages.error(
                    request,
                    "The simulated payment failed. You can try again or cancel the order.",
                )
    return render(request, "payments/pay.html", {"order": order, "form": form})
