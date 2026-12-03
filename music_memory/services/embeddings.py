from django.conf import settings

from .exceptions import EmbeddingServiceError


class EmbeddingService:
    """Lazy SentenceTransformers adapter for Persian/English semantic search."""

    _model = None
    _model_name = None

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
        try:
            from sentence_transformers import SentenceTransformer
            cls._model = SentenceTransformer(name)
            cls._model_name = name
            return cls._model
        except Exception as exc:
            raise EmbeddingServiceError(
                "Could not load SentenceTransformer model. Check installation and model access."
            ) from exc

    @classmethod
    def encode(cls, text):
        if not isinstance(text, str) or not text.strip():
            raise EmbeddingServiceError("Text for embedding cannot be empty.")
        try:
            vector = cls._load_model().encode(
                text.strip(), normalize_embeddings=True, convert_to_numpy=True
            )
            return [float(value) for value in vector.tolist()]
        except EmbeddingServiceError:
            raise
        except Exception as exc:
            raise EmbeddingServiceError("Text embedding failed.") from exc

    @classmethod
    def encode_query(cls, text):
        return cls.encode(text)

    @classmethod
    def encode_document(cls, text):
        return cls.encode(text)
