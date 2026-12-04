from django import forms

from .models import Payment


class PaymentForm(forms.Form):
    method = forms.ChoiceField(
        choices=Payment.Method.choices,
        initial=Payment.Method.SIMULATED_CARD,
        widget=forms.RadioSelect,
    )
