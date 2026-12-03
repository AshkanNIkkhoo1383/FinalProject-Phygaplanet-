import re


# Seed lexicon: easy to extend without touching retrieval or RAG code.
MOOD_MAP = {
    "energetic": {
        "terms": ["پرانرژی", "هیجان", "سرحال", "شاد", "خوشحال", "شاداب", "upbeat", "energetic", "happy"],
        "energy": 0.86, "valence": 0.82,
    },
    "calm": {
        "terms": ["آروم", "آرام", "ریلکس", "استراحت", "آسوده", "calm", "relax", "relaxed", "peaceful"],
        "energy": 0.25, "valence": 0.62,
    },
    "melancholic": {
        "terms": ["غمگین", "دلم گرفته", "دلگیر", "حوصله ندارم", "بی حوصله", "بی‌حوصله", "کم انرژی", "بی حال", "کلافه", "حزن", "تنها", "melancholic", "sad", "blue"],
        "energy": 0.28, "valence": 0.22,
    },
    "focused": {
        "terms": ["تمرکز", "متمرکز", "درس", "مطالعه", "کار", "حواس جمع", "focus", "study", "work"],
        "energy": 0.38, "valence": 0.55,
    },
    "intense": {
        "terms": ["خشم", "عصبانی", "هیجانی", "سنگین", "قدرتی", "intense", "angry", "aggressive"],
        "energy": 0.92, "valence": 0.38,
    },
    "romantic": {
        "terms": ["عاشقانه", "رمانتیک", "عشق", "دلتنگ", "romantic", "love"],
        "energy": 0.42, "valence": 0.68,
    },
}

ACTIVITY_MAP = {
    "workout": ["ورزش", "تمرین", "باشگاه", "دویدن", "ورزشی", "workout", "gym", "running"],
    "commute": ["مسیر", "رفت و آمد", "مترو", "اتوبوس", "راه", "بارون", "باران", "شب", "غروب", "commute", "travel"],
    "driving": ["رانندگی", "ماشین", "جاده", "drive", "driving", "road trip"],
    "sleep": ["خواب", "قبل خواب", "خوابیدن", "sleep", "bedtime"],
    "party": ["مهمونی", "مهمانی", "رقص", "جشن", "party", "dance"],
    "study": ["درس", "مطالعه", "امتحان", "study", "reading"],
    "relax": ["استراحت", "ریلکس", "مدیتیشن", "relax", "meditation"],
}


def _normalize(text):
    text = (text or "").lower().replace("ي", "ی").replace("ك", "ک")
    return re.sub(r"\s+", " ", text).strip()


class MoodContextParser:
    """Rule-based first pass for mood/activity phrases in Persian and English."""

    @classmethod
    def parse(cls, text):
        normalized = _normalize(text)
        result = {"mood": None, "activity": None, "energy": None, "valence": None}

        for mood, config in MOOD_MAP.items():
            if any(_normalize(term) in normalized for term in config["terms"]):
                result.update({
                    "mood": mood,
                    "energy": config["energy"],
                    "valence": config["valence"],
                })
                break

        for activity, terms in ACTIVITY_MAP.items():
            if any(_normalize(term) in normalized for term in terms):
                result["activity"] = activity
                break

        return result
