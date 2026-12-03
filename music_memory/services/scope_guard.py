from .mood_parser import MoodContextParser


class MusicScopeGuard:
    """Conservative routing for DJ Austin; not an LLM-based classifier."""

    HUMAN_TERMS = (
        "اپراتور", "پشتیبان انسانی", "صحبت با انسان", "کارشناس", "با پشتیبانی",
        "مشکل حساب", "مشکل پرداخت", "گزارش تخلف", "حق نشر", "کپی رایت",
        "copyright", "human support", "talk to a person", "operator",
    )
    MUSIC_TERMS = (
        "آهنگ", "موسیقی", "ترانه", "خواننده", "گروه موسیقی", "آلبوم", "ژانر",
        "پلی لیست", "پلی‌لیست", "ملودی", "ریتم", "موزیک", "song", "music",
        "track", "artist", "album", "playlist", "genre", "band", "soundtrack",
    )

    @classmethod
    def classify(cls, query):
        text = (query or "").lower().replace("ي", "ی").replace("ك", "ک")
        if any(term in text for term in cls.HUMAN_TERMS):
            return {
                "decision": "needs_human",
                "reason": "درخواست به پشتیبانی، حق نشر یا بررسی انسانی نیاز دارد.",
            }
        mood_context = MoodContextParser.parse(text)
        has_music_term = any(term in text for term in cls.MUSIC_TERMS)
        has_context = bool(mood_context.get("mood") or mood_context.get("activity"))
        if has_music_term or has_context:
            return {"decision": "in_scope", "reason": "درخواست مرتبط با موسیقی است."}
        return {
            "decision": "out_of_scope",
            "reason": "DJ Austin برای کشف موسیقی و پیشنهاد آهنگ طراحی شده است.",
        }
