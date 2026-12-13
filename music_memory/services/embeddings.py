import math
from threading import RLock

from django.conf import settings

from .exceptions import EmbeddingServiceError


class EmbeddingService:
    """Lazy, thread-safe SentenceTransformers adapter for DJ Austin.

    Query/document methods are used when supported by the installed
    SentenceTransformers version. Models without task-specific prompts still
    produce the same representation through those methods.
    """

    _model = None
    _model_name = None
    _lock = RLock()

    @classmethod
    def model_name(cls):
        return getattr(
            settings,
            "MUSIC_MEMORY_EMBEDDING_MODEL",
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        )

    @classmethod
    def _load_model(cls):
        name = cls.model_name()
        if cls._model is not None and cls._model_name == name:
            return cls._model

        with cls._lock:
            if cls._model is not None and cls._model_name == name:
                return cls._model
            try:
                from sentence_transformers import SentenceTransformer

                device = getattr(settings, "MUSIC_MEMORY_EMBEDDING_DEVICE", None)
                kwargs = {"device": device} if device else {}
                model = SentenceTransformer(name, **kwargs)
                max_length = getattr(settings, "MUSIC_MEMORY_EMBEDDING_MAX_SEQ_LENGTH", None)
                if max_length:
                    model.max_seq_length = int(max_length)
                cls._model = model
                cls._model_name = name
                return model
            except Exception as exc:
                raise EmbeddingServiceError(
                    f"Could not load embedding model '{name}'. Check installation, model access and device settings."
                ) from exc

    @staticmethod
    def _validate_text(text):
        if not isinstance(text, str) or not text.strip():
            raise EmbeddingServiceError("Text for embedding cannot be empty.")
        max_chars = int(getattr(settings, "MUSIC_MEMORY_MAX_EMBEDDING_CHARS", 12000))
        if len(text) > max_chars:
            raise EmbeddingServiceError(
                f"Embedding input exceeds the configured limit ({max_chars} characters)."
            )
        return text.strip()

    @staticmethod
    def _to_vector(values):
        try:
            vector = [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise EmbeddingServiceError("Embedding output contains non-numeric values.") from exc
        if not vector or not all(math.isfinite(value) for value in vector):
            raise EmbeddingServiceError("Embedding output is empty or contains non-finite values.")
        if not any(value != 0.0 for value in vector):
            raise EmbeddingServiceError("Embedding output is a zero vector.")
        return vector

    @classmethod
    def _encode_many(cls, texts, task):
        cleaned = [cls._validate_text(text) for text in texts]
        if not cleaned:
            return []
        model = cls._load_model()
        batch_size = max(1, int(getattr(settings, "MUSIC_MEMORY_EMBEDDING_BATCH_SIZE", 32)))
        try:
            method = getattr(model, f"encode_{task}", None)
            if method is None:
                method = model.encode
            vectors = method(
                cleaned,
                batch_size=batch_size,
                show_progress_bar=False,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
            if hasattr(vectors, "tolist"):
                vectors = vectors.tolist()
            if len(vectors) != len(cleaned):
                raise EmbeddingServiceError("Embedding model returned an unexpected batch size.")
            result = [cls._to_vector(vector) for vector in vectors]
            dimensions = {len(vector) for vector in result}
            if len(dimensions) != 1:
                raise EmbeddingServiceError("Embedding model returned inconsistent vector dimensions.")
            return result
        except EmbeddingServiceError:
            raise
        except Exception as exc:
            raise EmbeddingServiceError(f"{task.title()} embedding failed.") from exc

    @classmethod
    def encode(cls, text):
        return cls._encode_many([text], task="query")[0]

    @classmethod
    def encode_query(cls, text):
        return cls._encode_many([text], task="query")[0]

    @classmethod
    def encode_document(cls, text):
        return cls._encode_many([text], task="document")[0]

    @classmethod
    def encode_queries(cls, texts):
        return cls._encode_many(texts, task="query")

    @classmethod
    def encode_documents(cls, texts):
        return cls._encode_many(texts, task="document")

    @classmethod
    def reset_model(cls):
        """Reset cached model (useful in tests and long-running admin tasks)."""
        with cls._lock:
            cls._model = None
            cls._model_name = None
