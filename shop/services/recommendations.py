"""Lightweight recommendation services for PhygaPlanet's shop.

The first version deliberately uses the Django ORM and Python only. It is
suitable for a small catalogue and can later be replaced by offline-trained
models without changing the view/template contract.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any

from django.db.models import Count, Q
from django.utils import timezone

from orders.models import Order, OrderItem

from ..models import Product, ProductInteraction
from .catalog import published_products


# Explicit, explainable starting weights. Revisit these after measuring CTR and
# purchase conversion on real traffic.
INTERACTION_WEIGHTS = {
    "purchase": 5.0,
    "cart": 4.0,
    "wishlist": 3.5,
    "compare": 1.8,
    "view": 0.8,
    "click": 0.6,
    "share": 0.5,
}

# Feature weights used by the content-based similarity component.
FEATURE_WEIGHTS = {
    "product_type": 2.0,
    "category": 2.0,
    "artist": 4.0,
    "album": 2.0,
    "collection": 1.5,
    "genres": 3.0,
    "tags": 1.5,
    "audience": 1.0,
}

PROFILE_DAYS = 180
MAX_PROFILE_EVENTS = 500


def _tokens(value: Any) -> set[str]:
    """Convert a JSON/string field into normalized comparison tokens."""
    result: set[str] = set()

    if value is None:
        return result
    if isinstance(value, dict):
        for key, item in value.items():
            result.update(_tokens(key))
            result.update(_tokens(item))
        return result
    if isinstance(value, (list, tuple, set)):
        for item in value:
            result.update(_tokens(item))
        return result

    text = " ".join(str(value).casefold().split())
    if not text:
        return result

    # Keep the complete value as well as useful words. This helps both exact
    # values (e.g. "Pink Floyd") and partial matching.
    result.add(text)
    result.update(word for word in text.replace("_", " ").split() if len(word) > 1)
    return result


def _product_features(product: Product) -> dict[str, set[str]]:
    category_values = {str(product.category_id)} if product.category_id else set()
    if getattr(product, "category", None):
        category_values.update(_tokens(product.category.name))

    return {
        "product_type": _tokens(product.product_type),
        "category": category_values,
        "artist": _tokens(product.artist_name),
        "album": _tokens(product.album_name),
        "collection": _tokens(product.collection_name),
        "genres": _tokens(product.music_genres),
        "tags": _tokens(product.tags),
        "audience": _tokens(product.target_audience),
    }


def content_similarity(left: Product, right: Product) -> float:
    """Weighted Jaccard similarity over the structured product attributes."""
    left_features = _product_features(left)
    right_features = _product_features(right)

    weighted_score = 0.0
    available_weight = 0.0

    for feature_name, feature_weight in FEATURE_WEIGHTS.items():
        left_values = left_features[feature_name]
        right_values = right_features[feature_name]
        if not left_values or not right_values:
            continue

        union = left_values | right_values
        if not union:
            continue
        overlap = left_values & right_values
        weighted_score += feature_weight * (len(overlap) / len(union))
        available_weight += feature_weight

    if available_weight == 0:
        return 0.0
    return weighted_score / available_weight


def _popularity(product: Product) -> float:
    try:
        value = float(product.popularity_score or 0)
    except (TypeError, ValueError):
        value = 0.0
    return max(0.0, min(1.0, value))


def _available_candidates(exclude_ids=None):
    # Do not recommend unavailable products unless the shop explicitly
    # accepts backorders.
    queryset = published_products().filter(
        Q(stock_quantity__gt=0) | Q(allow_backorder=True)
    )
    if exclude_ids:
        queryset = queryset.exclude(pk__in=exclude_ids)
    return queryset


def _popular_products(*, limit: int, exclude_ids=None) -> list[Product]:
    queryset = _available_candidates(exclude_ids=exclude_ids)
    results = list(
        queryset.order_by("-popularity_score", "-purchase_count", "-view_count", "-created_at")[:limit]
    )
    if results:
        for product in results:
            product.recommendation_mode = "popular"
        return results

    # Preserve the old shop behaviour in a new/empty inventory where stock has
    # not been entered yet. The UI will still show the correct stock status.
    fallback = published_products()
    if exclude_ids:
        fallback = fallback.exclude(pk__in=exclude_ids)
    fallback_products = list(
        fallback.order_by("-popularity_score", "-purchase_count", "-view_count", "-created_at")[:limit]
    )
    for product in fallback_products:
        product.recommendation_mode = "popular"
    return fallback_products


def user_has_shop_history(user) -> bool:
    """True when the authenticated user has at least one usable shop event."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return ProductInteraction.objects.filter(
        user=user,
        created_at__gte=timezone.now() - timedelta(days=PROFILE_DAYS),
        event_type__in=tuple(INTERACTION_WEIGHTS.keys()),
    ).exists()


