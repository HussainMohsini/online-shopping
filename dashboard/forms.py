from django import forms

from orders.models import ORDER_STATE_CHOICES
from payments.models import Refund


class NoteForm(forms.Form):
    note = forms.CharField(max_length=500, required=False)


class OrderFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Search")
    state = forms.ChoiceField(required=False, choices=[("", "All states")] + ORDER_STATE_CHOICES)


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
