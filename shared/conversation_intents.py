"""Small, deterministic conversational intents shared by PhygaPlanet assistants.

This module only handles short greetings, wellbeing checks, thanks and farewells.
Messages containing a real shop/music request are deliberately not consumed here.
"""
import re
import unicodedata


def normalize_smalltalk_text(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = text.replace("\u200c", " ").replace("\u200f", "")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_NAME_TOKENS = (
    "مایک", "میک", "آستین", "استین", "دی جی", "dj", "mike", "austin",
)

_PHRASE_GROUPS = {
    "greeting": {
        "سلام", "درود", "سلام علیک", "سلام علیکم",
        "صبح بخیر", "عصر بخیر", "شب بخیر", "خسته نباشی",
        "hi", "hello", "hey", "good morning", "good afternoon",
        "good evening", "good night",
    },
    "wellbeing": {
        "خوبی", "خوبی شما", "چطوری", "چطوری شما",
        "حالت چطوره", "حال شما چطوره", "چه خبر",
        "اوضاع چطوره", "همه چی خوبه", "تو چطوری",
        "خوبم", "خوبم مرسی", "خوبم ممنون", "من خوبم",
        "من خوبم مرسی", "بد نیستم", "خوبه مرسی",
        "مرسی تو چطوری", "ممنون تو چطوری",
        "how are you", "how are you doing", "how s it going",
        "how are things", "what s up", "whats up",
        "i m good", "i m good thanks", "im good", "im good thanks",
        "i m fine", "im fine", "doing well", "pretty good",
    },
    "thanks": {
        "ممنون", "خیلی ممنون", "مرسی", "سپاس", "سپاسگزارم",
        "متشکرم", "دمت گرم", "دستت درد نکنه", "سلامت باشی",
        "thanks", "thank you", "many thanks", "thanks a lot",
    },
    "farewell": {
        "خداحافظ", "خدانگهدار", "فعلا", "فعلاً", "بای",
        "شب خوش", "روز خوبی داشته باشی",
        "bye", "goodbye", "see you", "see you later",
    },
}

_REPLIES = {
    "mike": {
        "greeting": "سلام! خوش اومدی 😊 من مایک هستم. دنبال چه یادگاری موسیقی می‌گردی؟ ماگ، پوستر، آلبوم یا چیز دیگه؟",
        "wellbeing": "سلام! ممنون، خوبم و آماده‌ام برای پیدا کردن یک یادگاری خوب کمکت کنم. تو چطوری؟",
        "thanks": "خواهش می‌کنم! هر وقت خواستی برای انتخاب کالای مناسب سلیقه‌ات کمکت می‌کنم.",
        "farewell": "فعلاً! هر وقت خواستی برای پیدا کردن یادگاری موسیقی برگرد. 👋",
    },
    "dj_austin": {
        "greeting": "سلام! 🎧 خوش اومدی به دنیای موسیقی PhygaPlanet. امروز چه حال‌وهوایی داری یا دلت می‌خواد چه موسیقی‌ای کشف کنی؟",
        "wellbeing": "سلام! مرسی، من آماده‌ام چند آهنگ خوب با هم کشف کنیم. تو چطوری؟ امروز چه حال‌وهوایی داری؟",
        "thanks": "خواهش می‌کنم! هر وقت آماده بودی بگو دنبال چه سبک یا حال‌وهوایی هستی. 🎶",
        "farewell": "فعلاً! امیدوارم روزت با موسیقی خوبی همراه باشه. هر وقت خواستی برگرد. 👋",
    },
}


def classify_smalltalk(message):
    """Return a short-chat intent or None for substantive requests."""
    normalized = normalize_smalltalk_text(message)
    if not normalized or len(normalized) > 100:
        return None

    # Remove only an assistant's name/address. Other words remain and prevent
    # a request such as "سلام، یک ماگ آبی می‌خواهم" from being swallowed.
    without_name = normalized
    for token in _NAME_TOKENS:
        without_name = re.sub(
            r"(?<!\w)" + re.escape(token) + r"(?!\w)",
            " ",
            without_name,
        )
    without_name = re.sub(r"\s+", " ", without_name).strip()

    for intent, phrases in _PHRASE_GROUPS.items():
        if without_name in phrases:
            return intent

    # Common Persian and English greetings often precede a wellbeing question.
    # Consume that prefix only when the remainder is itself a known smalltalk
    # phrase; a product/song request therefore remains a substantive request.
    greeting_prefixes = ("سلام", "درود", "hi", "hello", "hey")
    for prefix in greeting_prefixes:
        if without_name.startswith(prefix + " "):
            remainder = without_name[len(prefix):].strip()
            for intent in ("wellbeing", "thanks", "farewell", "greeting"):
                if remainder in _PHRASE_GROUPS[intent]:
                    return intent
    return None


_EN_REPLIES = {
    "mike": {
        "greeting": "Hey! Welcome 😊 I'm Mike. What kind of music memorabilia are you looking for today — a mug, poster, album, or something else?",
        "wellbeing": "I'm doing well, thanks! Ready to help you find a great music collectible. How are you?",
        "thanks": "You're welcome! I'm here whenever you need help finding the right music collectible.",
        "farewell": "See you! Come back whenever you're ready to discover your next music keepsake. 👋",
    },
    "dj_austin": {
        "greeting": "Hey! 🎧 Welcome to the PhygaPlanet music universe. What are you in the mood to listen to today?",
        "wellbeing": "I'm great, thanks! Ready to discover some good music with you. How are you feeling today?",
        "thanks": "You're welcome! Tell me whenever you're ready to explore a genre or a new sound. 🎶",
        "farewell": "See you! Hope your day has a great soundtrack. Come back anytime. 👋",
    },
}


def smalltalk_reply(intent, assistant, message=""):
    """Return a short response in the language used by the user."""
    if intent not in _PHRASE_GROUPS:
        return None
    assistant_key = "dj_austin" if assistant in {"dj_austin", "austin"} else "mike"
    has_persian = any(1536 <= ord(character) <= 1791 for character in str(message or ""))
    has_latin = bool(re.search(r"[A-Za-z]", str(message or "")))
    if has_latin and not has_persian:
        return _EN_REPLIES[assistant_key][intent]
    return _REPLIES[assistant_key][intent]
