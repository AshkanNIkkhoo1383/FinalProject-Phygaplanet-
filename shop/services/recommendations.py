"""Lightweight recommendation services for PhygaPlanet's shop.

The first version deliberately uses the Django ORM and Python only. It is
suitable for a small catalogue and can later be replaced by offline-trained
models without changing the view/template contract.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from math import log1p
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
    "cluster": 2.0,
    "price_segment": 0.8,
    "ai_keywords": 2.0,
    "ai_attributes": 1.5,
    "specifications": 1.0,
}

PROFILE_DAYS = 180
MAX_PROFILE_EVENTS = 500
MAX_PROFILE_SEEDS = 40
MMR_RELEVANCE_WEIGHT = 0.82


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
        "cluster": _tokens(product.cluster_label),
        "price_segment": _tokens(product.price_segment),
        "ai_keywords": _tokens(
            product.ai_keywords if product.ai_status == "processed" else []
        ),
        "ai_attributes": _tokens(
            product.ai_extracted_attributes
            if product.ai_status == "processed" else {}
        ),
        "specifications": _tokens(product.specifications),
    }


def content_similarity(left: Product, right: Product) -> float:
    """Weighted Jaccard similarity over the structured product attributes."""
    left_features = _product_features(left)
    right_features = _product_features(right)

    # Product type/category alone are too broad to establish taste
    # (e.g. every physical album would otherwise look like a perfect match).
    informative_features = (
        "artist", "album", "collection", "genres", "tags",
        "audience", "cluster", "ai_keywords", "ai_attributes",
        "specifications",
    )
    has_informative_overlap = any(
        left_features[name] & right_features[name]
        for name in informative_features
    )
    if not has_informative_overlap:
        return 0.0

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
    """Return a stored, normalized popularity value."""
    try:
        value = float(product.popularity_score or 0)
    except (TypeError, ValueError):
        value = 0.0
    return max(0.0, min(1.0, value))


def _engagement_strength(product: Product) -> float:
    """Blend actual shop outcomes, giving purchases more weight than views."""
    return (
        5.0 * max(0, int(product.purchase_count or 0))
        + 4.0 * max(0, int(product.cart_add_count or 0))
        + 3.5 * max(0, int(product.wishlist_count or 0))
        + 0.8 * max(0, int(product.view_count or 0))
    )


def _popularity_scores(products: list[Product]) -> dict[int, float]:
    """Combine stored popularity with fresh interaction counters.

    Log normalization limits the effect of a few high-volume products and
    means the fallback still works before an offline popularity job is run.
    """
    strengths = {item.pk: _engagement_strength(item) for item in products}
    maximum = max(strengths.values(), default=0.0)
    denominator = log1p(maximum) if maximum > 0 else 0.0
    scores = {}
    for item in products:
        observed = (
            log1p(strengths[item.pk]) / denominator
            if denominator > 0 else 0.0
        )
        scores[item.pk] = max(
            0.0,
            min(1.0, 0.65 * observed + 0.35 * _popularity(item)),
        )
    return scores


def _rank_popular_products(products: list[Product], *, limit: int) -> list[Product]:
    scores = _popularity_scores(products)
    has_engagement_data = any(score > 0 for score in scores.values())
    reason = (
        "از محصولات پرتعامل فروشگاه"
        if has_engagement_data
        else "از محصولات در دسترس فروشگاه"
    )
    products.sort(
        key=lambda item: (
            scores.get(item.pk, 0.0),
            item.purchase_count or 0,
            item.cart_add_count or 0,
            item.view_count or 0,
            item.created_at,
        ),
        reverse=True,
    )
    for item in products[:limit]:
        item.recommendation_mode = "popular"
        item.recommendation_score = round(scores.get(item.pk, 0.0), 5)
        item.recommendation_reason = reason
    return products[:limit]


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
    candidates = list(_available_candidates(exclude_ids=exclude_ids))
    if not candidates:
        # Keep the storefront usable while inventory data is being entered.
        fallback = published_products()
        if exclude_ids:
            fallback = fallback.exclude(pk__in=exclude_ids)
        candidates = list(fallback)
    return _rank_popular_products(candidates, limit=limit)


def _profile_interactions(user=None, *, session_key: str = ""):
    """Return only this account's events and/or this anonymous session's events."""
    queryset = ProductInteraction.objects.filter(
        created_at__gte=timezone.now() - timedelta(days=PROFILE_DAYS),
        event_type__in=tuple(INTERACTION_WEIGHTS.keys()),
    )
    is_authenticated = bool(user and getattr(user, "is_authenticated", False))

    if is_authenticated:
        if session_key:
            queryset = queryset.filter(
                Q(user=user) | Q(user__isnull=True, session_key=session_key)
            )
        else:
            queryset = queryset.filter(user=user)
    elif session_key:
        queryset = queryset.filter(user__isnull=True, session_key=session_key)
    else:
        return queryset.none()

    return queryset


def user_has_shop_history(user=None, *, session_key: str = "") -> bool:
    """True when this account or anonymous session has usable shop events."""
    return _profile_interactions(user, session_key=session_key).exists()


def _user_seed_products(
    user=None,
    *,
    session_key: str = "",
) -> tuple[dict[int, float], dict[int, Product]]:
    """Build a weighted preference profile from recent account/session events."""
    interactions = (
        _profile_interactions(user, session_key=session_key)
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

        dwell_factor = 1.0
        if event.event_type == "view":
            dwell_factor += min(120, max(0, int(event.dwell_time_seconds or 0))) / 120.0

        source_factor = 1.0
        if event.source == "recommendation" and event.event_type in {"view", "click"}:
            source_factor = 1.25
        elif event.source == "search" and event.event_type in {"view", "click"}:
            source_factor = 1.10

        weights[product.pk] += (
            base_weight * recency_factor * quantity_factor
            * dwell_factor * source_factor
        )
        products[product.pk] = product

    return dict(weights), products


def _recommendation_reason(
    product: Product,
    seeds: dict[int, tuple[Product, float]],
) -> str:
    """Explain a recommendation using a feature actually shared with a seed."""
    candidate_features = _product_features(product)
    priorities = (
        ("artist", "هنرمند مشترک با محصولاتی که بررسی کرده‌ای"),
        ("genres", "نزدیک به سبک موسیقی موردعلاقه‌ات"),
        ("collection", "از مجموعه‌ای نزدیک به سلیقه‌ات"),
        ("album", "مرتبط با آلبوم‌هایی که دیده‌ای"),
        ("ai_keywords", "دارای کلیدواژه‌های مشترک با سلیقه‌ات"),
        ("ai_attributes", "دارای ویژگی‌های مشابه در مشخصات محصول"),
        ("cluster", "از گروهی مشابه محصولات مورد توجهت"),
        ("specifications", "دارای مشخصات مشترک با انتخاب‌های قبلی‌ات"),
        ("price_segment", "در بازه قیمتی مشابه انتخاب‌های قبلی‌ات"),
        ("product_type", "در نوع یادگاری‌هایی که به آن علاقه نشان داده‌ای"),
        ("category", "در دسته‌ای نزدیک به انتخاب‌های قبلی‌ات"),
        ("tags", "دارای ویژگی‌های مشترک با انتخاب‌های قبلی‌ات"),
        ("audience", "متناسب با نوع کلکسیون مورد توجهت"),
    )
    for feature_name, label in priorities:
        candidate_values = candidate_features[feature_name]
        if not candidate_values:
            continue
        for seed_product, _weight in seeds.values():
            if candidate_values & _product_features(seed_product)[feature_name]:
                return label
    return "بر اساس رفتار اخیرت در فروشگاه"


def _diversify_ranked(
    ranked: list[tuple[float, float, int, Product]],
    *,
    limit: int,
) -> list[Product]:
    """Use a small MMR rerank so the short list is relevant but not repetitive."""
    remaining = list(ranked)
    selected: list[Product] = []

    while remaining and len(selected) < limit:
        best_index = 0
        best_key = None
        for index, row in enumerate(remaining):
            base_score, personal_score, purchase_count, candidate = row
            redundancy = max(
                (
                    content_similarity(candidate, chosen)
                    for chosen in selected
                ),
                default=0.0,
            )
            mmr_score = (
                MMR_RELEVANCE_WEIGHT * base_score
                - (1.0 - MMR_RELEVANCE_WEIGHT) * redundancy
            )
            key = (mmr_score, base_score, personal_score, purchase_count)
            if best_key is None or key > best_key:
                best_key = key
                best_index = index

        base_score, personal_score, _purchase_count, product = remaining.pop(best_index)
        product.recommendation_score = round(base_score, 5)
        product.personalization_score = round(personal_score, 5)
        product.diversity_score = round(best_key[0], 5)
        selected.append(product)

    return selected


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
    popularity_scores = _popularity_scores(candidates)

    for candidate in candidates:
        personal_score = 0.0
        for seed_product, seed_weight in seeds.values():
            personal_score += content_similarity(seed_product, candidate) * seed_weight
        personal_score /= seed_total
        best_personal_score = max(best_personal_score, personal_score)

        final_score = (
            (1.0 - popularity_weight) * personal_score
            + popularity_weight * popularity_scores.get(candidate.pk, 0.0)
        )
        ranked.append((final_score, personal_score, candidate.purchase_count or 0, candidate))

    # If the available catalogue has no meaningful feature overlap, use the
    # transparent popularity fallback rather than pretending the result is
    # personalized.
    if best_personal_score < 0.03:
        return []

    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return _diversify_ranked(ranked, limit=limit)


def get_personalized_recommendations(
    user=None,
    *,
    session_key: str = "",
    limit: int = 4,
) -> list[Product]:
    """Hybrid account/session recommendations with a popularity cold-start.

    Authenticated profiles combine account history with any anonymous events
    from the same current session; guests are personalized only within their
    own session. The visible list stays short and receives a diversity rerank.
    """
    limit = max(1, min(int(limit), 24))
    weights, seed_products = _user_seed_products(
        user,
        session_key=session_key,
    )
    if not weights:
        return _popular_products(limit=limit)

    # Bound the expensive content-similarity loop while retaining every
    # interacted product in the exclusion set.
    strongest_ids = sorted(
        weights,
        key=lambda product_id: weights[product_id],
        reverse=True,
    )[:MAX_PROFILE_SEEDS]
    seeds = {
        product_id: (seed_products[product_id], weights[product_id])
        for product_id in strongest_ids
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
            product.recommendation_reason = _recommendation_reason(
                product, seeds
            )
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
            item.recommendation_reason = _recommendation_reason(
                item, seed
            )
        return recommendations

    # Sparse metadata fallback: keep recommendations within the same product
    # type/category before falling back to overall popularity.
    candidates = _available_candidates(exclude_ids={product.pk})
    if product.category_id:
        candidates = candidates.filter(category_id=product.category_id)
    else:
        candidates = candidates.filter(product_type=product.product_type)
    fallback = _rank_popular_products(list(candidates), limit=limit)
    if fallback:
        for item in fallback:
            item.recommendation_mode = "content_based_fallback"
            item.recommendation_reason = "در همان دسته‌ی این محصول"
        return fallback

    candidates = published_products().exclude(pk=product.pk)
    if product.category_id:
        candidates = candidates.filter(category_id=product.category_id)
    else:
        candidates = candidates.filter(product_type=product.product_type)
    fallback = _rank_popular_products(list(candidates), limit=limit)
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
        candidate.recommendation_reason = "در سفارش‌های پرداخت‌شده کنار این کالا دیده شده"
        ranked.append((lift, confidence, pair_count, candidate))

    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [row[3] for row in ranked[:limit]]
