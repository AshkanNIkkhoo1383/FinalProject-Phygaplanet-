import json
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, F, Count
from django.http import JsonResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .forms import CheckoutForm, ProductReviewForm
from .models import Product, ProductInteraction, ProductReview
from music.models import Artist, Song
from .services.catalog import UI_CATEGORIES, UI_TYPE_MAP, product_to_ui, published_products
from .services.checkout import (
    CartValidationError,
    build_validated_cart,
    configured_order_creator,
    get_order_number,
)
from .services.interactions import ensure_session_key, record_product_interaction
from .services.recommendations import (
    get_content_recommendations,
    get_frequently_bought_together,
    get_personalized_recommendations,
)
from .services.reviews import refresh_product_rating


PAGE_SIZE = 12


def _source_from_request(request):
    allowed = {choice[0] for choice in ProductInteraction._meta.get_field("source").choices}
    source = request.GET.get("source", "direct")
    return source if source in allowed else "direct"


def _detail_context(product, *, review_form=None, request=None):
    related_qs = get_content_recommendations(product, limit=4)
    frequently_bought_qs = get_frequently_bought_together(product, limit=4)
    if request is not None:
        for placement, items in (("detail_related", related_qs), ("frequently_bought", frequently_bought_qs)):
            for position, item in enumerate(items, start=1):
                record_product_interaction(
                    request, item, event_type="impression", source="recommendation",
                    metadata={"placement": placement, "position": position, "algorithm": "content_or_association_v1"},
                )
    reviews = (
        ProductReview.objects.filter(product=product, status="approved")
        .select_related("user")[:8]
    )
    return {
        "product": product_to_ui(product),
        "related_products": [product_to_ui(item, source="recommendation") for item in related_qs],
        "frequently_bought_products": [
            product_to_ui(item, source="recommendation") for item in frequently_bought_qs
        ],
        "reviews": reviews,
        "review_form": review_form or ProductReviewForm(),
        "can_review": True,
    }


@require_GET
def site_home(request):
    """Render the PhygaPlanet night dashboard with real published catalog artists."""
    featured_artists = (
        Artist.objects.filter(songs__status=Song.Status.PUBLISHED)
        .annotate(
            published_song_count=Count(
                "songs",
                filter=Q(songs__status=Song.Status.PUBLISHED),
                distinct=True,
            )
        )
        .distinct()
        .order_by("-published_song_count", "name")[:8]
    )
    return render(request, "shop_ui/site_home.html", {
        "featured_artists": featured_artists,
        "artist_total": Artist.objects.filter(
            songs__status=Song.Status.PUBLISHED
        ).distinct().count(),
    })


@require_GET
def shop_home(request):
    """Show a user's behavior-based recommendations, with a popular fallback."""
    base = published_products()
    user = request.user if request.user.is_authenticated else None
    session_key = ensure_session_key(request)
    featured = get_personalized_recommendations(
        user,
        session_key=session_key,
        limit=4,
    )
    has_profile = bool(featured and getattr(featured[0], "recommendation_mode", "") == "personalized")
    newest = list(base.order_by("-created_at")[:4])

    # Store what was actually shown. These events are not used as preference
    # signals; they make later CTR/evaluation possible.
    for position, item in enumerate(featured, start=1):
        record_product_interaction(
            request, item, event_type="impression", source="recommendation",
            metadata={"placement": "home_featured", "position": position, "algorithm": "hybrid_mmr_v2"},
        )

    return render(request, "shop_ui/home.html", {
        "featured_products": [product_to_ui(item, featured=True, source="recommendation") for item in featured],
        "new_products": [product_to_ui(item, source="category") for item in newest],
        "show_personalized_recommendations": has_profile,
    })


