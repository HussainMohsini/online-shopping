from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.index, name="index"),
    path("products/", views.product_list, name="product_list"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),
    path("products/<int:pk>/delete/", views.product_delete, name="product_delete"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_create, name="category_create"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("categories/<int:pk>/toggle/", views.category_toggle, name="category_toggle"),
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("orders/", views.order_list, name="order_list"),
    path("orders/<str:number>/", views.order_detail, name="order_detail"),
    path("orders/<str:number>/<slug:action>/", views.order_action, name="order_action"),
    path("refunds/", views.refund_list, name="refund_list"),
    path("refunds/<int:pk>/<slug:action>/", views.refund_action, name="refund_action"),
    path("payments/", views.payment_list, name="payment_list"),
    path("customers/", views.customer_list, name="customer_list"),
    path("customers/<int:pk>/", views.customer_detail, name="customer_detail"),
    path("customers/<int:pk>/toggle/", views.customer_toggle, name="customer_toggle"),
    path("inventory/", views.inventory_list, name="inventory"),
    path("inventory/adjust/", views.inventory_adjust, name="inventory_adjust"),
    path("reports/", views.reports, name="reports"),
    path("reports/export.csv", views.reports_export, name="reports_export"),
    path("settings/", views.shop_settings, name="settings"),
    path("activity/", views.activity_log, name="activity"),
]
