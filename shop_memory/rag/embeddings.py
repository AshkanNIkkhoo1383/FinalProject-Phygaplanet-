"""Embedding utilities for PhygaPlanet Shop Memory.

The default model is multilingual E5-small. E5 retrieval requires the
asymmetric prefixes `query: ` and `passage: ` for query/document inputs.
"""

from __future__ import annotations

import logging
import threading
from typing import Iterable

import numpy as np
from django.conf import settings

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Lazy, process-local SentenceTransformer loader and encoder."""

    _model = None
    _model_key = None
    _lock = threading.RLock()

    @classmethod
    def model_name(cls) -> str:
        return str(
            getattr(
                settings,
                "SHOP_MEMORY_EMBEDDING_MODEL",
                "intfloat/multilingual-e5-small",
            )
        ).strip()

    @classmethod
    def device(cls) -> str:
        return str(getattr(settings, "SHOP_MEMORY_EMBEDDING_DEVICE", "cpu"))

    @classmethod
    def batch_size(cls) -> int:
        value = int(getattr(settings, "SHOP_MEMORY_EMBEDDING_BATCH_SIZE", 8))
        if not 1 <= value <= 128:
            raise ValueError("SHOP_MEMORY_EMBEDDING_BATCH_SIZE must be between 1 and 128.")
        return value

    @classmethod
    def get_model(cls):
        model_name = cls.model_name()
        device = cls.device()
        key = (model_name, device)

        if not model_name:
            raise RuntimeError("SHOP_MEMORY_EMBEDDING_MODEL cannot be empty.")

        if cls._model is not None and cls._model_key == key:
            return cls._model

        with cls._lock:
            if cls._model is not None and cls._model_key == key:
                return cls._model

            try:
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer(model_name, device=device)
                max_seq_length = getattr(settings, "SHOP_MEMORY_EMBEDDING_MAX_SEQ_LENGTH", None)
                if max_seq_length is not None:
                    max_seq_length = int(max_seq_length)
                    if max_seq_length < 8:
                        raise ValueError("Embedding max sequence length must be at least 8.")
                    model.max_seq_length = max_seq_length

                cls._model = model
                cls._model_key = key
                logger.info("Loaded shop memory embedding model %s on %s", model_name, device)
                return cls._model
            except Exception as exc:
                logger.exception("Could not load embedding model %s", model_name)
                raise RuntimeError(
                    f"Could not load embedding model '{model_name}'. "
                    "Check sentence-transformers installation and model availability."
                ) from exc

    @staticmethod
    def _validate_text(text: str, *, label: str) -> str:
        if not isinstance(text, str):
            raise TypeError(f"{label} must be a string.")
        cleaned = text.strip()
        if not cleaned:
            raise ValueError(f"{label} cannot be empty.")
        return cleaned

    @staticmethod
    def _validate_vectors(vectors, *, expected_rows: int) -> np.ndarray:
        array = np.asarray(vectors, dtype=np.float32)
        if array.ndim != 2 or array.shape[0] != expected_rows or array.shape[1] == 0:
            raise RuntimeError(
                f"Embedding model returned an invalid shape: {array.shape!r}."
            )
        if not np.isfinite(array).all():
            raise RuntimeError("Embedding model returned NaN or infinite values.")

        norms = np.linalg.norm(array, axis=1, keepdims=True)
        if np.any(norms <= 1e-12):
            raise RuntimeError("Embedding model returned a zero-length vector.")
        # Normalize explicitly so dot product is cosine similarity.
        return array / norms

    @classmethod
    def encode_query(cls, text: str) -> np.ndarray:
        cleaned = cls._validate_text(text, label="Query")
        model = cls.get_model()
        vectors = model.encode(
            [f"query: {cleaned}"],
            batch_size=1,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return cls._validate_vectors(vectors, expected_rows=1)[0]

    @classmethod
    def encode_passages(cls, texts: Iterable[str]) -> np.ndarray:
        if texts is None:
            return np.empty((0, 0), dtype=np.float32)

        prepared = [
            f"passage: {cls._validate_text(text, label='Passage')}"
            for text in texts
        ]
        if not prepared:
            return np.empty((0, 0), dtype=np.float32)

        model = cls.get_model()
        vectors = model.encode(
            prepared,
            batch_size=cls.batch_size(),
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return cls._validate_vectors(vectors, expected_rows=len(prepared))

    @classmethod
    def reset_cache(cls) -> None:
        """Reset the cached model; useful in tests and long-running workers."""
        with cls._lock:
            cls._model = None
            cls._model_key = None
