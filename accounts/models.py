from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

phone_validator = RegexValidator(
    r"^\+?[0-9\s\-()]{7,20}$",
    "Enter a valid phone number (digits, spaces, dashes, parentheses; optional +).",
)


class AddressFields(models.Model):
    """Shared postal address columns (profile default and order delivery)."""

    address_line1 = models.CharField("Address line 1", max_length=200, blank=True)
    address_line2 = models.CharField("Address line 2", max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    region = models.CharField("State / region", max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=100, blank=True)

    class Meta:
        abstract = True


class Profile(AddressFields):
    """Customer profile: contact details and default delivery address."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    phone = models.CharField(max_length=32, blank=True, validators=[phone_validator])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Profile of {self.user.get_username()}"


class DeliveryAddress(AddressFields):
    """Saved delivery address for a customer (address book)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delivery_addresses"
    )
    label = models.CharField(max_length=80, blank=True, help_text="e.g. Home, Office")
    recipient_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=32, blank=True, validators=[phone_validator])
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_default", "-updated_at")
        verbose_name_plural = "delivery addresses"

    def __str__(self):
        base = self.label or self.recipient_name
        return f"{base} ({self.user.get_username()})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            (
                DeliveryAddress.objects.filter(user=self.user, is_default=True)
                .exclude(pk=self.pk)
                .update(is_default=False)
            )


def get_profile(user):
    """Return the user's profile, creating it if it does not exist yet."""
    profile, _ = Profile.objects.get_or_create(user=user)
    return profile
