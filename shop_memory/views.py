import json
import logging

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from shop_memory.rag.mike import MikeRAG
from .services import product_cards_for_ids

logger = logging.getLogger(__name__)
SESSION_HISTORY_KEY = "phygaplanet_mike_history"
MAX_STORED_MESSAGES = 12


def chat_page(request):
    history = request.session.get(SESSION_HISTORY_KEY, [])
    if not isinstance(history, list):
        history = []
    return render(request, "shop_memory/mike_chat.html", {
        "chat_history": history[-MAX_STORED_MESSAGES:],
    })


@require_POST
def send_message(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({
            "status": "invalid_request",
            "answer": "درخواست نامعتبر است. لطفاً دوباره تلاش کن.",
        }, status=400)

    query = payload.get("message", "") if isinstance(payload, dict) else ""
    if not isinstance(query, str):
        query = ""
    query = query.strip()

    if not query:
        return JsonResponse({
            "status": "invalid_request",
            "answer": "اول پیامت را بنویس تا مایک راهنمایی‌ات کند.",
        }, status=400)
    if len(query) > 2000:
        return JsonResponse({
            "status": "invalid_request",
            "answer": "پیام خیلی طولانی است. لطفاً آن را کوتاه‌تر کن.",
        }, status=400)

    if request.session.session_key is None:
        request.session.create()

    history = request.session.get(SESSION_HISTORY_KEY, [])
    if not isinstance(history, list):
        history = []
    # Only pass prior turns. MikeRAG will use the last four safe messages.
    prior_history = history[-8:]

    try:
        result = MikeRAG.answer(
            query=query,
            history=prior_history,
            user=request.user if request.user.is_authenticated else None,
            session_key=request.session.session_key or "",
        )
    except Exception:
        logger.exception("Unexpected error in Mike chat endpoint")
        return JsonResponse({
            "status": "temporarily_unavailable",
            "answer": "الان نتونستم پاسخ را آماده کنم. لطفاً چند لحظه بعد دوباره امتحان کن.",
            "products": [],
        }, status=503)

    if not isinstance(result, dict):
        result = {
            "status": "temporarily_unavailable",
            "answer": "پاسخ مایک در قالب قابل‌استفاده دریافت نشد. لطفاً دوباره تلاش کن.",
            "product_ids": [],
        }

    answer = str(result.get("answer") or "")
    status = result.get("status", "answered")
    product_cards = []
    if status == "answered":
        try:
            product_cards = product_cards_for_ids(result.get("product_ids", []), request=request)
        except Exception:
            # The answer remains useful even if a product card cannot be rendered.
            logger.exception("Could not build Mike recommendation cards")

    history.extend([
        {"role": "user", "content": query[:2000]},
        {"role": "assistant", "content": answer[:4000]},
    ])
    request.session[SESSION_HISTORY_KEY] = history[-MAX_STORED_MESSAGES:]
    request.session.modified = True

    return JsonResponse({
        "status": status,
        "answer": answer,
        "products": product_cards,
        "handoff_id": result.get("handoff_id"),
        "handoff_status": result.get("handoff_status"),
        "retrieved_product_count": result.get("retrieved_product_count", len(product_cards)),
    })


@require_POST
def clear_chat(request):
    request.session.pop(SESSION_HISTORY_KEY, None)
    request.session.modified = True
    return JsonResponse({"status": "cleared"})