def _user_seed_products(user) -> tuple[dict[int, float], dict[int, Product]]:
    """Build a weighted preference profile from recent interactions."""
    cutoff = timezone.now() - timedelta(days=PROFILE_DAYS)
    interactions = (
        ProductInteraction.objects.filter(
            user=user,
            created_at__gte=cutoff,
            event_type__in=tuple(INTERACTION_WEIGHTS.keys()),
        )
        .select_related("product", "product__category")
        .order_by("-created_at")[:MAX_PROFILE_EVENTS]
    )

    weights: dict[int, float] = defaultdict(float)
    products: dict[int, Product] = {}
    now = timezone.now()

    for event in interactions:
        product = event.product
        if not product or product.status != "published":
            continue
        base_weight = INTERACTION_WEIGHTS.get(event.event_type, 0.0)
        if base_weight <= 0:
            continue

        age_days = max(0.0, (now - event.created_at).total_seconds() / 86400.0)
        recency_factor = max(0.20, 1.0 - (age_days / PROFILE_DAYS))
        quantity_factor = 1.0
        if event.event_type in {"purchase", "cart"}:
            quantity_factor = min(3.0, max(1.0, float(event.quantity or 1)))

        weights[product.pk] += base_weight * recency_factor * quantity_factor
        products[product.pk] = product

    return dict(weights), products


def _rank_from_seeds(
    seeds: dict[int, tuple[Product, float]],
    *,
    limit: int,
    exclude_ids=None,
    popularity_weight: float = 0.15,
) -> list[Product]:
    candidates = list(_available_candidates(exclude_ids=exclude_ids))
    if not candidates or not seeds:
        return []

    seed_total = sum(max(0.0, weight) for _, weight in seeds.values())
    if seed_total <= 0:
        return []

    ranked: list[tuple[float, float, int, Product]] = []
    best_personal_score = 0.0

    for candidate in candidates:
        personal_score = 0.0
        for seed_product, seed_weight in seeds.values():
            personal_score += content_similarity(seed_product, candidate) * seed_weight
        personal_score /= seed_total
        best_personal_score = max(best_personal_score, personal_score)

        final_score = (1.0 - popularity_weight) * personal_score + popularity_weight * _popularity(candidate)
        ranked.append((final_score, personal_score, candidate.purchase_count or 0, candidate))

    # If the available catalogue has no meaningful feature overlap, use the
    # transparent popularity fallback rather than pretending the result is
    # personalized.
    if best_personal_score < 0.03:
        return []

    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    result = []
    for final_score, personal_score, _purchase_count, product in ranked[:limit]:
        product.recommendation_score = round(final_score, 5)
        product.personalization_score = round(personal_score, 5)
        result.append(product)
    return result


def get_personalized_recommendations(user, *, limit: int = 4) -> list[Product]:
    """Hybrid recommendation for a user, with popularity fallback for guests.

    The content-based component compares product metadata. The user profile is
    built from weighted recent interactions. Popularity provides a small
    tie-breaker and a cold-start fallback.
    """
    limit = max(1, min(int(limit), 24))
    if not user or not getattr(user, "is_authenticated", False):
        return _popular_products(limit=limit)

    weights, seed_products = _user_seed_products(user)
    if not weights:
        return _popular_products(limit=limit)

    seeds = {
        product_id: (seed_products[product_id], weight)
        for product_id, weight in weights.items()
        if product_id in seed_products
    }
    recommendations = _rank_from_seeds(
        seeds,
        limit=limit,
        exclude_ids=set(weights),
    )
    if recommendations:
        for product in recommendations:
            product.recommendation_mode = "personalized"
        return recommendations

    return _popular_products(limit=limit, exclude_ids=set(weights)) or _popular_products(limit=limit)


