from django import forms

from accounts.models import phone_validator


class CheckoutForm(forms.Form):
    """Delivery details. Totals/prices are never accepted from the client."""

    recipient_name = forms.CharField(max_length=200, label="Full name")
    phone = forms.CharField(max_length=32, validators=[phone_validator])
    address_line1 = forms.CharField(max_length=200, label="Address line 1")
    address_line2 = forms.CharField(max_length=200, required=False, label="Address line 2")
    city = forms.CharField(max_length=100)
    region = forms.CharField(max_length=100, required=False, label="State / region")
    postal_code = forms.CharField(max_length=20)
    country = forms.CharField(max_length=100)

    def clean(self):
        cleaned = super().clean()
        for key, value in list(cleaned.items()):
            if isinstance(value, str):
                cleaned[key] = value.strip()
        return cleaned


class CancelForm(forms.Form):
    reason = forms.CharField(
        max_length=500,
        required=False,
        label="Reason (optional)",
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class RefundRequestForm(forms.Form):
    reason = forms.CharField(
        max_length=500,
        label="Reason for the refund request",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def clean_reason(self):
        return self.cleaned_data["reason"].strip()