@require_GET
def product_list(request):
    """Render a fully server-filtered catalogue with stable pagination."""
    base_queryset = published_products()
    queryset = base_queryset

    query = (request.GET.get("q") or "").strip()[:120]
    if query:
        # Match every search word against any searchable field. This lets a
        # shopper combine a product word with an artist/album word.
        search_fields = (
            "name",
            "artist_name",
            "album_name",
            "collection_name",
            "short_description",
            "description",
            "category__name",
        )
        for raw_token in query.split():
            token = raw_token.strip()
            if not token:
                continue
            # Persian users commonly type Arabic Yeh/Kaf variants.
            normalized_token = token.replace("ي", "ی").replace("ك", "ک")
            variants = {
                normalized_token,
                normalized_token.replace("ی", "ي").replace("ک", "ك"),
            }
            token_filter = Q()
            for variant in variants:
                for field in search_fields:
                    token_filter |= Q(**{f"{field}__icontains": variant})
                token_filter |= Q(
                    ai_status="processed",
                    ai_search_text__icontains=variant,
                )
            queryset = queryset.filter(token_filter)

    selected_category = request.GET.get("type", "all")
    if selected_category in UI_TYPE_MAP:
        queryset = queryset.filter(product_type__in=UI_TYPE_MAP[selected_category])
    else:
        selected_category = "all"

    selected_available = request.GET.get("available") in ("1", "true", "yes")
    if selected_available:
        queryset = queryset.filter(Q(stock_quantity__gt=0) | Q(allow_backorder=True))

    # The UI accepts Toman. Product prices are stored in their original currency;
    # the current shop convention converts IRR to Toman through this divisor.
    max_price_raw = (request.GET.get("max_price") or "").strip()
    selected_max_price = ""
    if max_price_raw:
        try:
            from .services.catalog import get_price_divisor
            display_max = Decimal(max_price_raw)
            if display_max >= 0:
                selected_max_price = str(display_max)
                raw_max = display_max * get_price_divisor("IRR")
                queryset = queryset.filter(effective_price__lte=raw_max)
        except (InvalidOperation, TypeError, ValueError):
            selected_max_price = ""

    valid_sorts = {"recommended", "price-asc", "price-desc", "name"}
    sort = request.GET.get("sort", "recommended")
    if sort not in valid_sorts:
        sort = "recommended"

    if sort == "price-asc":
        queryset = queryset.order_by("effective_price", "name")
    elif sort == "price-desc":
        queryset = queryset.order_by("-effective_price", "name")
    elif sort == "name":
        queryset = queryset.order_by("name")
    else:
        queryset = queryset.annotate(
            recommendation_activity=(
                F("purchase_count") * 10
                + F("cart_add_count") * 8
                + F("wishlist_count") * 7
                + F("view_count") * 2
            )
        ).order_by("-recommendation_activity", "-popularity_score", "-created_at")

    # Counts are based on the complete catalogue, not the current page or filters.
    catalog_categories = []
    for category in UI_CATEGORIES:
        catalog_categories.append({
            **category,
            "count": base_queryset.filter(product_type__in=UI_TYPE_MAP[category["slug"]]).count(),
        })

    paginator = Paginator(queryset, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page"))
    list_source = "search" if query else ("category" if selected_category != "all" else "direct")
    products = [product_to_ui(item, source=list_source) for item in page_obj.object_list]

    for position, item in enumerate(page_obj.object_list, start=1):
        record_product_interaction(
            request, item, event_type="impression", source=list_source,
            search_query=query,
            metadata={"placement": "product_list", "position": position, "sort": sort,
                      "category": selected_category},
        )

    query_params = request.GET.copy()
    query_params.pop("page", None)
    if selected_category == "memorabilia":
        selected_category_label = "یادگاری‌ها"
    else:
        selected_category_label = next(
            (item["name"] for item in UI_CATEGORIES if item["slug"] == selected_category),
            "همه کالاها",
        )

    return render(request, "shop_ui/product_list.html", {
        "products": products,
        "page_obj": page_obj,
        "result_count": paginator.count,
        "all_count": base_queryset.count(),
        "selected_category": selected_category,
        "selected_category_label": selected_category_label,
        "catalog_categories": catalog_categories,
        "selected_available": selected_available,
        "selected_max_price": selected_max_price,
        "search_query": query,
        "selected_sort": sort,
        "querystring": query_params.urlencode(),
    })

@require_GET
def product_detail(request, slug):
    product = get_object_or_404(published_products(), slug=slug)
    view_event = record_product_interaction(
        request,
        product,
        event_type="view",
        source=_source_from_request(request),
        search_query=request.GET.get("q", ""),
    )
    context = _detail_context(product, request=request)
    context["view_interaction_id"] = view_event.pk
    return render(request, "shop_ui/product_detail.html", context)


@require_GET
def cart_view(request):
    # The visual UI currently stores cart ids/quantities in localStorage.
    # Checkout posts only ids/quantities; server-side prices and stock are revalidated.
    return render(request, "shop_ui/cart.html")


@require_http_methods(["GET", "POST"])
@transaction.atomic
def checkout_view(request):
    if request.method == "GET":
        checkout_key = request.session.get("shop_checkout_key")
        if not checkout_key:
            checkout_key = str(uuid.uuid4())
            request.session["shop_checkout_key"] = checkout_key
        return render(request, "shop_ui/checkout.html", {
            "form": CheckoutForm(initial={"checkout_key": checkout_key, "payment_method": "test"}),
            "checkout_submit_url": reverse("shop:checkout"),
        })

    form = CheckoutForm(request.POST)
    if not form.is_valid():
        return render(request, "shop_ui/checkout.html", {
            "form": form,
            "checkout_submit_url": reverse("shop:checkout"),
        }, status=400)

    try:
        cart = build_validated_cart(form.cleaned_data["cart_payload"])
    except CartValidationError as exc:
        form.add_error(None, str(exc))
        return render(request, "shop_ui/checkout.html", {
            "form": form,
            "checkout_submit_url": reverse("shop:checkout"),
        }, status=400)

    creator = configured_order_creator()
    buyer_data = {
        key: value for key, value in form.cleaned_data.items()
        if key not in {"cart_payload"}
    }

    if creator is None:
        return render(request, "shop_ui/checkout_review.html", {
            "buyer_data": buyer_data,
            "cart": cart,
            "order_creation_enabled": False,
        })

    order_items = [
        {
            "product": line["product"],
            "product_id": line["product"].pk,
            "quantity": line["quantity"],
            "unit_price": line["unit_price_raw"],
            "line_total": line["line_total_raw"],
            "currency_code": line["product"].currency_code,
        }
        for line in cart["lines"]
    ]
    try:
        order_result = creator(
            request=request,
            buyer_data=buyer_data,
            items=order_items,
            subtotal_raw=cart["subtotal_raw"],
            currency_code=cart["currency_code"],
        )
    except Exception as exc:
        # Expected order/stock/payment errors are shown safely; unexpected exceptions
        # are re-raised so they remain visible in server logs during development.
        from orders.services.checkout import OrderCreationError
        if isinstance(exc, OrderCreationError):
            form.add_error(None, str(exc))
            return render(request, "shop_ui/checkout.html", {
                "form": form,
                "checkout_submit_url": reverse("shop:checkout"),
            }, status=400)
        raise

    order_number = get_order_number(order_result)
    request.session.pop("shop_checkout_key", None)
    tracking_url = reverse("orders:track", kwargs={"tracking_token": order_result.tracking_token})
    return render(request, "shop_ui/order_success.html", {
        "order": order_result,
        "order_number": order_number,
        "tracking_url": tracking_url,
    })


@login_required
@require_POST
def submit_review(request, slug):
    product = get_object_or_404(Product, slug=slug, status="published", category__is_active=True)
    form = ProductReviewForm(request.POST)
    if not form.is_valid():
        context = _detail_context(product, review_form=form, request=request)
        return render(request, "shop_ui/product_detail.html", context, status=400)

    ProductReview.objects.update_or_create(
        user=request.user,
        product=product,
        defaults={
            "rating": form.cleaned_data["rating"],
            "title": form.cleaned_data["title"],
            "comment": form.cleaned_data["comment"],
            "status": "pending",
        },
    )
    refresh_product_rating(product.pk)
    messages.success(request, "نظر تو ثبت شد و پس از بررسی نمایش داده می‌شود.")
    return redirect(f"{reverse('shop:product_detail', kwargs={'slug': slug})}#reviews")


@require_POST
def track_cart_interaction(request):
    """Record an add-to-cart event sent by the shop JavaScript."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        product_id = int(payload.get("product_id"))
        quantity = int(payload.get("quantity", 1))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
        return HttpResponseBadRequest("Invalid interaction payload")

    if product_id <= 0 or quantity < 1 or quantity > 50:
        return HttpResponseBadRequest("Invalid product or quantity")

    product = get_object_or_404(Product, pk=product_id, status="published", category__is_active=True)
    record_product_interaction(
        request,
        product,
        event_type="cart",
        source="direct",
        quantity=quantity,
        metadata={"via": "shop_ui"},
    )
    return JsonResponse({"ok": True})


@require_POST
def track_view_dwell(request):
    """Attach visible time to the exact product-view event created for this page."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        product_id = int(payload.get("product_id"))
        interaction_id = int(payload.get("interaction_id"))
        dwell_seconds = int(payload.get("dwell_time_seconds", 0))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
        return HttpResponseBadRequest("Invalid view interaction payload")

    if product_id <= 0 or interaction_id <= 0 or dwell_seconds < 0:
        return HttpResponseBadRequest("Invalid view interaction values")

    dwell_seconds = min(3600, dwell_seconds)
    session_key = ensure_session_key(request)
    user = request.user if request.user.is_authenticated else None

    event = ProductInteraction.objects.filter(
        pk=interaction_id,
        product_id=product_id,
        event_type="view",
        user=user,
        session_key=session_key,
        created_at__gte=timezone.now() - timedelta(hours=24),
    ).first()

    if event is None:
        return JsonResponse({"ok": True, "recorded": False})

    # Several visibility/pagehide notifications can be sent for one page view.
    # Store the cumulative visible time, never add duplicate requests together.
    event.dwell_time_seconds = max(event.dwell_time_seconds, dwell_seconds)
    event.save(update_fields=["dwell_time_seconds"])

    return JsonResponse({"ok": True, "recorded": True})
