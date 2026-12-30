"""HTTP endpoints for the Mike shop assistant UI."""

import json
import logging

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from shop_memory.rag.mike import MikeRAG
from shop_memory.models import ShopSupportTicket

from .services import product_cards_for_ids

logger = logging.getLogger(__name__)

SESSION_HISTORY_KEY = "phygaplanet_mike_history"
CONTACT_ADMIN_PENDING_KEY = "phygaplanet_mike_contact_admin_pending"
CHAT_IDENTITY_KEY = "phygaplanet_mike_chat_identity"
MAX_STORED_MESSAGES = 12
MAX_USER_MESSAGE_LENGTH = 2000
MAX_ASSISTANT_HISTORY_LENGTH = 4000
MAX_REQUEST_BODY_BYTES = 16 * 1024
VALID_ROLES = {"user", "assistant"}
VALID_STATUSES = {
    "answered",
    "no_results",
    "human_handoff",
    "temporarily_unavailable",
    "invalid_request",
    "out_of_scope",
    "needs_human",
}


def _safe_history(raw_history):
    """Return a bounded, role-validated history safe to pass into MikeRAG."""
    if not isinstance(raw_history, list):
        return []

    cleaned = []
    for item in raw_history:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in VALID_ROLES or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        limit = MAX_USER_MESSAGE_LENGTH if role == "user" else MAX_ASSISTANT_HISTORY_LENGTH
        cleaned_item = {"role": role, "content": content[:limit]}
        if role == "assistant":
            raw_ids = item.get("product_ids")
            if isinstance(raw_ids, list):
                safe_ids = []
                for value in raw_ids:
                    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                        if value not in safe_ids:
                            safe_ids.append(value)
                    if len(safe_ids) >= 3:
                        break
                if safe_ids:
                    cleaned_item["product_ids"] = safe_ids
        cleaned.append(cleaned_item)

    return cleaned[-MAX_STORED_MESSAGES:]


