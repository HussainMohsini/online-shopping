from django.conf import settings
from django.db.models import Sum


def site_photos():
    """Background photos of the market (files in static/img) and where they came from."""
    from products.photos import load_manifest

    return load_manifest()["site"]


def _shop_settings_or_defaults():
    shop_name = settings.SHOP_NAME
    currency = settings.CURRENCY_CODE
    low_stock = settings.LOW_STOCK_THRESHOLD
    store_open = True
    logo_url = ""
    contact_email = ""
    contact_phone = ""
    shipping_info = ""
    try:
        from dashboard.models import ShopSettings

        shop = ShopSettings.objects.filter(pk=1).first()
        if shop is not None:
            shop_name = shop.store_name or shop_name
            currency = shop.currency_code or currency
            low_stock = shop.low_stock_threshold
            store_open = shop.store_is_open
            contact_email = shop.contact_email
            contact_phone = shop.contact_phone
            shipping_info = shop.shipping_info
            if shop.logo:
                logo_url = shop.logo.url
    except Exception:
        # Migrations / missing table: fall back to settings.py values.
        pass
    return {
        "SHOP_NAME": shop_name,
        "CURRENCY_CODE": currency,
        "LOW_STOCK_THRESHOLD": low_stock,
        "STORE_IS_OPEN": store_open,
        "SHOP_LOGO_URL": logo_url,
        "SHOP_CONTACT_EMAIL": contact_email,
        "SHOP_CONTACT_PHONE": contact_phone,
        "SHOP_SHIPPING_INFO": shipping_info,
    }


def site(request):
    """Site-wide template variables, including the cart item count."""
    cart_count = 0
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from cart.models import CartItem

        cart_count = CartItem.objects.filter(cart__user=user).aggregate(n=Sum("quantity"))["n"] or 0
    ctx = {
        "SITE_PHOTOS": site_photos(),
        "PAYMENT_SIMULATION_ENABLED": settings.PAYMENT_SIMULATION_ENABLED,
        "cart_count": cart_count,
    }
    ctx.update(_shop_settings_or_defaults())
    return ctx
