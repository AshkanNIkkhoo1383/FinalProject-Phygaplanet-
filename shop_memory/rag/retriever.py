"""Hybrid dense + lightweight lexical retrieval for Shop Memory.

The lexical channel is a database-backed token/field matcher, not BM25.
It is deliberately dependency-free and suitable for the current small shop
catalog. For larger corpora, replace it with PostgreSQL full-text/BM25 and/or
an ANN vector index while preserving this public API.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from functools import reduce
from operator import or_

import numpy as np
from django.conf import settings
from django.db.models import DecimalField, Q
from django.db.models.functions import Coalesce

from shop_memory.models import KnowledgeChunk, ProductMemory

from .embeddings import EmbeddingService

logger = logging.getLogger(__name__)


class ShopRetriever:
    DEFAULT_MAX_CANDIDATES = 3000
    DEFAULT_MIN_SIMILARITY = 0.20  # Preserve the original project default; calibrate with labeled queries.
    RRF_K = 60
    PRODUCT_FILTERS = {
        "artist_name", "product_type", "category", "currency_code",
        "min_price", "max_price", "in_stock", "color",
    }
    # Hard filters for user-requested colors. Blue includes common blue shades,
    # while more specific requests (for example light_blue) remain narrower.
    COLOR_FILTER_TERMS = {
        "blue": ("آبی", "آبی روشن", "آبی تیره", "آبی آسمانی", "سرمه ای", "سرمه‌ای",
                 "blue", "light blue", "dark blue", "sky blue", "navy"),
        "light_blue": ("آبی روشن", "آبی آسمانی", "light blue", "sky blue"),
        "dark_blue": ("آبی تیره", "dark blue", "deep blue"),
        "navy": ("سرمه ای", "سرمه‌ای", "navy", "navy blue"),
        "turquoise": ("فیروزه ای", "فیروزه‌ای", "turquoise", "teal"),
        "white": ("سفید سرامیکی", "سفید مات", "سفید", "white", "off white", "off-white", "ivory"),
        "black": ("مشکی", "سیاه", "black"),
        "red": ("قرمز", "سرخ", "red"),
        "green": ("سبز لیمویی", "سبز روشن", "سبز تیره", "سبز", "lime green", "light green", "dark green", "green"),
        "lime_green": ("سبز لیمویی", "lime green"),
        "light_green": ("سبز روشن", "light green", "mint green"),
        "yellow": ("زرد", "yellow"),
        "pink": ("صورتی", "pink"),
        "purple": ("بنفش", "purple", "violet"),
        "gray": ("خاکستری", "طوسی", "خاکستری", "gray", "grey"),
        "brown": ("قهوه ای", "قهوه‌ای", "brown"),
        "orange": ("نارنجی", "orange"),
        "beige": ("بژ", "کرم", "beige", "cream"),
    }

    @classmethod
    def _max_candidates(cls):
        value = int(getattr(settings, "SHOP_MEMORY_MAX_CANDIDATES", cls.DEFAULT_MAX_CANDIDATES))
        return max(1, min(value, 20000))

    @staticmethod
    def _normalise_text(value) -> str:
        text = unicodedata.normalize("NFKC", str(value or "")).casefold()
        return text.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه")

    @classmethod
    def _tokens(cls, text: str):
        normalized = cls._normalise_text(text)
        # Keep the SQL OR expression bounded for long user prompts.
        return list(dict.fromkeys(token for token in re.findall(r"[\w-]+", normalized) if len(token) > 1))[:24]

    @staticmethod
    def _validate_top_k(top_k: int) -> int:
        try:
            value = int(top_k)
        except (TypeError, ValueError) as exc:
            raise ValueError("top_k must be an integer.") from exc
        if not 1 <= value <= 50:
            raise ValueError("top_k must be between 1 and 50.")
        return value

    @staticmethod
    def _query_vector(query_vector) -> np.ndarray:
        vector = np.asarray(query_vector, dtype=np.float32)
        if vector.ndim != 1 or vector.size == 0 or not np.isfinite(vector).all():
            raise ValueError("query_vector must be a finite, non-empty 1D vector.")
        norm = float(np.linalg.norm(vector))
        if norm <= 1e-12:
            raise ValueError("query_vector cannot be a zero vector.")
        return vector / norm

    @classmethod
    def similarity(cls, query_vector, stored_vector) -> float:
        """Cosine similarity with defensive shape and numeric validation."""
        try:
            query = cls._query_vector(query_vector)
            candidate = np.asarray(stored_vector, dtype=np.float32)
            if candidate.ndim != 1 or candidate.shape != query.shape:
                return 0.0
            if not np.isfinite(candidate).all():
                return 0.0
            norm = float(np.linalg.norm(candidate))
            if norm <= 1e-12:
                return 0.0
            return float(np.dot(query, candidate / norm))
        except (TypeError, ValueError, OverflowError):
            return 0.0

    @staticmethod
    def _record_access(method_name: str, object_id: int) -> None:
        """Access tracking must never make retrieval itself fail."""
        try:
            from shop_memory.manager import ShopMemoryManager
            method = getattr(ShopMemoryManager, method_name)
            method(object_id)
        except ImportError:
            logger.warning("ShopMemoryManager is unavailable; skipped %s", method_name)
        except AttributeError:
            logger.exception("ShopMemoryManager.%s is missing", method_name)
        except Exception:
            logger.exception("Could not record memory access for id=%s", object_id)

    @classmethod
    def _threshold(cls):
        value = getattr(settings, "SHOP_MEMORY_MIN_SIMILARITY", cls.DEFAULT_MIN_SIMILARITY)
        if value == "":
            return cls.DEFAULT_MIN_SIMILARITY
        try:
            threshold = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("SHOP_MEMORY_MIN_SIMILARITY must be numeric or None.") from exc
        if not -1.0 <= threshold <= 1.0:
            raise ValueError("SHOP_MEMORY_MIN_SIMILARITY must be between -1 and 1.")
        return threshold

    @classmethod
    def _dense_rank(cls, objects, query_vector, top_k, threshold=None):
        query = cls._query_vector(query_vector)
        rows, vectors = [], []
        for obj in objects:
            if getattr(obj, "embedding_model", "") != EmbeddingService.model_name():
                continue
            try:
                candidate = np.asarray(obj.embedding, dtype=np.float32)
                if candidate.ndim != 1 or candidate.shape != query.shape:
                    continue
                if not np.isfinite(candidate).all():
                    continue
                norm = float(np.linalg.norm(candidate))
                if norm <= 1e-12:
                    continue
                rows.append(obj)
                vectors.append(candidate / norm)
            except (TypeError, ValueError, OverflowError):
                continue

        if not vectors:
            return []

        scores = np.vstack(vectors) @ query
        ranked = [
            (float(score), obj)
            for score, obj in zip(scores, rows)
            if threshold is None or float(score) >= threshold
        ]
        ranked.sort(key=lambda pair: (-pair[0], pair[1].pk))
        for score, obj in ranked[:top_k]:
            obj._dense_score = score
        return [obj for _, obj in ranked[:top_k]]

    @classmethod
    def _rrf_fuse(cls, dense, lexical, top_k):
        """Combine ranked lists using Reciprocal Rank Fusion."""
        fused = {}
        objects = {}
        sources = {}
        for source_name, ranking, weight in (("dense", dense, 1.0), ("lexical", lexical, 1.0)):
            for rank, obj in enumerate(ranking, start=1):
                key = obj.pk
                objects[key] = obj
                fused[key] = fused.get(key, 0.0) + weight / (cls.RRF_K + rank)
                sources.setdefault(key, set()).add(source_name)
        ordered = sorted(fused, key=lambda key: (-fused[key], key))[:top_k]
        results = []
        for key in ordered:
            obj = objects[key]
            obj._retrieval_score = fused[key]
            obj._retrieval_sources = sorted(sources[key])
            results.append(obj)
        return results

    @classmethod
    def _apply_product_filters(cls, queryset, filters):
        if filters is None:
            filters = {}
        if not isinstance(filters, dict):
            raise ValueError("filters must be a dictionary.")
        unknown = set(filters) - cls.PRODUCT_FILTERS
        if unknown:
            raise ValueError(f"Unsupported product filters: {', '.join(sorted(unknown))}")

        artist = filters.get("artist_name")
        if artist:
            queryset = queryset.filter(product__artist_name__icontains=str(artist)[:200])

        product_type = filters.get("product_type")
        if product_type:
            queryset = queryset.filter(product__product_type=str(product_type)[:30])

        category = filters.get("category")
        if category:
            queryset = queryset.filter(product__category__name__icontains=str(category)[:120])

        requested_color = filters.get("color")
        if requested_color:
            color_key = cls._normalise_text(requested_color).replace(" ", "_")
            color_terms = cls.COLOR_FILTER_TERMS.get(color_key)
            if color_terms is None:
                raise ValueError(f"Unsupported color filter: {requested_color}")
            color_query = Q()
            # Product specifications are the live source of truth. Memory
            # attributes are included as an indexing fallback for legacy rows.
            color_fields = (
                "product__specifications__color",
                "product__specifications__Color",
                "product__specifications__colour",
                "product__specifications__Colour",
                "product__specifications__رنگ",
                "extracted_attributes__color",
                "extracted_attributes__Color",
                "extracted_attributes__colour",
                "extracted_attributes__Colour",
                "extracted_attributes__رنگ",
            )
            for field in color_fields:
                for term in color_terms:
                    color_query |= Q(**{f"{field}__icontains": term})
            queryset = queryset.filter(color_query)

        currency = filters.get("currency_code")
        if currency:
            queryset = queryset.filter(product__currency_code=str(currency).upper()[:3])

        has_min = filters.get("min_price") not in (None, "")
        has_max = filters.get("max_price") not in (None, "")
        if has_min or has_max:
            if not currency:
                raise ValueError("currency_code is required when filtering products by price.")
            queryset = queryset.annotate(
                live_price=Coalesce(
                    "product__sale_price",
                    "product__price",
                    output_field=DecimalField(max_digits=14, decimal_places=2),
                )
            )
            try:
                minimum = Decimal(str(filters["min_price"])) if has_min else None
                maximum = Decimal(str(filters["max_price"])) if has_max else None
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError("Invalid price filter.") from exc
            for value in (minimum, maximum):
                if value is not None and (not value.is_finite() or value < 0):
                    raise ValueError("Price filters must be finite and non-negative.")
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError("min_price cannot be greater than max_price.")
            if minimum is not None:
                queryset = queryset.filter(live_price__gte=minimum)
            if maximum is not None:
                queryset = queryset.filter(live_price__lte=maximum)

        in_stock = filters.get("in_stock")
        if in_stock is not None and not isinstance(in_stock, bool):
            raise ValueError("in_stock filter must be a boolean.")
        if in_stock is True:
            queryset = queryset.filter(
                Q(product__stock_quantity__gt=0) | Q(product__allow_backorder=True)
            )
        elif in_stock is False:
            queryset = queryset.filter(
                product__stock_quantity__lte=0,
                product__allow_backorder=False,
            )
        return queryset

    @classmethod
    def _lexical_products(cls, query_text, filters, top_k):
        tokens = cls._tokens(query_text)
        if not tokens:
            return []

        fields = (
            "product__name", "product__sku", "product__artist_name",
            "product__album_name", "product__category__name",
            "searchable_text", "summary",
        )
        conditions = [Q(**{f"{field}__icontains": token}) for token in tokens for field in fields]
        query = reduce(or_, conditions)
        queryset = ProductMemory.objects.filter(
            product__status="published",
            product__category__is_active=True,
        ).select_related("product", "product__category")
        queryset = cls._apply_product_filters(queryset, filters).filter(query).distinct()
        candidates = list(queryset.order_by("pk")[:cls._max_candidates()])

        def score(memory):
            product = memory.product
            values = {
                "product__name": (product.name, 4.0),
                "product__sku": (product.sku, 4.0),
                "product__artist_name": (product.artist_name, 3.0),
                "product__album_name": (product.album_name, 2.5),
                "product__category__name": (product.category.name, 1.5),
                "searchable_text": (memory.searchable_text, 1.0),
                "summary": (memory.summary, 1.0),
            }
            total = 0.0
            for value, weight in values.values():
                text = cls._normalise_text(value)
                total += weight * sum(1 for token in tokens if token in text)
            return total

        candidates.sort(key=lambda item: (-score(item), item.pk))
        for memory in candidates[:top_k]:
            memory._lexical_score = score(memory)
        return candidates[:top_k]

    @classmethod
    def search_products(cls, query_vector, filters=None, top_k=3, query_text=None):
        top_k = cls._validate_top_k(top_k)
        query = ProductMemory.objects.filter(
            product__status="published",
            product__category__is_active=True,
        ).select_related("product", "product__category")
        query = cls._apply_product_filters(query, filters).order_by("pk")

        # Dense channel only needs indexed rows for the current model version.
        dense_qs = query.filter(
            index_status="ready",
            embedding_model=EmbeddingService.model_name(),
        )[:cls._max_candidates()]
        candidate_k = min(top_k * 4, 50)
        dense = cls._dense_rank(
            list(dense_qs), query_vector, candidate_k, threshold=cls._threshold()
        )

        lexical = cls._lexical_products(query_text, filters, candidate_k) if query_text else []
        selected = cls._rrf_fuse(dense, lexical, top_k) if lexical else dense[:top_k]

        for memory in selected:
            cls._record_access("record_product_access", memory.pk)
        return selected

    @classmethod
    def _lexical_knowledge(cls, query_text, top_k):
        tokens = cls._tokens(query_text)
        if not tokens:
            return []
        conditions = [Q(**{f"{field}__icontains": token}) for token in tokens for field in (
            "document__title", "document__question", "document__answer",
            "document__content", "content",
        )]
        candidates = list(
            KnowledgeChunk.objects.filter(document__status="published")
            .filter(reduce(or_, conditions))
            .select_related("document")
            .order_by("pk")[:cls._max_candidates()]
        )

        def score(chunk):
            doc = chunk.document
            values = [
                (doc.title, 3.0), (doc.question, 2.0),
                (doc.answer, 1.5), (doc.content, 1.5), (chunk.content, 1.0),
            ]
            return sum(
                weight * sum(1 for token in tokens if token in cls._normalise_text(value))
                for value, weight in values
            )

        candidates.sort(key=lambda item: (-score(item), item.pk))
        for chunk in candidates[:top_k]:
            chunk._lexical_score = score(chunk)
        return candidates[:top_k]

    @classmethod
    def search_knowledge(cls, query_vector, top_k=4, query_text=None):
        top_k = cls._validate_top_k(top_k)
        base = KnowledgeChunk.objects.filter(
            is_embedded=True,
            document__status="published",
            embedding_model=EmbeddingService.model_name(),
        ).select_related("document").order_by("pk")
        candidate_k = min(top_k * 4, 50)
        dense = cls._dense_rank(
            list(base[:cls._max_candidates()]),
            query_vector,
            candidate_k,
            threshold=cls._threshold(),
        )
        lexical = cls._lexical_knowledge(query_text, candidate_k) if query_text else []
        selected = cls._rrf_fuse(dense, lexical, top_k) if lexical else dense[:top_k]

        for chunk in selected:
            cls._record_access("record_knowledge_access", chunk.pk)
        return selected
