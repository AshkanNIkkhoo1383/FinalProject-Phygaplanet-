from django.core.exceptions import ValidationError

from music.models_extra import MusicInteraction


def _session_key_for(request):
    """Return a stable session key for anonymous and authenticated events."""
    session = getattr(request, "session", None)
    if session is None:
        return ""
    if not session.session_key:
        session.create()
    return session.session_key or ""


def record_interaction(request, song, event, listened_seconds=0):
    """Persist a music interaction with a safe user/session association."""
    valid_events = {choice for choice, _label in MusicInteraction.Event.choices}
    if event not in valid_events:
        raise ValidationError("Unknown music interaction event.")

    try:
        listened_seconds = max(0, int(listened_seconds or 0))
    except (TypeError, ValueError, OverflowError):
        listened_seconds = 0

    if song.duration_seconds:
        listened_seconds = min(listened_seconds, song.duration_seconds)

    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        user = None

    return MusicInteraction.objects.create(
        user=user,
        song=song,
        event=event,
        session_key=_session_key_for(request),
        listened_seconds=listened_seconds,
    )
