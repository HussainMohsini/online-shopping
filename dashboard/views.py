import csv
from datetime import datetime, time, timedelta
from io import StringIO

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.pagination import paginate, querystring_without_page
from core.permissions import staff_permission_required
from dashboard.audit import log_admin_action
from dashboard.forms import (
    InventoryFilterForm,
    NoteForm,
    OrderFilterForm,
    ProductAdminFilterForm,
    RefundFilterForm,
    ReportFilterForm,
    SearchForm,
    ShopSettingsForm,
    StockAdjustForm,
)
from dashboard.models import AdminActionLog, ShopSettings
from orders import services as order_services
from orders.fsm import Event, State
from orders.models import Order, OrderItem
from payments import services as payment_services
from payments.gateway import GatewayUnavailable
from payments.models import Payment, Refund
from products.forms import CategoryForm, ProductForm
from products.inventory import adjust_stock
from products.models import Category, Product, StockAdjustment

User = get_user_model()

# States in which the customer's money is held (not cancelled/refunded).
REVENUE_STATES = [
    State.PAID.value,
    State.CONFIRMED.value,
    State.DELIVERED.value,
    State.COMPLETED.value,
]


def _low_stock_threshold():
    try:
        return ShopSettings.load().low_stock_threshold
    except Exception:
        return settings.LOW_STOCK_THRESHOLD


def _paged(request, queryset):
    return {
        "page": paginate(request, queryset, settings.DASHBOARD_PER_PAGE),
        "querystring": querystring_without_page(request),
    }


def _aware_range(date_from, date_to):
    """Inclusive date range → timezone-aware datetimes."""
    start = end = None
    tz = timezone.get_current_timezone()
    if date_from:
        start = timezone.make_aware(datetime.combine(date_from, time.min), tz)
    if date_to:
        end = timezone.make_aware(datetime.combine(date_to, time.max), tz)
    return start, end


# --- Overview ------------------------------------------------------------------


@staff_permission_required()
def index(request):
    money_field = DecimalField(max_digits=14, decimal_places=2)
    threshold = _low_stock_threshold()
    revenue = Order.objects.filter(state__in=REVENUE_STATES).aggregate(total=Sum("total_amount"))[
        "total"
    ]
    counts = dict(Order.objects.values_list("state").annotate(n=Count("id")).order_by())
    by_state = [
        {"state": s.value, "label": s.label, "count": counts.get(s.value, 0)}
        for s in State
        if s is not State.CART
    ]
    max_state = max((row["count"] for row in by_state), default=0) or 1
    for row in by_state:
        row["pct"] = round(100 * row["count"] / max_state)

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
    low_stock = Product.objects.filter(is_active=True, stock__lte=threshold).order_by(
        "stock", "name"
    )[:8]
    recent_orders = Order.objects.select_related("user").order_by("-created_at")[:8]
    recent_customers = User.objects.filter(is_staff=False).order_by("-date_joined")[:8]
    recent_actions = AdminActionLog.objects.select_related("actor")[:10]
    context = {
        "revenue": revenue or 0,
        "order_count": sum(counts.values()),
        "pending_orders": counts.get(State.PENDING_PAYMENT.value, 0),
        "processing_orders": counts.get(State.PAID.value, 0)
        + counts.get(State.CONFIRMED.value, 0),
        "delivered_orders": counts.get(State.DELIVERED.value, 0)
        + counts.get(State.COMPLETED.value, 0),
        "cancelled_orders": counts.get(State.CANCELLED.value, 0)
        + counts.get(State.REFUNDED.value, 0),
        "awaiting_action": counts.get(State.PAID.value, 0)
        + counts.get(State.CONFIRMED.value, 0)
        + counts.get(State.DELIVERED.value, 0),
        "open_refunds": Refund.objects.filter(
            status__in=[Refund.Status.REQUESTED, Refund.Status.PROCESSING]
        ).count(),
        "customer_count": User.objects.filter(is_staff=False).count(),
        "product_count": Product.objects.filter(is_active=True).count(),
        "product_total": Product.objects.count(),
        "out_of_stock": Product.objects.filter(is_active=True, stock=0).count(),
        "low_stock_count": Product.objects.filter(
            is_active=True, stock__gt=0, stock__lte=threshold
        ).count(),
        "by_state": by_state,
        "top_products": top_products,
        "low_stock": low_stock,
        "low_stock_threshold": threshold,
        "recent_orders": recent_orders,
        "recent_customers": recent_customers,
        "recent_actions": recent_actions,
    }
    return render(request, "dashboard/index.html", context)


