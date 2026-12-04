from django.conf import settings
from django.shortcuts import get_object_or_404, render

from core.pagination import paginate, querystring_without_page

from .forms import ProductFilterForm
from .models import Category, Product


def home(request):
    available = Product.objects.available().select_related("category")
    featured = list(available.filter(is_featured=True).order_by("-updated_at", "name")[:8])
    if len(featured) < 8:
        exclude_ids = [p.pk for p in featured]
        featured.extend(
            list(
                available.exclude(pk__in=exclude_ids)
                .order_by("-created_at")[: 8 - len(featured)]
            )
        )
    categories = Category.objects.filter(is_active=True)
    context = {"products": featured, "categories": categories}
    return render(request, "products/home.html", context)


def product_list(request, slug=None):
    """Listing + search + filters. With ``slug`` it is a category page."""
    category = None
    if slug is not None:
        category = get_object_or_404(Category, slug=slug, is_active=True)
    params = request.GET.copy()
    if category is not None:
        params["category"] = category.slug
    form = ProductFilterForm(params or None)
    queryset = Product.objects.available().select_related("category")
    queryset = form.apply(queryset)
    page = paginate(request, queryset, settings.PRODUCTS_PER_PAGE)
    return render(
        request,
        "products/list.html",
        {
            "form": form,
            "page": page,
            "category": category,
            "categories": Category.objects.filter(is_active=True),
            "querystring": querystring_without_page(request),
        },
    )


def product_detail(request, slug):
    product = get_object_or_404(Product.objects.available().select_related("category"), slug=slug)
    related = (
        Product.objects.available().filter(category=product.category).exclude(pk=product.pk)[:4]
    )
    return render(request, "products/detail.html", {"product": product, "related": related})
