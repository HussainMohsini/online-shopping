from django.apps import apps as global_apps
from django.conf import settings
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Group, Permission
from django.db.models.signals import post_migrate, post_save
from django.dispatch import receiver

from .models import Profile

ADMIN_GROUP_NAME = "Administrators"

# (app_label, model, actions) granted to the "Administrators" group.
# Orders/payments/refunds are deliberately not add/delete-able: they are only
# created and mutated through the FSM and payment services.
ADMIN_GROUP_PERMISSIONS = [
    ("products", "category", ("add", "change", "delete", "view")),
    ("products", "product", ("add", "change", "delete", "view")),
    ("products", "stockadjustment", ("add", "view")),
    ("orders", "order", ("change", "view")),
    ("orders", "orderitem", ("view",)),
    ("orders", "orderstatushistory", ("view",)),
    ("orders", "rejectedtransition", ("view",)),
    ("payments", "payment", ("view",)),
    ("payments", "refund", ("change", "view")),
    ("auth", "user", ("change", "view")),
    ("dashboard", "adminactionlog", ("view",)),
    ("dashboard", "shopsettings", ("change", "view")),
]


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_profile(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        Profile.objects.get_or_create(user=instance)


def ensure_administrators_group():
    """Create/refresh the "Administrators" group with its permission set."""
    group, _ = Group.objects.get_or_create(name=ADMIN_GROUP_NAME)
    perms = []
    for app_label, model, actions in ADMIN_GROUP_PERMISSIONS:
        codenames = [f"{action}_{model}" for action in actions]
        perms.extend(
            Permission.objects.filter(content_type__app_label=app_label, codename__in=codenames)
        )
    group.permissions.set(perms)
    return group


@receiver(post_migrate)
def create_administrators_group(sender, app_config=None, **kwargs):
    # Run after the last model-bearing project app so every permission exists.
    if app_config is None or app_config.label != "dashboard":
        return
    for config in global_apps.get_app_configs():
        if config.models_module is not None:
            create_permissions(config, verbosity=0)
    ensure_administrators_group()
