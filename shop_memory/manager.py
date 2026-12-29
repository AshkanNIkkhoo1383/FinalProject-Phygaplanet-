"""Management services for Mike's structured shop memory.

This module deliberately keeps commercial data in ``shop.Product`` and stores
only searchable/derived memory in ``shop_memory``. Prices and stock are always
read live from the Product model.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from shop.models import Product

from .models import (
    KnowledgeChunk,
    KnowledgeDocument,
    ProductMemory,
    ProductRequestEvent,
    RequestedProduct,
)



class ShopMemoryManager:
    """Orchestrates product sync, knowledge chunking and memory lifecycle."""

    CACHE_TIMEOUT = 300
    CHUNK_SIZE = 180
    CHUNK_OVERLAP = 30
    INACTIVE_DAYS = 90
    MAX_RAW_REQUEST_LENGTH = 4000
    MAX_KNOWLEDGE_CHARACTERS = 1_000_000

    FREQUENT = "frequent"
    NORMAL = "normal"
    LOW = "low"

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _required_text(value: Any, field_name: str, *, max_length: int | None = None) -> str:
        if not isinstance(value, str):
            raise ValidationError({field_name: "مقدار باید متن باشد."})
        value = value.strip()
        if not value:
            raise ValidationError({field_name: "این فیلد الزامی است."})
        if max_length is not None and len(value) > max_length:
            raise ValidationError({field_name: f"حداکثر طول مجاز {max_length} کاراکتر است."})
        return value

    @staticmethod
    def _optional_text(value: Any, field_name: str, *, max_length: int | None = None) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValidationError({field_name: "مقدار باید متن باشد."})
        value = value.strip()
        if max_length is not None and len(value) > max_length:
            raise ValidationError({field_name: f"حداکثر طول مجاز {max_length} کاراکتر است."})
        return value

    @staticmethod
    def _importance_value(value: Any) -> int:
        if isinstance(value, bool):
            raise ValidationError({"admin_importance": "اهمیت باید عددی بین ۱ تا ۵ باشد."})
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            raise ValidationError({"admin_importance": "اهمیت باید عددی بین ۱ تا ۵ باشد."})
        if parsed < 1 or parsed > 5:
            raise ValidationError({"admin_importance": "اهمیت باید بین ۱ تا ۵ باشد."})
        return parsed

    @staticmethod
    def _boolean_value(value: Any, field_name: str) -> bool:
        if isinstance(value, bool):
            return value
        if value in (1, "1", "true", "True", "yes", "on"):
            return True
        if value in (0, "0", "false", "False", "no", "off"):
            return False
        raise ValidationError({field_name: "مقدار باید بولی (true/false) باشد."})

    @staticmethod
    def _string_list(value: Any, field_name: str, *, max_items: int = 30, max_length: int = 100) -> list[str]:
        if value in (None, ""):
            return []
        if not isinstance(value, list):
            raise ValidationError({field_name: "مقدار باید یک فهرست باشد."})
        if len(value) > max_items:
            raise ValidationError({field_name: f"حداکثر {max_items} مورد مجاز است."})

        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValidationError({field_name: "همه موارد فهرست باید متن باشند."})
            item = item.strip()
            if not item:
                continue
            if len(item) > max_length:
                raise ValidationError({field_name: f"طول هر مورد نباید بیشتر از {max_length} کاراکتر باشد."})
            normalized = item.casefold()
            if normalized not in seen:
                cleaned.append(item)
                seen.add(normalized)
        return cleaned

    @staticmethod
    def _mapping(value: Any, field_name: str) -> dict:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ValidationError({field_name: "مقدار باید یک شیء JSON باشد."})
        return value

    @staticmethod
    def _product_cache_key(product_id: int, content_hash: str | None = None) -> str:
        version = (content_hash or "legacy")[:20]
        return f"shop_memory:product:{product_id}:{version}"

    @classmethod
    def _invalidate_product_cache(cls, product_id: int, old_hash: str | None = None) -> None:
        """Remove both versioned and legacy keys after a successful commit."""
        def invalidate() -> None:
            cache.delete(cls._product_cache_key(product_id, old_hash))
            cache.delete(cls._product_cache_key(product_id, "legacy"))
            cache.delete(f"shop_memory:product:{product_id}")  # previous version key

        transaction.on_commit(invalidate)

    # ------------------------------------------------------------------
    # 1. Admin message dispatcher
    # ------------------------------------------------------------------
    @classmethod
    def process_admin_message(cls, payload: dict):
        if not isinstance(payload, dict):
            raise ValidationError("پیام مدیر باید یک شیء JSON باشد.")

        action = payload.get("action")
        if action == "sync_product":
            return cls.sync_product(
                product_id=payload.get("product_id"),
                admin_importance=payload.get("admin_importance"),
                is_protected=payload.get("is_protected"),
            )
        if action == "add_knowledge":
            return cls.add_knowledge(payload)
        if action == "update_knowledge":
            return cls.update_knowledge(payload)
        raise ValidationError({"action": "عملیات حافظه شناخته‌شده نیست."})

    # ------------------------------------------------------------------
    # 2. Product memory synchronization
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def sync_product(cls, product_id, admin_importance=None, is_protected=None):
        if product_id in (None, ""):
            raise ValidationError({"product_id": "شناسه محصول الزامی است."})

        try:
            product = Product.objects.select_related("category").get(pk=product_id)
        except (Product.DoesNotExist, TypeError, ValueError):
            raise ValidationError({"product_id": "محصول موردنظر پیدا نشد."})

        # Keep the embedding text descriptive. Price and inventory are live fields
        # and must never become stale semantic-memory values.
        product_data = {
            "name": product.name,
            "product_type": product.product_type,
            "category": product.category.name if product.category_id else "",
            "artist": product.artist_name or "",
            "album": product.album_name or "",
            "collection": product.collection_name or "",
            "short_description": product.short_description or "",
            "description": product.description or "",
            "tags": cls._string_list(product.tags, "tags"),
            "genres": cls._string_list(product.music_genres, "music_genres"),
            "target_audience": cls._string_list(product.target_audience, "target_audience"),
            "specifications": cls._mapping(product.specifications, "specifications"),
        }
        searchable_text = json.dumps(product_data, ensure_ascii=False, sort_keys=True, default=str)
        content_hash = hashlib.sha256(searchable_text.encode("utf-8")).hexdigest()

        memory, created = ProductMemory.objects.get_or_create(product=product)
        memory = ProductMemory.objects.select_for_update().get(pk=memory.pk)
        old_hash = memory.content_hash
        update_fields: set[str] = set()

        if created or old_hash != content_hash:
            memory.searchable_text = searchable_text
            memory.summary = (product.short_description or (product.description or "")[:400])

            keywords = [product.artist_name, product.album_name, product.product_type]
            keywords.extend(product_data["tags"])
            keywords.extend(product_data["genres"])
            memory.keywords = list(dict.fromkeys(
                value.strip() for value in keywords
                if isinstance(value, str) and value.strip()
            ))
            memory.extracted_attributes = product_data["specifications"]
            memory.embedding = []
            memory.embedding_model = ""
            memory.index_status = "pending"
            memory.content_hash = content_hash
            update_fields.update({
                "searchable_text", "summary", "keywords", "extracted_attributes",
                "embedding", "embedding_model", "index_status", "content_hash",
            })

        if admin_importance is not None:
            memory.admin_importance = cls._importance_value(admin_importance)
            update_fields.add("admin_importance")

        if is_protected is not None:
            memory.is_protected = cls._boolean_value(is_protected, "is_protected")
            update_fields.add("is_protected")

        cls._apply_importance(memory)
        update_fields.update({"importance_score", "memory_level", "updated_at"})
        memory.full_clean()
        memory.save(update_fields=sorted(update_fields))

        if created or old_hash != content_hash:
            cls._invalidate_product_cache(product.pk, old_hash)
        return memory

    @classmethod
    @transaction.atomic
    def sync_products(cls, product_ids):
        """Synchronize multiple products in one outer transaction.

        Individual failures are isolated by sync_product's nested atomic
        block, allowing the rest of the imported products to be synchronized.
        """
        synced = 0
        errors = []
        unique_ids = list(dict.fromkeys(product_ids or []))

        for product_id in unique_ids:
            try:
                cls.sync_product(product_id=product_id)
                synced += 1
            except Exception as exc:
                errors.append({
                    "product_id": product_id,
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                })

        return {
            "synced": synced,
            "failed": len(errors),
            "errors": errors,
        }

    # ------------------------------------------------------------------
    # 3. Add knowledge document
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def add_knowledge(cls, payload: dict):
        if not isinstance(payload, dict):
            raise ValidationError("اطلاعات سند دانشی نامعتبر است.")

        knowledge_type = payload.get("knowledge_type")
        valid_types = {value for value, _label in KnowledgeDocument.KnowledgeType.choices}
        if knowledge_type not in valid_types:
            raise ValidationError({"knowledge_type": "نوع سند دانشی نامعتبر است."})

        title = cls._required_text(payload.get("title"), "title", max_length=200)
        question = cls._optional_text(payload.get("question", ""), "question")
        answer = cls._optional_text(payload.get("answer", ""), "answer")
        content = cls._optional_text(payload.get("content", ""), "content")

        if knowledge_type == KnowledgeDocument.KnowledgeType.FAQ:
            if not question or not answer:
                raise ValidationError("برای FAQ ثبت پرسش و پاسخ الزامی است.")
        elif not content:
            raise ValidationError({"content": "محتوای سند الزامی است."})

        priority = payload.get("priority", 1)
        if isinstance(priority, bool):
            raise ValidationError({"priority": "اولویت باید عدد صحیح مثبت باشد."})
        try:
            priority = int(priority)
        except (TypeError, ValueError, OverflowError):
            raise ValidationError({"priority": "اولویت باید عدد صحیح مثبت باشد."})
        if priority < 1:
            raise ValidationError({"priority": "اولویت باید حداقل ۱ باشد."})

        tags = cls._string_list(payload.get("tags", []), "tags")
        source = cls._optional_text(payload.get("source", ""), "source", max_length=200)
        status = payload.get("status", KnowledgeDocument.Status.PUBLISHED)
        valid_statuses = {value for value, _label in KnowledgeDocument.Status.choices}
        if status not in valid_statuses:
            raise ValidationError({"status": "وضعیت سند نامعتبر است."})

        document = KnowledgeDocument(
            knowledge_type=knowledge_type,
            title=title,
            question=question,
            answer=answer,
            content=content,
            tags=tags,
            source=source,
            priority=priority,
            admin_importance=cls._importance_value(payload.get("admin_importance", 3)),
            status=status,
            is_protected=cls._boolean_value(payload.get("is_protected", True), "is_protected"),
        )
        document.full_clean()
        document.save()
        cls.rebuild_chunks(document)
        cls._apply_importance(document)
        document.save(update_fields=["importance_score", "memory_level", "updated_at"])
        return document

    # ------------------------------------------------------------------
    # 4. Update knowledge document
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def update_knowledge(cls, payload: dict):
        if not isinstance(payload, dict) or not payload.get("document_id"):
            raise ValidationError({"document_id": "شناسه سند الزامی است."})

        try:
            document = KnowledgeDocument.objects.select_for_update().get(pk=payload["document_id"])
        except (KnowledgeDocument.DoesNotExist, TypeError, ValueError):
            raise ValidationError({"document_id": "سند موردنظر پیدا نشد."})

        allowed_fields = {
            "title", "question", "answer", "content", "tags", "source",
            "priority", "admin_importance", "status", "is_protected",
        }
        unknown_fields = set(payload) - allowed_fields - {"document_id", "action"}
        if unknown_fields:
            raise ValidationError({"fields": f"فیلدهای غیرمجاز: {', '.join(sorted(unknown_fields))}"})

        old_rag_text = document.get_rag_text().strip()
        for field in allowed_fields:
            if field not in payload:
                continue
            value = payload[field]
            if field in {"title", "question", "answer", "content", "source"}:
                value = cls._optional_text(value, field, max_length=200 if field == "title" else (200 if field == "source" else None))
            elif field == "tags":
                value = cls._string_list(value, field)
            elif field == "priority":
                if isinstance(value, bool):
                    raise ValidationError({field: "اولویت نامعتبر است."})
                try:
                    value = int(value)
                except (TypeError, ValueError, OverflowError):
                    raise ValidationError({field: "اولویت نامعتبر است."})
                if value < 1:
                    raise ValidationError({field: "اولویت باید حداقل ۱ باشد."})
            elif field == "admin_importance":
                value = cls._importance_value(value)
            elif field == "is_protected":
                value = cls._boolean_value(value, field)
            elif field == "status":
                valid_statuses = {choice for choice, _label in KnowledgeDocument.Status.choices}
                if value not in valid_statuses:
                    raise ValidationError({field: "وضعیت سند نامعتبر است."})
            setattr(document, field, value)

        document.full_clean()
        new_rag_text = document.get_rag_text().strip()
        document.save()
        if new_rag_text != old_rag_text:
            cls.rebuild_chunks(document)

        cls._apply_importance(document)
        document.save(update_fields=["importance_score", "memory_level", "updated_at"])
        return document

    # ------------------------------------------------------------------
    # 5. Safe text chunking
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def rebuild_chunks(cls, document):
        text = document.get_rag_text()
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("سند محتوای قابل ایندکس برای RAG ندارد.")
        if len(text) > cls.MAX_KNOWLEDGE_CHARACTERS:
            raise ValidationError(
                f"طول متن دانش از حد مجاز {cls.MAX_KNOWLEDGE_CHARACTERS} کاراکتر بیشتر است."
            )

        if cls.CHUNK_SIZE <= 0 or cls.CHUNK_OVERLAP < 0 or cls.CHUNK_OVERLAP >= cls.CHUNK_SIZE:
            raise ValidationError("تنظیمات Chunking نامعتبر است.")

        words = text.split()
        step = cls.CHUNK_SIZE - cls.CHUNK_OVERLAP
        chunks = []
        for start in range(0, len(words), step):
            chunk_words = words[start:start + cls.CHUNK_SIZE]
            if not chunk_words:
                continue
            chunks.append(KnowledgeChunk(
                document=document,
                chunk_index=len(chunks),
                content=" ".join(chunk_words),
                embedding=[],
                is_embedded=False,
            ))
            if start + cls.CHUNK_SIZE >= len(words):
                break

        if not chunks:
            raise ValidationError("پس از Chunking هیچ قطعه‌ای تولید نشد.")

        # The transaction guarantees the old chunks are restored if bulk_create fails.
        document.chunks.all().delete()
        KnowledgeChunk.objects.bulk_create(chunks, batch_size=500)
        return len(chunks)

    # ------------------------------------------------------------------
    # 6. Importance scoring
    # ------------------------------------------------------------------
    @classmethod
    def _calculate_importance(cls, record):
        admin_importance = cls._importance_value(record.admin_importance)
        admin_score = admin_importance * 10
        access_count = max(0, int(record.access_count or 0))
        access_score = min(access_count / 50.0, 1.0) * 35.0

        recency_score = 0.0
        if record.last_accessed_at:
            elapsed_days = max(
                0.0,
                (timezone.now() - record.last_accessed_at).total_seconds() / 86400.0,
            )
            recency_score = max(0.0, min(1.0, 1.0 - elapsed_days / 60.0)) * 15.0

        score = min(100, round(admin_score + access_score + recency_score))
        if record.is_protected or admin_importance >= 5 or score >= 70:
            level = cls.FREQUENT
        elif admin_importance >= 3 or score >= 35:
            level = cls.NORMAL
        else:
            level = cls.LOW
        return score, level

    @classmethod
    def _apply_importance(cls, record):
        score, level = cls._calculate_importance(record)
        record.importance_score = score
        record.memory_level = level
        return record

    # ------------------------------------------------------------------
    # 7. Record product memory access
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def record_product_access(cls, memory_id):
        try:
            memory = ProductMemory.objects.select_for_update().get(pk=memory_id)
        except ProductMemory.DoesNotExist:
            raise ProductMemory.DoesNotExist(f"ProductMemory {memory_id} does not exist")

        ProductMemory.objects.filter(pk=memory.pk).update(
            access_count=F("access_count") + 1,
            last_accessed_at=timezone.now(),
        )
        memory.refresh_from_db(fields=["access_count", "last_accessed_at", "admin_importance", "is_protected"])
        cls._apply_importance(memory)
        memory.save(update_fields=["importance_score", "memory_level", "updated_at"])
        return memory

    # ------------------------------------------------------------------
    # 8. Record knowledge access
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def record_knowledge_access(cls, chunk_id):
        try:
            chunk = KnowledgeChunk.objects.select_for_update().get(pk=chunk_id)
        except KnowledgeChunk.DoesNotExist:
            raise KnowledgeChunk.DoesNotExist(f"KnowledgeChunk {chunk_id} does not exist")

        now = timezone.now()
        KnowledgeChunk.objects.filter(pk=chunk.pk).update(
            access_count=F("access_count") + 1,
            last_accessed_at=now,
        )
        KnowledgeDocument.objects.filter(pk=chunk.document_id).update(
            access_count=F("access_count") + 1,
            last_accessed_at=now,
        )

        chunk.refresh_from_db()
        document = KnowledgeDocument.objects.select_for_update().get(pk=chunk.document_id)
        cls._apply_importance(document)
        document.save(update_fields=["importance_score", "memory_level", "updated_at"])
        return chunk

    # ------------------------------------------------------------------
    # 9. Requested product tracking
    # ------------------------------------------------------------------
    @classmethod
    @transaction.atomic
    def record_requested_product(cls, requested_product_id, user=None, raw_query="", source="ai_chat"):
        if not isinstance(raw_query, str):
            raise ValidationError({"raw_query": "متن درخواست نامعتبر است."})
        raw_query = raw_query.strip()[:cls.MAX_RAW_REQUEST_LENGTH]

        valid_sources = {value for value, _label in ProductRequestEvent.RequestSource.choices}
        if source not in valid_sources:
            raise ValidationError({"source": "منبع درخواست نامعتبر است."})

        if user is not None and not getattr(user, "is_authenticated", False):
            user = None

        try:
            requested = RequestedProduct.objects.select_for_update().get(pk=requested_product_id)
        except (RequestedProduct.DoesNotExist, TypeError, ValueError):
            raise ValidationError({"requested_product_id": "درخواست محصول پیدا نشد."})

        now = timezone.now()
        ProductRequestEvent.objects.create(
            requested_product=requested,
            user=user,
            raw_query=raw_query,
            source=source,
        )
        cutoff = now - timedelta(days=30)
        requested.total_requests = F("total_requests") + 1
        requested.last_requested_at = now
        requested.requests_last_30_days = requested.request_events.filter(
            created_at__gte=cutoff
        ).count()
        # save() recalculates demand_level; include it in update_fields so the
        # model's demand classification is persisted as well.
        requested.save(update_fields=[
            "total_requests", "last_requested_at", "requests_last_30_days",
            "demand_level", "updated_at",
        ])
        requested.refresh_from_db(fields=["total_requests", "requests_last_30_days", "last_requested_at"])
        return requested

    # ------------------------------------------------------------------
    # 10. Product context with safe caching
    # ------------------------------------------------------------------
    @classmethod
    def get_product_context(cls, product_id):
        memory = (
            ProductMemory.objects
            .select_related("product", "product__category")
            .filter(
                product_id=product_id,
                product__status="published",
                product__category__is_active=True,
            )
            .first()
        )
        if memory is None:
            return None

        key = cls._product_cache_key(product_id, memory.content_hash)
        cached = cache.get(key) if memory.memory_level == cls.FREQUENT else None
        if cached is None:
            memory_context = {
                "product_id": product_id,
                "summary": memory.summary,
                "searchable_text": memory.searchable_text,
                "keywords": memory.keywords,
                "attributes": memory.extracted_attributes,
                "content_hash": memory.content_hash,
            }
            if memory.memory_level == cls.FREQUENT:
                cache.set(key, memory_context, timeout=cls.CACHE_TIMEOUT)
            # Do not mutate the same object that was handed to a cache backend.
            memory_context = dict(memory_context)
        else:
            # Never mutate a dictionary instance returned by a cache backend.
            memory_context = dict(cached)

        # Commercial values are read live, never served from semantic-memory cache.
        product = memory.product
        memory_context["product"] = {
            "name": product.name,
            "price": str(product.current_price),
            "currency": product.currency_code,
            "stock": product.stock_quantity,
            "is_in_stock": product.is_in_stock,
        }
        cls.record_product_access(memory.pk)
        return memory_context

    # ------------------------------------------------------------------
    # 11. Cleanup low-importance memory (dry-run by default)
    # ------------------------------------------------------------------
    @classmethod
    def cleanup_low_memory(cls, inactive_days=None, dry_run=True):
        if inactive_days is None:
            inactive_days = cls.INACTIVE_DAYS
        if isinstance(inactive_days, bool) or not isinstance(inactive_days, int) or inactive_days < 1:
            raise ValidationError({"inactive_days": "تعداد روز باید عدد صحیح مثبت باشد."})
        if not isinstance(dry_run, bool):
            raise ValidationError({"dry_run": "dry_run باید true یا false باشد."})

        cutoff = timezone.now() - timedelta(days=inactive_days)
        product_filter = Q(last_accessed_at__lt=cutoff) | Q(last_accessed_at__isnull=True, updated_at__lt=cutoff)
        document_filter = Q(last_accessed_at__lt=cutoff) | Q(last_accessed_at__isnull=True, updated_at__lt=cutoff)

        with transaction.atomic():
            product_memories = list(
                ProductMemory.objects.select_for_update().filter(
                    memory_level=cls.LOW, is_protected=False,
                ).filter(product_filter).only("pk", "product_id")
            )
            knowledge_documents = list(
                KnowledgeDocument.objects.select_for_update().filter(
                    memory_level=cls.LOW, is_protected=False,
                ).filter(document_filter).only("pk")
            )
            requested_products = list(
                RequestedProduct.objects.select_for_update().filter(
                    demand_level=cls.LOW,
                    is_protected=False,
                    last_requested_at__lt=cutoff,
                ).only("pk")
            )

            result = {
                "product_memories": len(product_memories),
                "knowledge_documents": len(knowledge_documents),
                "requested_products": len(requested_products),
                "dry_run": dry_run,
                "inactive_days": inactive_days,
            }
            if dry_run:
                return result

            product_ids = [item.product_id for item in product_memories]
            ProductMemory.objects.filter(pk__in=[item.pk for item in product_memories]).delete()
            KnowledgeDocument.objects.filter(pk__in=[item.pk for item in knowledge_documents]).delete()
            RequestedProduct.objects.filter(pk__in=[item.pk for item in requested_products]).delete()

            def invalidate_deleted_product_contexts() -> None:
                for product_id in product_ids:
                    cache.delete(f"shop_memory:product:{product_id}")
                    cache.delete(cls._product_cache_key(product_id, "legacy"))

            transaction.on_commit(invalidate_deleted_product_contexts)
            result["deleted"] = True
            return result
