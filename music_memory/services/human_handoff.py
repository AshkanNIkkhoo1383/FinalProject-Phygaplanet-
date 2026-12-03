from django.utils import timezone
from ..models import MusicHumanHandoffRequest


class MusicHumanHandoffService:
    @staticmethod
    def create(*, message, reason, user=None, session_key="", conversation=None, classification_reason=""):
        return MusicHumanHandoffRequest.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            conversation=conversation,
            session_key=session_key or "",
            user_message=message,
            reason=reason,
            classification_reason=classification_reason[:300],
        )

    @staticmethod
    def resolve(request_obj, admin_user=None, note=""):
        request_obj.status = MusicHumanHandoffRequest.Status.RESOLVED
        request_obj.assigned_to = admin_user
        request_obj.admin_note = note
        request_obj.resolved_at = timezone.now()
        request_obj.save(update_fields=["status", "assigned_to", "admin_note", "resolved_at", "updated_at"])
        return request_obj
