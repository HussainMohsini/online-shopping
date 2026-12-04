from django.urls import path

from . import views

app_name = "cart"

urlpatterns = [
    path("", views.cart_detail, name="detail"),
    path("add/<int:product_id>/", views.add, name="add"),
    path("items/<int:item_id>/update/", views.update, name="update"),
    path("items/<int:item_id>/remove/", views.remove, name="remove"),
]
