from django.conf import settings
from django.db import models


class AdminActionLog(models.Model):
    """Cross-cutting audit log for important dashboard actions."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="admin_actions",
    )
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=64, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["-created_at", "action"])]

    def __str__(self):
        who = self.actor.get_username() if self.actor_id else "system"
        return f"{who}: {self.action} {self.object_repr or self.object_type}"


class ShopSettings(models.Model):
    """Singleton storefront settings editable from the dashboard."""

    store_name = models.CharField(max_length=120, default="Bahar Sahrab Online Shopping")
    store_description = models.TextField(blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=40, blank=True)
    contact_address = models.TextField(blank=True)
    currency_code = models.CharField(max_length=8, default="AFN")
    shipping_info = models.TextField(blank=True)
    tax_info = models.TextField(blank=True)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    store_is_open = models.BooleanField(
        default=True,
        help_text="When closed, customers can browse but checkout is refused.",
    )
    logo = models.ImageField(upload_to="shop/", blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "shop settings"
        verbose_name_plural = "shop settings"

    def __str__(self):
        return self.store_name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(
            pk=1,
            defaults={
                "store_name": getattr(settings, "SHOP_NAME", "Bahar Sahrab Online Shopping"),
                "currency_code": getattr(settings, "CURRENCY_CODE", "AFN"),
                "low_stock_threshold": getattr(settings, "LOW_STOCK_THRESHOLD", 5),
            },
        )
        return obj
