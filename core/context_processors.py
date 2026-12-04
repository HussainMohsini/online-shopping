from django.conf import settings
from django.db.models import Sum


def site_photos():
    """Background photos of the market (files in static/img) and where they came from."""
    from products.photos import load_manifest

    return load_manifest()["site"]


def site(request):
    """Site-wide template variables, including the cart item count."""
    cart_count = 0
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from cart.models import CartItem

        cart_count = CartItem.objects.filter(cart__user=user).aggregate(n=Sum("quantity"))["n"] or 0
    return {
        "SITE_PHOTOS": site_photos(),
        "SHOP_NAME": settings.SHOP_NAME,
        "CURRENCY_CODE": settings.CURRENCY_CODE,
        "PAYMENT_SIMULATION_ENABLED": settings.PAYMENT_SIMULATION_ENABLED,
        "cart_count": cart_count,
    }
