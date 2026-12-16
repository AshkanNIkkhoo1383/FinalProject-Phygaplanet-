from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_http_methods

from .forms import (
    ProfileUpdateForm,
    RegisterForm,
    StyledAuthenticationForm,
    UserProfileForm,
)
from .models import UserProfile


@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:profile")

    form = RegisterForm(data=request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            UserProfile.objects.get_or_create(user=user)

        # Explicit backend keeps registration working if the project later
        # configures more than one authentication backend.
        backend = settings.AUTHENTICATION_BACKENDS[0]
        login(request, user, backend=backend)
        messages.success(request, "حساب کاربری شما با موفقیت ساخته شد.")
        return redirect("accounts:profile")

    return render(request, "accounts/register.html", {"form": form})


class AccountLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = StyledAuthenticationForm
    redirect_authenticated_user = True


class AccountLogoutView(LogoutView):
    # Django's LogoutView accepts POST; the templates submit a CSRF-protected form.
    next_page = reverse_lazy("accounts:login")


@login_required
def profile_view(request):
    profile, _created = UserProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        user_form = ProfileUpdateForm(request.POST, instance=request.user)
        profile_form = UserProfileForm(request.POST, instance=profile)
        if user_form.is_valid() and profile_form.is_valid():
            with transaction.atomic():
                user_form.save()
                profile_form.save()
            messages.success(request, "اطلاعات پروفایل با موفقیت به‌روزرسانی شد.")
            return redirect("accounts:profile")
    else:
        user_form = ProfileUpdateForm(instance=request.user)
        profile_form = UserProfileForm(instance=profile)

    return render(request, "accounts/profile.html", {
        "user_form": user_form,
        "profile_form": profile_form,
        "profile": profile,
    })
