from django.db import transaction
from django.utils import timezone

from ..models import MusicHumanHandoffRequest


class MusicHumanHandoffService:
    """Create and manage support requests raised by DJ Austin."""

    @staticmethod
    def create(*, message, reason, user=None, session_key="", conversation=None, classification_reason=""):
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Handoff message cannot be empty.")
        valid_reasons = {value for value, _ in MusicHumanHandoffRequest.Reason.choices}
        if reason not in valid_reasons:
            raise ValueError("Invalid human-handoff reason.")
        return MusicHumanHandoffRequest.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            conversation=conversation,
            session_key=session_key or "",
            user_message=message.strip()[:12000],
            reason=reason,
            classification_reason=str(classification_reason or "")[:300],
        )

    @staticmethod
    def mark_in_progress(request_obj, admin_user=None, note=""):
        if admin_user is not None and not getattr(admin_user, "is_staff", False):
            raise PermissionError("Only staff users can process a music handoff request.")
        with transaction.atomic():
            locked = MusicHumanHandoffRequest.objects.select_for_update().get(pk=request_obj.pk)
            if locked.status in (
                MusicHumanHandoffRequest.Status.RESOLVED,
                MusicHumanHandoffRequest.Status.CLOSED,
            ):
                return locked
            locked.status = MusicHumanHandoffRequest.Status.IN_PROGRESS
            locked.assigned_to = admin_user
            if note:
                locked.admin_note = str(note)[:10000]
            locked.save(update_fields=["status", "assigned_to", "admin_note", "updated_at"])
            return locked

    @staticmethod
    def resolve(request_obj, admin_user=None, note=""):
        if admin_user is not None and not getattr(admin_user, "is_staff", False):
            raise PermissionError("Only staff users can resolve a music handoff request.")
        with transaction.atomic():
            locked = MusicHumanHandoffRequest.objects.select_for_update().get(pk=request_obj.pk)
            if locked.status in (
                MusicHumanHandoffRequest.Status.CLOSED,
                MusicHumanHandoffRequest.Status.RESOLVED,
            ):
                return locked
            locked.status = MusicHumanHandoffRequest.Status.RESOLVED
            locked.assigned_to = admin_user or locked.assigned_to
            locked.admin_note = str(note or locked.admin_note)[:10000]
            locked.resolved_at = timezone.now()
            locked.save(update_fields=[
                "status", "assigned_to", "admin_note", "resolved_at", "updated_at"
            ])
            return locked
