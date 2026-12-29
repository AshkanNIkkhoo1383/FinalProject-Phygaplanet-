from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone

from orders.models import Order
from shop.models import ProductInteraction
from shop.services.catalog import TYPE_CATEGORY_MAP, UI_CATEGORIES, product_to_ui
from shop.services.interactions import ensure_session_key
from shop.services.recommendations import get_personalized_recommendations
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

    # Combine account history with anonymous activity from the same browser
    # session, so useful behaviour is not lost after a guest logs in.
    session_key = ensure_session_key(request)
    activity_scope = Q(user=request.user)
    if session_key:
        activity_scope |= Q(user__isnull=True, session_key=session_key)

    recent_cutoff = timezone.now() - timedelta(days=90)
    activity = (
        ProductInteraction.objects.filter(
            activity_scope,
            created_at__gte=recent_cutoff,
            product__status="published",
            product__category__is_active=True,
        )
        .exclude(event_type="impression")
        .select_related("product", "product__category")
        .order_by("-created_at")
    )

    view_count = activity.filter(event_type="view").count()
    favorite_count = activity.filter(event_type="wishlist").count()
    cart_count = activity.filter(event_type="cart").count()
    activity_count = activity.count()

    recent_events = list(activity[:8])
    event_labels = {
        "view": "مشاهده کالا",
        "click": "باز کردن کالا",
        "wishlist": "افزودن به علاقه‌مندی‌ها",
        "cart": "افزودن به سبد خرید",
        "purchase": "ثبت خرید",
        "compare": "مقایسه کالا",
        "share": "اشتراک‌گذاری کالا",
    }
    recent_products = []
    seen_product_ids = set()
    for event in recent_events:
        event.display_label = event_labels.get(
            event.event_type, "فعالیت در فروشگاه"
        )
        if event.product_id not in seen_product_ids:
            seen_product_ids.add(event.product_id)
            recent_products.append(product_to_ui(event.product, source="direct"))
        if len(recent_products) >= 4:
            break

    # Aggregate behaviour by the shopper-facing category, not raw DB labels.
    category_totals = {}
    category_activity = (
        activity.filter(
            event_type__in=("view", "click", "wishlist", "cart", "purchase")
        )
        .order_by()
        .values("product__product_type")
        .annotate(total=Count("id"))
    )
    for row in category_activity:
        category_slug = TYPE_CATEGORY_MAP.get(
            row["product__product_type"], "other"
        )
        category_totals[category_slug] = (
            category_totals.get(category_slug, 0) + row["total"]
        )

    category_labels = {item["slug"]: item["name"] for item in UI_CATEGORIES}
    most_explored_category = ""
    if category_totals:
        most_explored_slug = max(category_totals, key=category_totals.get)
        most_explored_category = category_labels.get(
            most_explored_slug, "یادگاری موسیقی"
        )

    if most_explored_category:
        profile_insight = (
            f"در ۹۰ روز اخیر بیشتر با دسته «{most_explored_category}» تعامل داشته‌ای. "
            "پیشنهادهای این صفحه با توجه به همین رفتار و انتخاب‌هایت مرتب می‌شوند."
        )
    elif activity_count:
        profile_insight = (
            "هنوز دسته غالبی از رفتار خریدت مشخص نشده؛ با ادامه گشت‌وگذار، "
            "پیشنهادها به‌تدریج دقیق‌تر می‌شوند."
        )
    else:
        profile_insight = (
            "هنوز سابقه‌ای از فعالیت فروشگاهی در این حساب ثبت نشده است. "
            "با دیدن کالاها و افزودن موارد دلخواه به سبد، پیشنهادهای شخصی شکل می‌گیرند."
        )

    recommendations = get_personalized_recommendations(
        request.user,
        session_key=session_key,
        limit=4,
    )
    has_personalized_recommendations = bool(
        recommendations
        and getattr(recommendations[0], "recommendation_mode", "") == "personalized"
    )
    recommendation_cards = [
        product_to_ui(product, featured=True, source="recommendation")
        for product in recommendations
    ]

    orders = Order.objects.filter(user=request.user).order_by("-created_at")
    latest_order = orders.first()

    return render(request, "accounts/profile.html", {
        "user_form": user_form,
        "profile_form": profile_form,
        "profile": profile,
        "display_name": (
            profile.display_name
            or request.user.get_full_name()
            or request.user.username
        ),
        "view_count": view_count,
        "favorite_count": favorite_count,
        "cart_count": cart_count,
        "activity_count": activity_count,
        "recent_events": recent_events,
        "recent_products": recent_products,
        "most_explored_category": most_explored_category,
        "profile_insight": profile_insight,
        "recommendation_cards": recommendation_cards,
        "has_personalized_recommendations": has_personalized_recommendations,
        "orders_count": orders.count(),
        "latest_order": latest_order,
    })
