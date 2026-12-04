from django.contrib import admin

from .models import Payment, Refund


class ReadOnlyAdmin(admin.ModelAdmin):
    """Payment and refund records are changed only through the services."""

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = (
        "transaction_reference",
        "order",
        "amount",
        "method",
        "status",
        "is_simulated",
        "created_at",
    )
    list_filter = ("status", "method", "is_simulated")
    search_fields = ("transaction_reference", "order__number")


@admin.register(Refund)
class RefundAdmin(ReadOnlyAdmin):
    list_display = ("id", "order", "amount", "status", "created_at", "completed_at")
    list_filter = ("status",)
    search_fields = ("order__number", "transaction_reference")
