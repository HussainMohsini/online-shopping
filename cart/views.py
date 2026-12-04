from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import services
from .forms import QuantityForm
from .models import CartItem


@login_required
def cart_detail(request):
    items = list(
        CartItem.objects.filter(cart__user=request.user).select_related("product__category")
    )
    total = sum(item.subtotal for item in items)
    has_problems = any(item.problem for item in items)
    return render(
        request,
        "cart/detail.html",
        {"items": items, "total": total, "has_problems": has_problems},
    )


def _safe_next(request, default):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default


@login_required
@require_POST
def add(request, product_id):
    form = QuantityForm(request.POST)
    fallback = reverse("cart:detail")
    if not form.is_valid():
        messages.error(request, "Enter a valid quantity.")
        return redirect(_safe_next(request, fallback))
    try:
        item = services.add_item(request.user, product_id, form.cleaned_data["quantity"])
    except services.CartError as exc:
        messages.error(request, str(exc))
        return redirect(_safe_next(request, fallback))
    messages.success(request, f"Added {item.product.name} to your cart.")
    return redirect(_safe_next(request, fallback))


@login_required
@require_POST
def update(request, item_id):
    form = QuantityForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid quantity (at least 1).")
        return redirect("cart:detail")
    try:
        services.set_quantity(request.user, item_id, form.cleaned_data["quantity"])
    except services.CartError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Cart updated.")
    return redirect("cart:detail")


@login_required
@require_POST
def remove(request, item_id):
    try:
        services.remove_item(request.user, item_id)
    except services.CartError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Item removed from your cart.")
    return redirect("cart:detail")
