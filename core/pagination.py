from django.core.paginator import Paginator


def paginate(request, queryset, per_page):
    """Return a Page for ``?page=N``; invalid values fall back safely."""
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def querystring_without_page(request):
    """Current query string minus ``page`` (for pagination links)."""
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()
