from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import ProfileForm, RegistrationForm, UserDetailsForm
from .models import get_profile


def register(request):
    if request.user.is_authenticated:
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
    return render(
        request,
        "accounts/profile.html",
        {"user_form": user_form, "profile_form": profile_form},
    )