def get_content_recommendations(product: Product, *, limit: int = 4) -> list[Product]:
    """Find products with similar structured attributes for a product page."""
    limit = max(1, min(int(limit), 24))
    seed = {product.pk: (product, 1.0)}
    recommendations = _rank_from_seeds(
        seed,
        limit=limit,
        exclude_ids={product.pk},
        popularity_weight=0.10,
    )
    if recommendations:
        for item in recommendations:
            item.recommendation_mode = "content_based"
        return recommendations

    # Sparse metadata fallback: keep recommendations within the same product
    # type/category before falling back to overall popularity.
    candidates = _available_candidates(exclude_ids={product.pk})
    if product.category_id:
        candidates = candidates.filter(category_id=product.category_id)
    else:
        candidates = candidates.filter(product_type=product.product_type)
    fallback = list(candidates.order_by("-popularity_score", "-purchase_count", "-created_at")[:limit])
    if fallback:
        for item in fallback:
            item.recommendation_mode = "content_based_fallback"
        return fallback

    candidates = published_products().exclude(pk=product.pk)
    if product.category_id:
        candidates = candidates.filter(category_id=product.category_id)
    else:
        candidates = candidates.filter(product_type=product.product_type)
    fallback = list(candidates.order_by("-popularity_score", "-purchase_count", "-created_at")[:limit])
    for item in fallback:
        item.recommendation_mode = "popular_fallback"
    return fallback


def get_frequently_bought_together(
    product: Product,
    *,
    limit: int = 4,
    min_orders: int = 2,
) -> list[Product]:
    """Return item-to-item association rules from paid orders.

    For A -> B, confidence is paid orders containing both A and B divided by
    paid orders containing A. Lift compares that confidence with the ordinary
    frequency of B. `min_orders` avoids displaying rules based on one-off data.
    """
    limit = max(1, min(int(limit), 12))
    min_orders = max(1, int(min_orders))
    paid = Order.PaymentStatus.PAID

    source_order_ids = list(
        OrderItem.objects.filter(
            product_id=product.pk,
            order__payment_status=paid,
        )
        .values_list("order_id", flat=True)
        .distinct()
    )
    source_order_count = len(source_order_ids)
    if source_order_count < min_orders:
        return []

    pair_rows = list(
        OrderItem.objects.filter(
            order_id__in=source_order_ids,
            order__payment_status=paid,
            product__isnull=False,
        )
        .exclude(product_id=product.pk)
        .values("product_id")
        .annotate(pair_order_count=Count("order_id", distinct=True))
        .filter(pair_order_count__gte=min_orders)
        .order_by("-pair_order_count")[:50]
    )
    if not pair_rows:
        return []

    candidate_ids = [row["product_id"] for row in pair_rows]
    total_paid_orders = Order.objects.filter(payment_status=paid).count()
    if total_paid_orders <= 0:
        return []

    candidate_order_counts = {
        row["product_id"]: row["order_count"]
        for row in OrderItem.objects.filter(
            order__payment_status=paid,
            product_id__in=candidate_ids,
        )
        .values("product_id")
        .annotate(order_count=Count("order_id", distinct=True))
    }

    products_by_id = {
        item.pk: item
        for item in Product.objects.filter(
            pk__in=candidate_ids,
            status="published",
            category__is_active=True,
        ).select_related("category").prefetch_related("images")
    }

    ranked = []
    for row in pair_rows:
        candidate_id = row["product_id"]
        candidate = products_by_id.get(candidate_id)
        if candidate is None or not candidate.is_in_stock:
            continue

        pair_count = int(row["pair_order_count"])
        candidate_count = int(candidate_order_counts.get(candidate_id, 0))
        confidence = pair_count / source_order_count
        support = pair_count / total_paid_orders
        candidate_probability = candidate_count / total_paid_orders
        lift = confidence / candidate_probability if candidate_probability else 0.0

        candidate.association_pair_orders = pair_count
        candidate.association_support = round(support, 5)
        candidate.association_confidence = round(confidence, 5)
        candidate.association_lift = round(lift, 5)
        candidate.recommendation_mode = "association_rule"
        ranked.append((lift, confidence, pair_count, candidate))

    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [row[3] for row in ranked[:limit]]
