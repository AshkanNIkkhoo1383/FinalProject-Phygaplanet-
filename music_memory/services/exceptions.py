class MusicMemoryError(Exception):
    """Base exception for the music-memory application."""


class EmbeddingServiceError(MusicMemoryError):
    pass


class MusicLLMError(MusicMemoryError):
    pass


class ConversationAccessError(MusicMemoryError):
    pass
