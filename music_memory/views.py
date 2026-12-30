import json

from django.conf import settings
from django.http import JsonResponse, Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import csrf_protect

from .forms import ChatMessageForm
from .models import MusicConversation, MusicMessage
from .services.conversations import ConversationService
from .services.dj_austin import DJAustinRAG
from .services.exceptions import ConversationAccessError, EmbeddingServiceError, MusicLLMError
from .services.song_cards import serialize_song_cards


def _get_session_key(request):
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key or ""


def _conversation_for_request(request, public_id=None):
    return ConversationService.get_or_create(
        user=request.user,
        session_key=_get_session_key(request),
        public_id=public_id,
    )


@require_GET
def chat_page(request):
    conversation = _conversation_for_request(request)
    initial_messages = ConversationService.history(conversation, limit=30)
    return render(request, "music_memory/chat.html", {
        "conversation": conversation,
        "initial_messages": initial_messages,
        "character_name": "DJ Austin",
    })


@require_POST
@csrf_protect
def chat_message(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "درخواست ارسالی معتبر نیست."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "درخواست ارسالی باید یک شیء معتبر باشد."}, status=400)

    form = ChatMessageForm(payload)
    if not form.is_valid():
        return JsonResponse({"error": form.errors.get_json_data()}, status=400)

    message = form.cleaned_data["message"]
    public_id = form.cleaned_data.get("conversation_id")
    try:
        conversation = _conversation_for_request(request, public_id=public_id)
    except ConversationAccessError:
        return JsonResponse({"error": "گفت‌وگو پیدا نشد یا متعلق به این حساب نیست."}, status=404)

    history = ConversationService.history(conversation, limit=8)
    ConversationService.add_message(conversation, MusicMessage.Role.USER, message)

    try:
        result = DJAustinRAG.answer(
            query=message,
            user=request.user,
            history=history,
            session_key=request.session.session_key or "",
            conversation=conversation,
        )
    except (EmbeddingServiceError, MusicLLMError):
        answer = "فعلاً سرویس کشف موسیقی در دسترس نیست. لطفاً کمی بعد دوباره تلاش کن."
        ConversationService.add_message(
            conversation, MusicMessage.Role.ASSISTANT, answer,
            metadata={"status": "temporarily_unavailable"},
        )
        return JsonResponse({
            "status": "temporarily_unavailable",
            "answer": answer,
            "songs": [],
            "conversation_id": str(conversation.public_id),
        }, status=503)
    except Exception:
        if settings.DEBUG:
            raise
        answer = "در پردازش پیام مشکلی رخ داد. لطفاً دوباره تلاش کن."
        ConversationService.add_message(
            conversation, MusicMessage.Role.ASSISTANT, answer,
            metadata={"status": "error"},
        )
        return JsonResponse({"status": "error", "answer": answer, "songs": []}, status=500)

    answer = result.get("answer", "")
    ConversationService.add_message(
        conversation,
        MusicMessage.Role.ASSISTANT,
        answer,
        metadata={
            "status": result.get("status"),
            "retrieval_mode": result.get("retrieval_mode"),
            "song_ids": result.get("song_ids", []),
            "handoff_id": result.get("handoff_id"),
        },
    )

    recommendation_map = {
        item["song_id"]: item for item in result.get("recommendations", [])
    }
    songs = serialize_song_cards(
        result.get("song_ids", []),
        recommendation_map=recommendation_map,
        include_drafts=bool(
            request.user.is_authenticated and request.user.is_staff
        ),
    )
    return JsonResponse({
        "status": result.get("status", "ok"),
        "answer": answer,
        "songs": songs,
        "conversation_id": str(conversation.public_id),
        "handoff_id": result.get("handoff_id"),
    })


@require_GET
def conversation_messages(request, public_id):
    try:
        conversation = _conversation_for_request(request, public_id=public_id)
    except ConversationAccessError as exc:
        raise Http404 from exc
    try:
        limit = int(request.GET.get("limit", 100))
    except (TypeError, ValueError):
        limit = 100
    limit = max(1, min(limit, 100))
    messages = list(
        conversation.messages.order_by("-created_at", "-id")
        .values("role", "content", "created_at")[:limit]
    )
    messages.reverse()
    return JsonResponse({
        "conversation_id": str(conversation.public_id),
        "messages": [
            {"role": item["role"], "content": item["content"],
             "created_at": item["created_at"].isoformat()}
            for item in messages
        ],
    })



@require_POST
@csrf_protect
def delete_conversation(request, public_id):
    """Delete the current user's/session's conversation and its messages."""
    session_key = _get_session_key(request)
    try:
        ConversationService.delete_owned(
            user=request.user,
            session_key=session_key,
            public_id=public_id,
        )
    except ConversationAccessError:
        return JsonResponse(
            {"error": "گفت‌وگو پیدا نشد یا اجازه حذف آن را نداری."},
            status=404,
        )

    # Start a visibly empty chat even when older active conversations exist.
    ConversationService.create_new(
        user=request.user,
        session_key=session_key,
    )
    return redirect("music_memory:chat")
