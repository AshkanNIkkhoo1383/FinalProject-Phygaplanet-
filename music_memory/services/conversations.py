from django.db.models import Q
from django.utils import timezone

from ..models import MusicConversation, MusicMessage
from .exceptions import ConversationAccessError


class ConversationService:
    @staticmethod
    def _owner_filter(user, session_key):
        if getattr(user, "is_authenticated", False):
            return Q(user=user)
        return Q(user__isnull=True, session_key=session_key)

    @classmethod
    def get_or_create(cls, *, user=None, session_key="", public_id=None):
        owner = cls._owner_filter(user, session_key)
        if public_id:
            try:
                conversation = MusicConversation.objects.get(owner & Q(public_id=public_id))
            except MusicConversation.DoesNotExist as exc:
                raise ConversationAccessError("Conversation not found or not owned by this user.") from exc
            return conversation
        conversation = MusicConversation.objects.filter(
            owner & Q(status=MusicConversation.Status.ACTIVE)
        ).first()
        if conversation:
            return conversation
        return MusicConversation.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            session_key=session_key or "",
            title="گفت‌وگو با DJ Austin",
        )

    @staticmethod
    def history(conversation, limit=10):
        rows = list(conversation.messages.order_by("-created_at", "-id")[:limit])
        rows.reverse()
        return [{"role": row.role, "content": row.content} for row in rows]

    @staticmethod
    def add_message(conversation, role, content, metadata=None):
        message = MusicMessage.objects.create(
            conversation=conversation,
            role=role,
            content=content,
            metadata=metadata or {},
        )
        MusicConversation.objects.filter(pk=conversation.pk).update(last_message_at=timezone.now())
        return message