# --- Products ------------------------------------------------------------------


@staff_permission_required("products.view_product")
def product_list(request):
    form = ProductAdminFilterForm(request.GET or None)
    products = Product.objects.select_related("category").order_by("name")
    threshold = _low_stock_threshold()
    if form.is_valid():
        data = form.cleaned_data
        if data["q"]:
            products = products.filter(Q(name__icontains=data["q"]) | Q(sku__icontains=data["q"]))
        if data["active"] in {"0", "1"}:
            products = products.filter(is_active=data["active"] == "1")
        if data["low_stock"]:
            products = products.filter(stock__lte=threshold)
        if data.get("featured"):
            products = products.filter(is_featured=True)
        if data.get("out_of_stock"):
            products = products.filter(stock=0)
    return render(
        request,
        "dashboard/product_list.html",
        {"form": form, "low_stock_threshold": threshold, **_paged(request, products)},
    )


@staff_permission_required("products.add_product")
def product_create(request):
    form = ProductForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        product = form.save()
        log_admin_action(request.user, "product.create", obj=product)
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
        log_admin_action(request.user, "product.update", obj=product)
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
    log_admin_action(request.user, f"product.{state}", obj=product)
    messages.success(request, f"Product '{product.name}' {state}.")
    return redirect("dashboard:product_list")


@staff_permission_required("products.delete_product")
@require_POST
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    name = product.name
    log_admin_action(request.user, "product.delete", obj=product)
    product.delete()
    messages.success(request, f"Product '{name}' deleted.")
    return redirect("dashboard:product_list")


# --- Categories ----------------------------------------------------------------


@staff_permission_required("products.view_category")
def category_list(request):
    categories = Category.objects.annotate(product_count=Count("products")).order_by("name")
    return render(request, "dashboard/category_list.html", _paged(request, categories))


@staff_permission_required("products.add_category")
def category_create(request):
    form = CategoryForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        category = form.save()
        log_admin_action(request.user, "category.create", obj=category)
        messages.success(request, f"Category '{category.name}' created.")
        return redirect("dashboard:category_list")
    return render(request, "dashboard/category_form.html", {"form": form, "category": None})


@staff_permission_required("products.change_category")
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=category,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        log_admin_action(request.user, "category.update", obj=category)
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
    log_admin_action(request.user, f"category.{state}", obj=category)
    messages.success(request, f"Category '{category.name}' {state}.")
    return redirect("dashboard:category_list")


@staff_permission_required("products.delete_category")
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if category.products.exists():
        messages.error(
            request,
            f"Cannot delete '{category.name}' while it still has products. "
            "Reassign or delete those products first, or deactivate the category.",
        )
        return redirect("dashboard:category_list")
    name = category.name
    log_admin_action(request.user, "category.delete", obj=category)
    category.delete()
    messages.success(request, f"Category '{name}' deleted.")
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
        start, end = _aware_range(data.get("date_from"), data.get("date_to"))
        if start:
            orders = orders.filter(created_at__gte=start)
        if end:
            orders = orders.filter(created_at__lte=end)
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
            log_admin_action(request.user, "order.cancel", obj=order, details=note)
            messages.success(request, f"Order {order.number} cancelled.")
        elif action in ORDER_ACTIONS:
            event, expected = ORDER_ACTIONS[action]
            order_services.transition_order(
                order, event, actor=request.user, expected_state=expected, note=note
            )
            log_admin_action(request.user, f"order.{action}", obj=order, details=note)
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
            return redirect("dashboard:refund_list")
        log_admin_action(
            request.user, f"refund.{action}", obj=refund, object_repr=f"Refund #{refund.pk}"
        )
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


