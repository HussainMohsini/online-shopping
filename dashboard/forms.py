from django import forms

from dashboard.models import ShopSettings
from orders.models import ORDER_STATE_CHOICES
from payments.models import Refund
from products.models import Product, StockAdjustment


class NoteForm(forms.Form):
    note = forms.CharField(max_length=500, required=False)


class OrderFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Search")
    state = forms.ChoiceField(required=False, choices=[("", "All states")] + ORDER_STATE_CHOICES)
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))


class RefundFilterForm(forms.Form):
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses")] + Refund.Status.choices
    )


class SearchForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Search")


class ProductAdminFilterForm(SearchForm):
    active = forms.ChoiceField(
        required=False,
        choices=[("", "All"), ("1", "Active"), ("0", "Inactive")],
    )
    low_stock = forms.BooleanField(required=False, label="Low stock only")
    featured = forms.BooleanField(required=False, label="Featured only")
    out_of_stock = forms.BooleanField(required=False, label="Out of stock only")


class InventoryFilterForm(SearchForm):
    stock_filter = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All"),
            ("low", "Low stock"),
            ("out", "Out of stock"),
            ("in", "In stock"),
        ],
    )


class StockAdjustForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none())
    delta = forms.IntegerField(help_text="Positive adds stock; negative removes stock.")
    reason = forms.ChoiceField(choices=StockAdjustment.Reason.choices)
    note = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.order_by("name")


class ReportFilterForm(forms.Form):
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    period = forms.ChoiceField(
        required=False,
        choices=[
            ("day", "Daily"),
            ("week", "Weekly"),
            ("month", "Monthly"),
            ("year", "Yearly"),
        ],
        initial="month",
    )


class ShopSettingsForm(forms.ModelForm):
    class Meta:
        model = ShopSettings
        fields = (
            "store_name",
            "store_description",
            "logo",
            "contact_email",
            "contact_phone",
            "contact_address",
            "currency_code",
            "shipping_info",
            "tax_info",
            "low_stock_threshold",
            "store_is_open",
        )
        widgets = {
            "store_description": forms.Textarea(attrs={"rows": 3}),
            "contact_address": forms.Textarea(attrs={"rows": 2}),
            "shipping_info": forms.Textarea(attrs={"rows": 3}),
            "tax_info": forms.Textarea(attrs={"rows": 2}),
        }
