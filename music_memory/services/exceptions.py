class MusicMemoryError(Exception):
    """Base exception for the DJ Austin music-memory services."""


class EmbeddingServiceError(MusicMemoryError):
    """An embedding model could not be loaded or an embedding was invalid."""


class MusicLLMError(MusicMemoryError):
    """The configured language-model provider failed or returned invalid data."""


class ConversationAccessError(MusicMemoryError):
    """A conversation is missing or does not belong to the current principal."""


class MusicIndexingError(MusicMemoryError):
    """Song or knowledge indexing failed."""


class MusicRetrievalError(MusicMemoryError):
    """A retrieval request could not be completed safely."""