def _bind_chat_identity(request):
    """Keep session chat history and pending support messages private to one account."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        identity = f"user:{user.pk}"
    else:
        identity = "anonymous"

    previous_identity = request.session.get(CHAT_IDENTITY_KEY)
    if previous_identity is None:
        # Legacy chat sessions have no owner marker. Clear them once rather
        # than risking showing a previous account's private support replies.
        request.session.pop(SESSION_HISTORY_KEY, None)
        request.session.pop(CONTACT_ADMIN_PENDING_KEY, None)
        request.session[CHAT_IDENTITY_KEY] = identity
        request.session.modified = True
    elif str(previous_identity) != identity:
        request.session.pop(SESSION_HISTORY_KEY, None)
        request.session.pop(CONTACT_ADMIN_PENDING_KEY, None)
        request.session[CHAT_IDENTITY_KEY] = identity
        request.session.modified = True


def _json_error(status, answer, http_status):
    return JsonResponse(
        {"status": status, "answer": answer, "products": []},
        status=http_status,
    )


def _is_contact_admin_request(message):
    value = str(message or "").casefold()
    value = value.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    value = " ".join(value.split())
    phrases = (
        "با ادمین صحبت", "با ادمین حرف", "با مدیر صحبت",
        "با پشتیبانی صحبت", "با پشتیبانی حرف",
        "میخوام با ادمین", "میخام با ادمین", "میخاوم با ادمین",
        "می خواهم با ادمین", "می خوام با ادمین", "میخوام با مدیر",
        "میخوام با پشتیبانی", "به ادمین پیام", "پیام به ادمین",
        "پیام برای ادمین", "یک پیام برای ادمین", "یه پیام برای ادمین",
        "برای ادمین پیام", "برای مدیر پیام", "برای پشتیبانی پیام",
        "پیام گذاشتن برای ادمین", "پیام بگذارم برای ادمین",
        "پیام بذارم برای ادمین", "می خوام به ادمین پیام بدم",
        "میخوام پیام بدم به ادمین", "می خوام برای ادمین پیام",
        "میخوام برای ادمین پیام", "ارتباط با ادمین",
        "صحبت با ادمین", "صحبت با پشتیبانی",
        "talk to admin", "talk to support", "contact admin",
        "contact support", "speak to the admin",
    )
    return any(phrase in value for phrase in phrases)


def _save_chat_exchange(request, history, query, answer):
    history.extend([
        {"role": "user", "content": query[:MAX_USER_MESSAGE_LENGTH]},
        {"role": "assistant", "content": answer[:MAX_ASSISTANT_HISTORY_LENGTH]},
    ])
    request.session[SESSION_HISTORY_KEY] = _safe_history(history)
    request.session.modified = True


def _handle_contact_admin_flow(request, query, history):
    user = request.user if request.user.is_authenticated else None
    pending_owner_id = request.session.get(CONTACT_ADMIN_PENDING_KEY)
    pending = pending_owner_id is not None

    if pending:
        request.session.pop(CONTACT_ADMIN_PENDING_KEY, None)
        if user is None or str(user.pk) != str(pending_owner_id):
            answer = (
                "این درخواست ارتباط با ادمین برای حساب کاربری دیگری شروع شده بود. "
                "برای حفظ حریم خصوصی، پیام فعلی ثبت نشد. با حساب خودت دوباره بگو "
                "«می‌خواهم با ادمین صحبت کنم» تا درخواست تازه‌ای شروع شود."
            )
            _save_chat_exchange(request, history, query, answer)
            return JsonResponse({
                "status": "answered", "answer": answer, "products": [],
                "handoff_id": None, "handoff_status": None,
                "retrieved_product_count": 0,
            })

        context = [
            {"role": item["role"], "content": item["content"][:1200]}
            for item in history[-6:]
            if isinstance(item, dict)
            and item.get("role") in VALID_ROLES
            and isinstance(item.get("content"), str)
        ]
        context.append({"role": "user", "content": query[:MAX_USER_MESSAGE_LENGTH]})
        try:
            ticket = ShopSupportTicket.objects.create(
                user=user,
                user_name=(user.get_full_name() or user.get_username())[:150],
                user_email=(user.email or "")[:254],
                session_key=request.session.session_key or "",
                user_message=query[:MAX_USER_MESSAGE_LENGTH],
                conversation_context=context[-7:],
                status=ShopSupportTicket.Status.PENDING,
            )
        except Exception:
            logger.exception("Could not save customer message for admin")
            request.session[CONTACT_ADMIN_PENDING_KEY] = user.pk
            request.session.modified = True
            return _json_error(
                "temporarily_unavailable",
                "ثبت پیام به ادمین انجام نشد. پیام را از دست ندادم؛ لطفاً دوباره ارسالش کن.",
                503,
            )

        short_reference = str(ticket.reference_id).split("-")[0].upper()
        answer = (
            "پیامت با موفقیت برای تیم ادمین ثبت شد و در صف بررسی قرار گرفت. "
            f"شماره پیگیری: {short_reference}. "
            "هر وقت پاسخ ادمین ثبت شود، می‌توانی از من بپرسی «جواب ادمین چی شد؟»."
        )
        _save_chat_exchange(request, history, query, answer)
        return JsonResponse({
            "status": "human_handoff",
            "answer": answer,
            "products": [],
            "handoff_id": str(ticket.reference_id),
            "handoff_status": ticket.status,
            "retrieved_product_count": 0,
        })

    if _is_contact_admin_request(query):
        if user is None:
            answer = (
                "حتماً؛ برای ارسال پیام مستقیم به ادمین باید ابتدا وارد حساب کاربری‌ات شوی. "
                "بعد از ورود، همین‌جا به من بگو «می‌خواهم با ادمین صحبت کنم»."
            )
        else:
            request.session[CONTACT_ADMIN_PENDING_KEY] = user.pk
            request.session.modified = True
            answer = (
                "حتماً! من پیام را برای ادمین ثبت می‌کنم. "
                "لطفاً در پیام بعدی، متن کامل درخواست یا توضیحت را بنویس."
            )
        _save_chat_exchange(request, history, query, answer)
        return JsonResponse({
            "status": "answered", "answer": answer, "products": [],
            "handoff_id": None, "handoff_status": None,
            "retrieved_product_count": 0,
        })

    return None


@require_GET
@never_cache
def chat_page(request):
    _bind_chat_identity(request)
    history = _safe_history(request.session.get(SESSION_HISTORY_KEY, []))
    return render(request, "shop_memory/mike_chat.html", {
        "chat_history": history,
    })


@require_POST
@never_cache
def send_message(request):
    # Reject unexpected content types before parsing JSON.
    content_type = (request.content_type or "").lower()
    if content_type != "application/json" and not content_type.endswith("+json"):
        return _json_error(
            "invalid_request",
            "نوع درخواست نامعتبر است. لطفاً دوباره تلاش کن.",
            415,
        )

    declared_length = request.META.get("CONTENT_LENGTH")
    if declared_length:
        try:
            if int(declared_length) > MAX_REQUEST_BODY_BYTES:
                return _json_error(
                    "invalid_request",
                    "اندازه درخواست بیش از حد مجاز است.",
                    413,
                )
        except (TypeError, ValueError):
            return _json_error("invalid_request", "طول درخواست نامعتبر است.", 400)

    try:
        body = request.body
    except RequestDataTooBig:
        return _json_error(
            "invalid_request",
            "اندازه درخواست بیش از حد مجاز است.",
            413,
        )
    if len(body) > MAX_REQUEST_BODY_BYTES:
        return _json_error(
            "invalid_request",
            "اندازه درخواست بیش از حد مجاز است.",
            413,
        )

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _json_error(
            "invalid_request",
            "درخواست نامعتبر است. لطفاً دوباره تلاش کن.",
            400,
        )

    if not isinstance(payload, dict):
        return _json_error("invalid_request", "ساختار درخواست نامعتبر است.", 400)

    query = payload.get("message", "")
    if not isinstance(query, str):
        return _json_error(
            "invalid_request",
            "متن پیام باید رشته متنی باشد.",
            400,
        )

    query = query.strip()
    if not query:
        return _json_error(
            "invalid_request",
            "اول پیامت را بنویس تا مایک راهنمایی‌ات کند.",
            400,
        )
    if len(query) > MAX_USER_MESSAGE_LENGTH:
        return _json_error(
            "invalid_request",
            "پیام خیلی طولانی است. لطفاً آن را کوتاه‌تر کن.",
            400,
        )

    if request.session.session_key is None:
        request.session.create()

    _bind_chat_identity(request)
    history = _safe_history(request.session.get(SESSION_HISTORY_KEY, []))
    prior_history = history[-8:]

    contact_result = _handle_contact_admin_flow(request, query, history)
    if contact_result is not None:
        return contact_result

    try:
        result = MikeRAG.answer(
            query=query,
            history=prior_history,
            user=request.user if request.user.is_authenticated else None,
            session_key=request.session.session_key or "",
        )
    except Exception:
        logger.exception("Unexpected error in Mike chat endpoint")
        return _json_error(
            "temporarily_unavailable",
            "الان نتونستم پاسخ را آماده کنم. لطفاً چند لحظه بعد دوباره امتحان کن.",
            503,
        )

    if not isinstance(result, dict):
        logger.error("MikeRAG returned a non-dictionary result")
        return _json_error(
            "temporarily_unavailable",
            "پاسخ مایک در قالب قابل‌استفاده دریافت نشد. لطفاً دوباره تلاش کن.",
            503,
        )

    status = result.get("status", "answered")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        logger.warning("MikeRAG returned an unknown status: %r", status)
        status = "temporarily_unavailable"

    raw_answer = result.get("answer")
    answer = raw_answer.strip() if isinstance(raw_answer, str) else ""
    if not answer:
        answer = "در حال حاضر پاسخ مناسبی دریافت نکردم. لطفاً دوباره تلاش کن."

    product_cards = []
    if status == "answered":
        product_ids = result.get("product_ids", [])
        try:
            product_cards = product_cards_for_ids(product_ids, request=request)
        except Exception:
            # Keep the text answer available if the optional card rendering fails.
            logger.exception("Could not build Mike recommendation cards")
            product_cards = []

    # Do not persist transient infrastructure errors as part of the conversation.
    if status not in {"temporarily_unavailable", "invalid_request"}:
        assistant_history_item = {
            "role": "assistant",
            "content": answer[:MAX_ASSISTANT_HISTORY_LENGTH],
        }
        if status == "answered":
            raw_ids = result.get("product_ids", [])
            if isinstance(raw_ids, list):
                safe_ids = []
                for value in raw_ids:
                    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                        if value not in safe_ids:
                            safe_ids.append(value)
                    if len(safe_ids) >= 3:
                        break
                if safe_ids:
                    assistant_history_item["product_ids"] = safe_ids

        history.extend([
            {"role": "user", "content": query[:MAX_USER_MESSAGE_LENGTH]},
            assistant_history_item,
        ])
        request.session[SESSION_HISTORY_KEY] = _safe_history(history)
        request.session.modified = True

    handoff_id = result.get("handoff_id")
    if handoff_id is not None:
        handoff_id = str(handoff_id)

    try:
        retrieved_count = int(result.get("retrieved_product_count", len(product_cards)))
        retrieved_count = max(0, retrieved_count)
    except (TypeError, ValueError, OverflowError):
        retrieved_count = len(product_cards)

    return JsonResponse({
        "status": status,
        "answer": answer[:MAX_ASSISTANT_HISTORY_LENGTH],
        "products": product_cards,
        "handoff_id": handoff_id,
        "handoff_status": result.get("handoff_status"),
        "retrieved_product_count": retrieved_count,
    })


@require_POST
@never_cache
def clear_chat(request):
    request.session.pop(SESSION_HISTORY_KEY, None)
    request.session.pop(CONTACT_ADMIN_PENDING_KEY, None)
    request.session.modified = True
    return JsonResponse({"status": "cleared"})
