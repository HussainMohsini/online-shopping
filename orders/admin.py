from django.contrib import admin

from .models import Order, OrderItem, OrderStatusHistory, RejectedTransition


class ReadOnlyInline(admin.TabularInline):
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class OrderItemInline(ReadOnlyInline):
    model = OrderItem
    fields = ("product_name", "sku", "unit_price", "quantity")


class StatusHistoryInline(ReadOnlyInline):
    model = OrderStatusHistory
    fields = ("created_at", "from_state", "event", "to_state", "actor", "note")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """Read-only on purpose: orders change state only through the FSM services."""

    list_display = ("number", "user", "state", "total_amount", "created_at")
    list_filter = ("state",)
    search_fields = ("number", "user__username", "user__email", "recipient_name")
    inlines = [OrderItemInline, StatusHistoryInline]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RejectedTransition)
class RejectedTransitionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "order", "from_state", "event", "actor", "reason")
    list_filter = ("event", "from_state")
    search_fields = ("order__number", "reason")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
