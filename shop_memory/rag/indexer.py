"""Batch indexing for product memories and published knowledge chunks."""

from __future__ import annotations

import hashlib
import logging
from typing import Any, Iterable

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from shop_memory.models import KnowledgeChunk, ProductMemory

from .embeddings import EmbeddingService

logger = logging.getLogger(__name__)


class MemoryIndexer:
    """Create and refresh embeddings in bounded batches.

    ProductMemory.content_hash records the text that was embedded. Whenever
    the source text changes, the write path should set index_status='pending'.
    `force_reindex=True` reprocesses all rows in batches.
    """

    @staticmethod
    def _hash_text(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _json_text(value: Any) -> str:
        if value in (None, "", [], {}):
            return ""
        if isinstance(value, (list, tuple)):
            return ", ".join(str(item) for item in value)
        if isinstance(value, dict):
            return "; ".join(f"{key}: {val}" for key, val in value.items())
        return str(value)

    @classmethod
    def _product_text(cls, memory) -> str:
        text = (memory.searchable_text or "").strip()
        if text:
            return text[:20000]

        product = memory.product
        parts = [
            product.name,
            product.get_product_type_display(),
            getattr(product.category, "name", ""),
            product.artist_name,
            product.album_name,
            product.collection_name,
            product.short_description,
            product.description,
            memory.summary,
            cls._json_text(memory.keywords),
            cls._json_text(memory.extracted_attributes),
            cls._json_text(product.tags),
            cls._json_text(product.music_genres),
            cls._json_text(product.target_audience),
            cls._json_text(product.specifications),
        ]
        return "\n".join(str(part).strip() for part in parts if part).strip()[:20000]

    @staticmethod
    def _validate_batch_size(batch_size: int) -> int:
        try:
            value = int(batch_size)
        except (TypeError, ValueError) as exc:
            raise ValueError("batch_size must be an integer.") from exc
        if not 1 <= value <= 128:
            raise ValueError("batch_size must be between 1 and 128.")
        return value

    @staticmethod
    def _batches(queryset, batch_size: int) -> Iterable[list]:
        """Read bounded batches using keyset pagination.

        Keyset pagination avoids keeping a server-side cursor open while the
        same table is updated, which is safer across SQLite/PostgreSQL setups.
        """
        last_pk = None
        while True:
            current = queryset
            if last_pk is not None:
                current = current.filter(pk__gt=last_pk)
            batch = list(current.order_by("pk")[:batch_size])
            if not batch:
                break
            yield batch
            last_pk = batch[-1].pk

    @classmethod
    def _index_product_batch(cls, rows, result, batch_size, model_name):
        valid_rows, texts = [], []
        empty_rows = []
        for memory in rows:
            text = cls._product_text(memory)
            if not text:
                memory.index_status = "failed"
                empty_rows.append(memory)
                result["failed_products"] += 1
                result["failed_product_ids"].append(memory.pk)
                result["errors"].append(f"ProductMemory {memory.pk}: empty searchable text")
                continue
            if not memory.searchable_text:
                memory.searchable_text = text
            valid_rows.append(memory)
            texts.append(text)

        if empty_rows:
            ProductMemory.objects.bulk_update(
                empty_rows, ["index_status"], batch_size=batch_size
            )

        if not valid_rows:
            return

        try:
            vectors = EmbeddingService.encode_passages(texts)
            if len(vectors) != len(valid_rows):
                raise RuntimeError("Embedding count does not match product memory count.")

            now = timezone.now()
            for memory, vector, text in zip(valid_rows, vectors, texts):
                memory.embedding = vector.tolist()
                memory.embedding_model = model_name
                memory.index_status = "ready"
                memory.indexed_at = now
                memory.content_hash = cls._hash_text(text)
                memory.updated_at = now

            ProductMemory.objects.bulk_update(
                valid_rows,
                [
                    "searchable_text", "embedding", "embedding_model",
                    "index_status", "indexed_at", "content_hash", "updated_at",
                ],
                batch_size=batch_size,
            )
            result["products"] += len(valid_rows)
        except Exception as exc:
            logger.exception("Product memory indexing batch failed")
            result["failed_products"] += len(valid_rows)
            result["failed_product_ids"].extend(
                memory.pk for memory in valid_rows
            )
            result["errors"].append(f"Product batch: {type(exc).__name__}: {exc}")
            for memory in valid_rows:
                memory.index_status = "failed"
            ProductMemory.objects.bulk_update(valid_rows, ["index_status"], batch_size=batch_size)

    @classmethod
    def _index_chunk_batch(cls, rows, result, batch_size, model_name):
        valid_rows = [chunk for chunk in rows if (chunk.content or "").strip()]
        skipped_rows = [chunk for chunk in rows if not (chunk.content or "").strip()]
        result["skipped_chunks"] += len(skipped_rows)
        result["skipped_chunk_ids"].extend(chunk.pk for chunk in skipped_rows)
        if not valid_rows:
            return

        try:
            texts = [chunk.content.strip()[:20000] for chunk in valid_rows]
            vectors = EmbeddingService.encode_passages(texts)
            if len(vectors) != len(valid_rows):
                raise RuntimeError("Embedding count does not match knowledge chunk count.")

            for chunk, vector in zip(valid_rows, vectors):
                chunk.embedding = vector.tolist()
                chunk.embedding_model = model_name
                chunk.is_embedded = True

            KnowledgeChunk.objects.bulk_update(
                valid_rows,
                ["embedding", "embedding_model", "is_embedded"],
                batch_size=batch_size,
            )
            result["chunks"] += len(valid_rows)
        except Exception as exc:
            logger.exception("Knowledge chunk indexing batch failed")
            result["failed_chunks"] += len(valid_rows)
            result["failed_chunk_ids"].extend(
                chunk.pk for chunk in valid_rows
            )
            result["errors"].append(f"Chunk batch: {type(exc).__name__}: {exc}")

    @classmethod
    def index_pending(cls, batch_size=None, force_reindex=False, exclude_chunk_ids=None):
        """Index one pending batch, or all rows when force_reindex=True.

        Failed product memories are not retried automatically. Use the
        management command's --retry-failed option to reset them explicitly.
        Excluded chunk IDs let the command make progress after a failed or
        empty chunk without retrying it repeatedly in the same run.
        """
        if batch_size is None:
            batch_size = getattr(settings, "SHOP_MEMORY_INDEX_BATCH_SIZE", 16)
        batch_size = cls._validate_batch_size(batch_size)
        model_name = EmbeddingService.model_name()

        result = {
            "products": 0,
            "chunks": 0,
            "failed_products": 0,
            "failed_chunks": 0,
            "skipped_products": 0,
            "skipped_chunks": 0,
            "errors": [],
            "failed_product_ids": [],
            "failed_chunk_ids": [],
            "skipped_chunk_ids": [],
        }

        product_qs = ProductMemory.objects.select_related(
            "product", "product__category"
        )
        if not force_reindex:
            product_qs = product_qs.filter(
                Q(index_status="pending")
                | ~Q(embedding_model=model_name)
                | Q(content_hash="")
            ).exclude(index_status="failed")
            product_rows = list(product_qs.order_by("pk")[:batch_size])
            product_batches = [product_rows] if product_rows else []
        else:
            product_batches = cls._batches(product_qs, batch_size)

        for rows in product_batches:
            cls._index_product_batch(rows, result, batch_size, model_name)

        chunk_qs = KnowledgeChunk.objects.filter(
            document__status="published"
        ).select_related("document")
        if exclude_chunk_ids:
            chunk_qs = chunk_qs.exclude(pk__in=set(exclude_chunk_ids))
        if not force_reindex:
            chunk_qs = chunk_qs.filter(
                Q(is_embedded=False) | ~Q(embedding_model=model_name)
            )
            chunk_rows = list(chunk_qs.order_by("pk")[:batch_size])
            chunk_batches = [chunk_rows] if chunk_rows else []
        else:
            chunk_batches = cls._batches(chunk_qs, batch_size)

        for rows in chunk_batches:
            cls._index_chunk_batch(rows, result, batch_size, model_name)

        return result
