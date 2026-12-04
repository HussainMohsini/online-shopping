from decimal import Decimal, InvalidOperation

from django import template
from django.conf import settings

register = template.Library()

_STATE_BADGES = {
    "PENDING_PAYMENT": "warning",
    "PAID": "info",
    "CONFIRMED": "info",
    "DELIVERED": "info",
    "COMPLETED": "success",
    "CANCELLED": "danger",
    "REFUNDED": "neutral",
    # payment / refund statuses
    "PENDING": "warning",
    "SUCCESSFUL": "success",
    "FAILED": "danger",
    "REQUESTED": "warning",
    "PROCESSING": "info",
}


@register.filter
def money(value):
    """Format a Decimal as currency: ``1,250 AFN`` / ``1,250.50 AFN``."""
    try:
        amount = Decimal(value).quantize(settings.TWOPLACES)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    text = f"{amount:,.2f}".removesuffix(".00")
    return f"{text} {settings.CURRENCY_CODE}"


@register.filter
def badge_class(status):
    return "badge badge-" + _STATE_BADGES.get(str(status), "neutral")


@register.filter
def label(value):
    """PENDING_PAYMENT -> Pending payment."""
    return str(value).replace("_", " ").capitalize()


@register.simple_tag
def query_replace(request, **kwargs):
    """Current GET params with ``kwargs`` replaced (empty value removes)."""
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()
