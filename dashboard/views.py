from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.pagination import paginate, querystring_without_page
from core.permissions import staff_permission_required
from orders import services as order_services
from orders.fsm import Event, State
from orders.models import Order, OrderItem
from payments import services as payment_services
from payments.gateway import GatewayUnavailable
from payments.models import Payment, Refund
from products.forms import CategoryForm, ProductForm
from products.models import Category, Product

from .forms import (
    NoteForm,
    OrderFilterForm,
    ProductAdminFilterForm,
    RefundFilterForm,
    SearchForm,
)

User = get_user_model()

# States in which the customer's money is held (not cancelled/refunded).
REVENUE_STATES = [
    State.PAID.value,
    State.CONFIRMED.value,
    State.DELIVERED.value,
    State.COMPLETED.value,
]


def _paged(request, queryset):
    return {
        "page": paginate(request, queryset, settings.DASHBOARD_PER_PAGE),
        "querystring": querystring_without_page(request),
    }


# --- Overview ------------------------------------------------------------------


@staff_permission_required()
def index(request):
    money_field = DecimalField(max_digits=14, decimal_places=2)
    revenue = Order.objects.filter(state__in=REVENUE_STATES).aggregate(total=Sum("total_amount"))[
        "total"
    ]
    counts = dict(Order.objects.values_list("state").annotate(n=Count("id")).order_by())
    by_state = [
        {"state": s.value, "label": s.label, "count": counts.get(s.value, 0)}
        for s in State
        if s is not State.CART
    ]
    top_products = (
        OrderItem.objects.filter(order__state__in=REVENUE_STATES)
        .values("product_name", "sku")
        .annotate(
            units_sold=Sum("quantity"),
            sales_total=Sum(
                ExpressionWrapper(F("unit_price") * F("quantity"), output_field=money_field)
            ),
        )
        .order_by("-units_sold", "product_name")[:5]
    )
    low_stock = Product.objects.filter(
        is_active=True, stock__lte=settings.LOW_STOCK_THRESHOLD
    ).order_by("stock", "name")[:8]
    context = {
        "revenue": revenue or 0,
        "order_count": sum(counts.values()),
        "awaiting_action": counts.get(State.PAID.value, 0)
        + counts.get(State.CONFIRMED.value, 0)
        + counts.get(State.DELIVERED.value, 0),
        "open_refunds": Refund.objects.filter(
            status__in=[Refund.Status.REQUESTED, Refund.Status.PROCESSING]
        ).count(),
        "customer_count": User.objects.filter(is_staff=False).count(),
        "product_count": Product.objects.filter(is_active=True).count(),
        "by_state": by_state,
        "top_products": top_products,
        "low_stock": low_stock,
        "low_stock_threshold": settings.LOW_STOCK_THRESHOLD,
    }
    return render(request, "dashboard/index.html", context)


# --- Products ------------------------------------------------------------------


@staff_permission_required("products.view_product")
def product_list(request):
    form = ProductAdminFilterForm(request.GET or None)
    products = Product.objects.select_related("category").order_by("name")
    if form.is_valid():
        data = form.cleaned_data
        if data["q"]:
            products = products.filter(Q(name__icontains=data["q"]) | Q(sku__icontains=data["q"]))
        if data["active"] in {"0", "1"}:
            products = products.filter(is_active=data["active"] == "1")
        if data["low_stock"]:
            products = products.filter(stock__lte=settings.LOW_STOCK_THRESHOLD)
    return render(
        request, "dashboard/product_list.html", {"form": form, **_paged(request, products)}
    )


@staff_permission_required("products.add_product")
def product_create(request):
    form = ProductForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        product = form.save()
        messages.success(request, f"Product '{product.name}' created.")
        return redirect("dashboard:product_list")
    return render(request, "dashboard/product_form.html", {"form": form, "product": None})


@staff_permission_required("products.change_product")
def product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = ProductForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=product,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Product '{product.name}' updated.")
        return redirect("dashboard:product_list")
    return render(request, "dashboard/product_form.html", {"form": form, "product": product})


@staff_permission_required("products.change_product")
@require_POST
def product_toggle(request, pk):
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    state = "activated" if product.is_active else "deactivated"
    messages.success(request, f"Product '{product.name}' {state}.")
    return redirect("dashboard:product_list")


# --- Categories ----------------------------------------------------------------


@staff_permission_required("products.view_category")
def category_list(request):
    categories = Category.objects.annotate(product_count=Count("products")).order_by("name")
    return render(request, "dashboard/category_list.html", _paged(request, categories))


@staff_permission_required("products.add_category")
def category_create(request):
    form = CategoryForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        messages.success(request, f"Category '{category.name}' created.")
        return redirect("dashboard:category_list")
    return render(request, "dashboard/category_form.html", {"form": form, "category": None})


@staff_permission_required("products.change_category")
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST if request.method == "POST" else None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Category '{category.name}' updated.")
        return redirect("dashboard:category_list")
    return render(request, "dashboard/category_form.html", {"form": form, "category": category})


@staff_permission_required("products.change_category")
@require_POST
def category_toggle(request, pk):
    category = get_object_or_404(Category, pk=pk)
    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])
    state = "activated" if category.is_active else "deactivated"
    messages.success(request, f"Category '{category.name}' {state}.")
    return redirect("dashboard:category_list")


# --- Orders --------------------------------------------------------------------