@staff_permission_required("auth.view_user")
def customer_detail(request, pk):
    customer = get_object_or_404(User.objects.filter(is_staff=False), pk=pk)
    profile = getattr(customer, "profile", None)
    orders = Order.objects.filter(user=customer).order_by("-created_at")[:50]
    addresses = customer.delivery_addresses.all()
    return render(
        request,
        "dashboard/customer_detail.html",
        {
            "customer": customer,
            "profile": profile,
            "orders": orders,
            "addresses": addresses,
        },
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
    log_admin_action(request.user, f"customer.{state}", obj=customer)
    messages.success(request, f"Account '{customer.username}' {state}.")
    next_url = request.POST.get("next") or ""
    if next_url.startswith("/manage/customers/"):
        return redirect(next_url)
    return redirect("dashboard:customer_list")


# --- Inventory -----------------------------------------------------------------


@staff_permission_required("products.view_product")
def inventory_list(request):
    form = InventoryFilterForm(request.GET or None)
    threshold = _low_stock_threshold()
    products = Product.objects.select_related("category").order_by("stock", "name")
    if form.is_valid():
        data = form.cleaned_data
        if data["q"]:
            products = products.filter(Q(name__icontains=data["q"]) | Q(sku__icontains=data["q"]))
        stock_filter = data.get("stock_filter")
        if stock_filter == "low":
            products = products.filter(stock__gt=0, stock__lte=threshold)
        elif stock_filter == "out":
            products = products.filter(stock=0)
        elif stock_filter == "in":
            products = products.filter(stock__gt=threshold)
    adjustments = StockAdjustment.objects.select_related("product", "actor")[:20]
    return render(
        request,
        "dashboard/inventory.html",
        {
            "form": form,
            "adjust_form": StockAdjustForm(),
            "low_stock_threshold": threshold,
            "adjustments": adjustments,
            **_paged(request, products),
        },
    )


@staff_permission_required("products.add_stockadjustment")
@require_POST
def inventory_adjust(request):
    form = StockAdjustForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid stock adjustment.")
        return redirect("dashboard:inventory")
    data = form.cleaned_data
    try:
        adj = adjust_stock(
            data["product"],
            data["delta"],
            actor=request.user,
            reason=data["reason"],
            note=data["note"],
        )
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
        return redirect("dashboard:inventory")
    log_admin_action(
        request.user,
        "inventory.adjust",
        obj=adj.product,
        details=f"{adj.delta:+d} ({adj.reason}) {adj.note}".strip(),
    )
    messages.success(
        request,
        f"Stock for '{adj.product.name}' updated: {adj.stock_before} → {adj.stock_after}.",
    )
    return redirect("dashboard:inventory")


# --- Reports -------------------------------------------------------------------


@staff_permission_required("orders.view_order")
def reports(request):
    form = ReportFilterForm(request.GET or None)
    period = "month"
    start = timezone.now() - timedelta(days=30)
    end = timezone.now()
    if form.is_valid():
        period = form.cleaned_data.get("period") or "month"
        df, dt = form.cleaned_data.get("date_from"), form.cleaned_data.get("date_to")
        s, e = _aware_range(df, dt)
        if s:
            start = s
        if e:
            end = e

    trunc = {
        "day": TruncDay,
        "week": TruncWeek,
        "month": TruncMonth,
        "year": TruncYear,
    }.get(period, TruncMonth)

    paid = Order.objects.filter(state__in=REVENUE_STATES, created_at__gte=start, created_at__lte=end)
    sales_series = (
        paid.annotate(bucket=trunc("created_at"))
        .values("bucket")
        .annotate(order_count=Count("id"), revenue=Sum("total_amount"))
        .order_by("bucket")
    )
    money_field = DecimalField(max_digits=14, decimal_places=2)
    best_products = (
        OrderItem.objects.filter(order__in=paid)
        .values("product_name", "sku")
        .annotate(
            units_sold=Sum("quantity"),
            sales_total=Sum(
                ExpressionWrapper(F("unit_price") * F("quantity"), output_field=money_field)
            ),
        )
        .order_by("-units_sold")[:15]
    )
    best_categories = (
        OrderItem.objects.filter(order__in=paid, product__isnull=False)
        .values("product__category__name")
        .annotate(units_sold=Sum("quantity"))
        .order_by("-units_sold")[:15]
    )
    registrations = (
        User.objects.filter(is_staff=False, date_joined__gte=start, date_joined__lte=end)
        .annotate(bucket=trunc("date_joined"))
        .values("bucket")
        .annotate(count=Count("id"))
        .order_by("bucket")
    )
    inventory_rows = Product.objects.select_related("category").order_by("stock", "name")[:100]

    context = {
        "form": form,
        "period": period,
        "start": start,
        "end": end,
        "sales_series": list(sales_series),
        "best_products": best_products,
        "best_categories": best_categories,
        "registrations": list(registrations),
        "inventory_rows": inventory_rows,
        "total_orders": paid.count(),
        "total_revenue": paid.aggregate(t=Sum("total_amount"))["t"] or 0,
        "new_customers": User.objects.filter(
            is_staff=False, date_joined__gte=start, date_joined__lte=end
        ).count(),
    }
    return render(request, "dashboard/reports.html", context)


@staff_permission_required("orders.view_order")
def reports_export(request):
    form = ReportFilterForm(request.GET or None)
    start = timezone.now() - timedelta(days=30)
    end = timezone.now()
    if form.is_valid():
        s, e = _aware_range(form.cleaned_data.get("date_from"), form.cleaned_data.get("date_to"))
        if s:
            start = s
        if e:
            end = e
    paid = Order.objects.filter(
        state__in=REVENUE_STATES, created_at__gte=start, created_at__lte=end
    ).select_related("user")
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["order_number", "created_at", "customer", "state", "total_amount", "currency"]
    )
    for order in paid.order_by("created_at"):
        writer.writerow(
            [
                order.number,
                order.created_at.isoformat(),
                order.user.get_username() if order.user_id else "",
                order.state,
                order.total_amount,
                getattr(settings, "CURRENCY_CODE", "AFN"),
            ]
        )
    response = HttpResponse(buffer.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="sales_report.csv"'
    log_admin_action(request.user, "reports.export_csv", details=f"{start} .. {end}")
    return response


# --- Settings & activity -------------------------------------------------------


@staff_permission_required("dashboard.change_shopsettings")
def shop_settings(request):
    shop = ShopSettings.load()
    form = ShopSettingsForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=shop,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        log_admin_action(request.user, "settings.update", obj=shop)
        messages.success(request, "Store settings saved.")
        return redirect("dashboard:settings")
    return render(request, "dashboard/settings.html", {"form": form, "shop": shop})


@staff_permission_required("dashboard.view_adminactionlog")
def activity_log(request):
    form = SearchForm(request.GET or None)
    logs = AdminActionLog.objects.select_related("actor")
    if form.is_valid() and form.cleaned_data["q"]:
        q = form.cleaned_data["q"]
        logs = logs.filter(
            Q(action__icontains=q)
            | Q(object_repr__icontains=q)
            | Q(details__icontains=q)
            | Q(actor__username__icontains=q)
        )
    return render(request, "dashboard/activity.html", {"form": form, **_paged(request, logs)})
