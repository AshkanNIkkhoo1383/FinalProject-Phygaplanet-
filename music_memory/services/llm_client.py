from django.conf import settings
from django.utils.module_loading import import_string

from .exceptions import MusicLLMError


class MusicLLMClient:
    """Small adapter around the shared project LLM client."""

    @classmethod
    def chat(cls, messages):
        if not isinstance(messages, list) or not messages:
            raise MusicLLMError("LLM messages must be a non-empty list.")
        cleaned = []
        max_chars = int(getattr(settings, "MUSIC_MEMORY_LLM_MAX_MESSAGE_CHARS", 12000))
        for item in messages:
            if not isinstance(item, dict):
                raise MusicLLMError("Each LLM message must be a dictionary.")
            role = item.get("role")
            content = item.get("content")
            if role not in {"system", "user", "assistant"}:
                raise MusicLLMError("Unsupported LLM message role.")
            if not isinstance(content, str) or not content.strip():
                raise MusicLLMError("LLM message content cannot be empty.")
            cleaned.append({"role": role, "content": content[:max_chars]})

        dotted_path = getattr(
            settings,
            "MUSIC_MEMORY_LLM_CLIENT",
            "shop_memory.services.llm_client.LLMClient",
        )
        try:
            client_class = import_string(dotted_path)
            result = client_class.chat(cleaned)
        except Exception as exc:
            raise MusicLLMError("Music LLM provider is unavailable.") from exc

        if not isinstance(result, str) or not result.strip():
            raise MusicLLMError("Music LLM returned an empty response.")
        return result.strip()
