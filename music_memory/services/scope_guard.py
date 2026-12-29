import re

from .mood_parser import MoodContextParser, _normalize, _find_term


class MusicScopeGuard:
    """Conservative, explainable router for DJ Austin (no LLM classification)."""

    HUMAN_TERMS = (
        "اپراتور", "پشتیبان انسانی", "صحبت با انسان", "کارشناس", "با پشتیبانی",
        "مشکل حساب", "مشکل پرداخت", "گزارش تخلف", "حق نشر", "کپی رایت",
        "copyright", "human support", "talk to a person", "operator",
    )
    MUSIC_TERMS = (
        "آهنگ", "آهنگی", "موسیقی", "ترانه", "خواننده", "گروه موسیقی", "آلبوم", "ژانر",
        "گوش بدم", "گوش کنم", "چی گوش کنم", "چی گوش بدم", "چه آهنگی",
        "چه موزیکی", "موزیک چی", "پیشنهاد موسیقی", "پیشنهاد آهنگ",
        "آهنگ مناسب", "موسیقی مناسب", "پلی کن", "پخش کن", "پیشنهاد بده",
        "پلی لیست", "پلی‌لیست", "ملودی", "ریتم", "موزیک", "موزیکال",
        "گیتار", "پیانو", "ویولن", "درام", "ساز", "صدای خواننده",
        "soundtrack", "lyrics", "song", "music", "listen to", "what to listen",
        "play me", "recommend music", "suggest a song", "track", "artist",
        "album", "playlist", "genre", "band", "guitar", "piano",
        "violin", "drums", "instrument",
    )

    @staticmethod
    def _contains_music_term(text, term):
        """Match a music keyword as a complete word or phrase, not a substring."""
        normalized_term = _normalize(term)
        if not normalized_term:
            return False
        pattern = r"(?<!\w)" + re.escape(normalized_term) + r"(?!\w)"
        return re.search(pattern, text) is not None

    @classmethod
    def classify(cls, query):
        text = _normalize(query)
        for term in cls.HUMAN_TERMS:
            normalized_term = _normalize(term)
            if re.fullmatch(r"[a-z0-9 '\-]+", normalized_term):
                matched = bool(re.search(r"(?<!\w)" + re.escape(normalized_term) + r"(?!\w)", text))
            else:
                matched = normalized_term in text
            if matched:
                from ..models import MusicHumanHandoffRequest
                reason = (
                    MusicHumanHandoffRequest.Reason.RIGHTS
                    if any(item in text for item in ("حق نشر", "کپی رایت", "copyright"))
                    else MusicHumanHandoffRequest.Reason.TECHNICAL
                    if any(item in text for item in ("مشکل", "خطا", "پخش نمی", "دانلود نمی"))
                    else MusicHumanHandoffRequest.Reason.NEEDS_HUMAN
                )
                return {
                    "decision": "needs_human",
                    "reason_code": reason,
                    "reason": "درخواست به پشتیبانی یا بررسی انسانی نیاز دارد.",
                }

        mood_context = MoodContextParser.parse(text)
        has_music_term = any(cls._contains_music_term(text, term) for term in cls.MUSIC_TERMS)
        has_context = bool(mood_context.get("mood") or mood_context.get("activity"))
        if has_music_term or has_context:
            return {
                "decision": "in_scope",
                "reason_code": None,
                "reason": "درخواست مرتبط با موسیقی است.",
            }
        return {
            "decision": "out_of_scope",
            "reason_code": None,
            "reason": "DJ Austin برای کشف موسیقی و پیشنهاد آهنگ طراحی شده است.",
        }
