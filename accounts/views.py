from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import (
    DeliveryAddressForm,
    ProfileForm,
    RegistrationForm,
    UserDetailsForm,
)
from .models import DeliveryAddress, get_profile


class RoleBasedLoginView(LoginView):
    """Customers land on the storefront; staff land on the admin dashboard."""

    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        if redirect_to:
            return redirect_to
        if self.request.user.is_staff:
            return reverse("dashboard:index")
        return reverse("products:home")


def register(request):
    if request.user.is_authenticated:
        if request.user.is_staff:
            return redirect("dashboard:index")
        return redirect("products:home")
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Welcome! Your account has been created.")
        return redirect("products:home")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    profile_obj = get_profile(request.user)
    user_form = UserDetailsForm(
        request.POST if request.method == "POST" else None, instance=request.user, prefix="user"
    )
    profile_form = ProfileForm(
        request.POST if request.method == "POST" else None, instance=profile_obj, prefix="profile"
    )
    if request.method == "POST" and user_form.is_valid() and profile_form.is_valid():
        user_form.save()
        profile_form.save()
        messages.success(request, "Your profile has been updated.")
        return redirect("accounts:profile")
    addresses = DeliveryAddress.objects.filter(user=request.user)
    return render(
        request,
        "accounts/profile.html",
        {
            "user_form": user_form,
            "profile_form": profile_form,
            "addresses": addresses,
            "address_form": DeliveryAddressForm(),
        },
    )


@login_required
@require_POST
def address_create(request):
    form = DeliveryAddressForm(request.POST)
    if form.is_valid():
        address = form.save(commit=False)
        address.user = request.user
        if not DeliveryAddress.objects.filter(user=request.user).exists():
            address.is_default = True
        address.save()
        messages.success(request, "Delivery address saved.")
    else:
        messages.error(request, "Could not save that address. Check the form and try again.")
    return redirect("accounts:profile")


@login_required
@require_POST
def address_delete(request, pk):
    address = get_object_or_404(DeliveryAddress, pk=pk, user=request.user)
    address.delete()
    messages.success(request, "Delivery address removed.")
    return redirect("accounts:profile")


@login_required
@require_POST
def address_set_default(request, pk):
    address = get_object_or_404(DeliveryAddress, pk=pk, user=request.user)
    address.is_default = True
    address.save()
    messages.success(request, "Default delivery address updated.")
    return redirect("accounts:profile")