@staff_permission_required("orders.view_order")
def order_list(request):
    form = OrderFilterForm(request.GET or None)
    orders = Order.objects.select_related("user")
    if form.is_valid():
        data = form.cleaned_data
        if data["q"]:
            orders = orders.filter(
                Q(number__icontains=data["q"])
                | Q(user__username__icontains=data["q"])
                | Q(user__email__icontains=data["q"])
                | Q(recipient_name__icontains=data["q"])
            )
        if data["state"]:
            orders = orders.filter(state=data["state"])
    return render(request, "dashboard/order_list.html", {"form": form, **_paged(request, orders)})


# action -> (FSM input, state the page was rendered for)
ORDER_ACTIONS = {
    "confirm": (Event.CONFIRM, State.PAID),
    "deliver": (Event.RECEIVE, State.CONFIRMED),
    "complete": (Event.CONFIRM, State.DELIVERED),
}


@staff_permission_required("orders.view_order")
def order_detail(request, number):
    order = get_object_or_404(Order.objects.select_related("user"), number=number)
    state = order.state
    return render(
        request,
        "dashboard/order_detail.html",
        {
            "order": order,
            "items": order.items.all(),
            "history": order.status_history.select_related("actor"),
            "payments": order.payments.all(),
            "refunds": order.refunds.all(),
            "rejections": order.rejected_transitions.select_related("actor")[:10],
            "can_confirm": state == State.PAID.value,
            "can_deliver": state == State.CONFIRMED.value,
            "can_complete": state == State.DELIVERED.value,
            "can_cancel": state
            in {State.PENDING_PAYMENT.value, State.PAID.value, State.CONFIRMED.value},
            "note_form": NoteForm(),
        },
    )


@staff_permission_required("orders.change_order")
@require_POST
def order_action(request, number, action):
    order = get_object_or_404(Order, number=number)
    form = NoteForm(request.POST)
    note = form.cleaned_data["note"] if form.is_valid() else ""
    try:
        if action == "cancel":
            order_services.cancel_order(order, actor=request.user, reason=note)
            messages.success(request, f"Order {order.number} cancelled.")
        elif action in ORDER_ACTIONS:
            event, expected = ORDER_ACTIONS[action]
            order_services.transition_order(
                order, event, actor=request.user, expected_state=expected, note=note
            )
            messages.success(request, f"Order {order.number}: {action} recorded.")
        else:
            messages.error(request, "Unknown action.")
    except order_services.TransitionRejected as exc:
        messages.error(request, exc.reason)
    return redirect("dashboard:order_detail", number=order.number)


# --- Refunds -------------------------------------------------------------------


@staff_permission_required("payments.view_refund")
def refund_list(request):
    form = RefundFilterForm(request.GET or None)
    refunds = Refund.objects.select_related("order", "payment", "order__user")
    if form.is_valid() and form.cleaned_data["status"]:
        refunds = refunds.filter(status=form.cleaned_data["status"])
    return render(request, "dashboard/refund_list.html", {"form": form, **_paged(request, refunds)})


@staff_permission_required("payments.change_refund")
@require_POST
def refund_action(request, pk, action):
    refund = get_object_or_404(Refund, pk=pk)
    try:
        if action == "start":
            payment_services.start_refund_processing(refund, actor=request.user)
            messages.success(request, "Refund is now processing.")
        elif action in {"succeed", "fail"}:
            payment_services.complete_refund(
                refund, actor=request.user, simulate_success=(action == "succeed")
            )
            if action == "succeed":
                messages.success(request, "Simulated refund verified. The order is now refunded.")
            else:
                messages.warning(request, "Simulated refund recorded as failed.")
        elif action == "retry":
            payment_services.retry_refund(refund, actor=request.user)
            messages.success(request, "A new refund request was opened.")
        else:
            messages.error(request, "Unknown action.")
    except GatewayUnavailable as exc:
        messages.error(request, str(exc))
    except payment_services.RefundError as exc:
        messages.error(request, str(exc))
    except order_services.TransitionRejected as exc:
        messages.error(request, exc.reason)
    return redirect("dashboard:refund_list")


# --- Payments ------------------------------------------------------------------


@staff_permission_required("payments.view_payment")
def payment_list(request):
    payments = Payment.objects.select_related("order")
    return render(request, "dashboard/payment_list.html", _paged(request, payments))


# --- Customers -----------------------------------------------------------------


@staff_permission_required("auth.view_user")
def customer_list(request):
    form = SearchForm(request.GET or None)
    customers = (
        User.objects.filter(is_staff=False)
        .annotate(order_count=Count("orders"))
        .order_by("-date_joined")
    )
    if form.is_valid() and form.cleaned_data["q"]:
        q = form.cleaned_data["q"]
        customers = customers.filter(
            Q(username__icontains=q)
            | Q(email__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
        )
    return render(
        request, "dashboard/customer_list.html", {"form": form, **_paged(request, customers)}
    )


@staff_permission_required("auth.change_user")
@require_POST
def customer_toggle(request, pk):
    # Only customer accounts can be (de)activated here; staff accounts are
    # managed in Django Admin by superusers.
    customer = get_object_or_404(User, pk=pk, is_staff=False)
    customer.is_active = not customer.is_active
    customer.save(update_fields=["is_active"])
    state = "activated" if customer.is_active else "deactivated"
    messages.success(request, f"Account '{customer.username}' {state}.")
    return redirect("dashboard:customer_list")
