from django.conf import settings
from django.utils.module_loading import import_string

from .exceptions import MusicLLMError


class MusicLLMClient:
    """Adapter around the project's shared LLM client.

    By default this reuses shop_memory.services.llm_client.LLMClient so the
    project has one transport implementation. Set MUSIC_MEMORY_LLM_CLIENT to
    a dotted path if DJ Austin needs a separate provider adapter later.
    The configured class must expose chat(messages).
    """

    @classmethod
    def chat(cls, messages):
        dotted_path = getattr(
            settings,
            "MUSIC_MEMORY_LLM_CLIENT",
            "shop_memory.services.llm_client.LLMClient",
        )
        try:
            client_class = import_string(dotted_path)
            result = client_class.chat(messages)
        except Exception as exc:
            raise MusicLLMError("Music LLM provider is unavailable.") from exc

        if not isinstance(result, str) or not result.strip():
            raise MusicLLMError("Music LLM returned an empty response.")
        return result.strip()
