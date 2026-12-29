from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import MusicConversation, MusicMessage
from .exceptions import ConversationAccessError


class ConversationService:
    """Owner-scoped conversation persistence for authenticated and guest users."""

    @staticmethod
    def _owner_filter(user, session_key):
        if getattr(user, "is_authenticated", False):
            return Q(user=user)
        if not session_key or not isinstance(session_key, str):
            raise ConversationAccessError(
                "An active Django session is required for anonymous conversations."
            )
        return Q(user__isnull=True, session_key=session_key)

    @classmethod
    def get_or_create(cls, *, user=None, session_key="", public_id=None):
        owner = cls._owner_filter(user, session_key)
        if public_id:
            try:
                conversation = MusicConversation.objects.get(owner & Q(public_id=public_id))
                if conversation.status != MusicConversation.Status.ACTIVE:
                    raise ConversationAccessError("This conversation is not active.")
                return conversation
            except (MusicConversation.DoesNotExist, ValidationError, ValueError, TypeError) as exc:
                raise ConversationAccessError(
                    "Conversation not found or not owned by this user."
                ) from exc

        conversation = MusicConversation.objects.filter(
            owner & Q(status=MusicConversation.Status.ACTIVE)
        ).order_by("-last_message_at", "-pk").first()
        if conversation:
            return conversation

        return MusicConversation.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            session_key=session_key if not getattr(user, "is_authenticated", False) else "",
            title="گفت‌وگو با DJ Austin",
        )

    @classmethod
    def create_new(cls, *, user=None, session_key=""):
        """Create a fresh empty conversation for the requesting owner."""
        authenticated = bool(getattr(user, "is_authenticated", False))
        if not authenticated and (not session_key or not isinstance(session_key, str)):
            raise ConversationAccessError(
                "An active Django session is required for anonymous conversations."
            )
        return MusicConversation.objects.create(
            user=user if authenticated else None,
            session_key="" if authenticated else session_key,
            title="گفت‌وگو با DJ Austin",
        )

    @classmethod
    def delete_owned(cls, *, user=None, session_key="", public_id=None):
        """Delete one conversation only when it belongs to the requesting owner.

        Related chat messages are removed by the model's CASCADE relation.
        Handoff records are retained and their conversation link is set to NULL.
        """
        owner = cls._owner_filter(user, session_key)
        deleted_count, _details = MusicConversation.objects.filter(
            owner & Q(public_id=public_id)
        ).delete()
        if deleted_count == 0:
            raise ConversationAccessError(
                "Conversation not found or not owned by this user."
            )
        return deleted_count

    @staticmethod
    def history(conversation, limit=10):
        try:
            limit = max(1, min(int(limit), 50))
        except (TypeError, ValueError):
            limit = 10
        rows = list(conversation.messages.order_by("-created_at", "-id")[:limit])
        rows.reverse()
        return [{"role": row.role, "content": row.content} for row in rows]

    @staticmethod
    def add_message(conversation, role, content, metadata=None):
        valid_roles = {MusicMessage.Role.USER, MusicMessage.Role.ASSISTANT}
        if role not in valid_roles:
            raise ValueError("Invalid conversation message role.")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Message content cannot be empty.")
        max_chars = 12000
        if len(content) > max_chars:
            raise ValueError(f"Message exceeds the {max_chars}-character limit.")
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("Message metadata must be a dictionary.")

        with transaction.atomic():
            message = MusicMessage.objects.create(
                conversation=conversation,
                role=role,
                content=content.strip(),
                metadata=metadata or {},
            )
            MusicConversation.objects.filter(pk=conversation.pk).update(
                last_message_at=timezone.now(),
                updated_at=timezone.now(),
            )
        return message
