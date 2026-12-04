from decimal import Decimal

from django import forms
from django.db.models import Q

from .models import Category, Product


class ProductFilterForm(forms.Form):
    """Validated GET filters for the storefront listing."""

    SORT_CHOICES = [
        ("newest", "Newest"),
        ("price_asc", "Price: low to high"),
        ("price_desc", "Price: high to low"),
        ("name", "Name"),
    ]

    q = forms.CharField(required=False, max_length=100, label="Search")
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(), required=False, to_field_name="slug"
    )
    min_price = forms.DecimalField(
        required=False, min_value=Decimal("0"), max_digits=10, decimal_places=2
    )
    max_price = forms.DecimalField(
        required=False, min_value=Decimal("0"), max_digits=10, decimal_places=2
    )
    in_stock = forms.BooleanField(required=False, label="In stock only")
    sort = forms.ChoiceField(choices=SORT_CHOICES, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        low, high = cleaned.get("min_price"), cleaned.get("max_price")
        if low is not None and high is not None and low > high:
            raise forms.ValidationError("Minimum price cannot exceed maximum price.")
        return cleaned

    def apply(self, queryset):
        """Filter/sort ``queryset``. Invalid filters are ignored (no results leak)."""
        if not self.is_valid():
            return queryset.order_by("-created_at")
        data = self.cleaned_data
        if data["q"]:
            term = data["q"].strip()
            queryset = queryset.filter(
                Q(name__icontains=term)
                | Q(sku__icontains=term)
                | Q(description__icontains=term)
                | Q(category__name__icontains=term)
            )
        if data["category"]:
            queryset = queryset.filter(category=data["category"])
        if data["min_price"] is not None:
            queryset = queryset.filter(price__gte=data["min_price"])
        if data["max_price"] is not None:
            queryset = queryset.filter(price__lte=data["max_price"])
        if data["in_stock"]:
            queryset = queryset.filter(stock__gt=0)
        ordering = {
            "price_asc": ("price", "name"),
            "price_desc": ("-price", "name"),
            "name": ("name",),
        }.get(data["sort"], ("-created_at", "name"))
        return queryset.order_by(*ordering)


class ProductForm(forms.ModelForm):
    """Dashboard form for creating/editing products."""

    class Meta:
        model = Product
        fields = (
            "name",
            "sku",
            "category",
            "description",
            "price",
            "stock",
            "image",
            "is_active",
            "is_featured",
        )
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}

    def save(self, commit=True):
        if "image" in self.changed_data:
            # A new upload replaces any Wikimedia photo, so its credit must go too.
            self.instance.image_credit = ""
            self.instance.image_source_url = ""
        return super().save(commit=commit)


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "description", "image", "is_active")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
