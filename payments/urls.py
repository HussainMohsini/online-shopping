from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    path("<str:number>/pay/", views.pay, name="pay"),
]
