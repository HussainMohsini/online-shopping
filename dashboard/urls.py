from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.index, name="index"),
    path("products/", views.product_list, name="product_list"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("categories/<int:pk>/toggle/", views.category_toggle, name="category_toggle"),
    path("orders/", views.order_list, name="order_list"),
    path("orders/<str:number>/", views.order_detail, name="order_detail"),
    path("orders/<str:number>/<slug:action>/", views.order_action, name="order_action"),
    path("refunds/", views.refund_list, name="refund_list"),
    path("refunds/<int:pk>/<slug:action>/", views.refund_action, name="refund_action"),
    path("payments/", views.payment_list, name="payment_list"),
    path("customers/", views.customer_list, name="customer_list"),
    path("customers/<int:pk>/toggle/", views.customer_toggle, name="customer_toggle"),
]
