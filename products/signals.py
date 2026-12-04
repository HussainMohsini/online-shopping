from django.conf import settings
from django.db.models.signals import post_migrate
from django.dispatch import receiver


@receiver(post_migrate)
def seed_default_products(sender, app_config=None, **kwargs):
    """Populate a default catalogue after the products app migrates.

    Idempotent: safe on every migrate. Skipped when
    ``SEED_DEFAULT_PRODUCTS_ON_MIGRATE`` is false (the test runner disables it).
    Never deletes or overwrites administrator-edited product fields.
    """
    if app_config is None or app_config.label != "products":
        return
    if not getattr(settings, "SEED_DEFAULT_PRODUCTS_ON_MIGRATE", False):
        return

    from products import catalog_seed

    count = int(getattr(settings, "SEED_DEFAULT_PRODUCT_COUNT", 100))
    catalog_seed.ensure_catalog(count)
