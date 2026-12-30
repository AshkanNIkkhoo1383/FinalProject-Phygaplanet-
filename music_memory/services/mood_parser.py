import re
import unicodedata


MOOD_MAP = {
    "energetic": {
        "terms": ["پرانرژی", "پر انرژی", "سرحال", "شاداب", "شاد", "خوشحال", "حال خوب", "سرزنده", "هیجان زده", "upbeat", "energetic", "happy", "excited"],
        "energy": 0.86, "valence": 0.82,
    },
    "calm": {
        "terms": ["آروم", "آرام", "ملایم", "ریلکس", "آسوده", "راحت", "بدون استرس", "peaceful", "calm", "relaxed", "relaxing"],
        "energy": 0.25, "valence": 0.62,
    },
    "melancholic": {
        "terms": ["دلم گرفته", "بی حوصله", "بی حال", "غمگین", "ناراحت", "دلگیر", "دلشکسته", "حزن", "تنها", "melancholic", "sad", "blue"],
        "energy": 0.28, "valence": 0.22,
    },
    "focused": {
        "terms": ["حواس جمع", "تمرکز", "متمرکز", "focus"],
        "energy": 0.38, "valence": 0.55,
    },
    "intense": {
        "terms": ["عصبانی", "خشمگین", "قدرتی", "aggressive", "intense", "angry"],
        "energy": 0.92, "valence": 0.38,
    },
    "romantic": {
        "terms": ["عاشقانه", "رمانتیک", "دلتنگ", "romantic", "love"],
        "energy": 0.42, "valence": 0.68,
    },
}

ACTIVITY_MAP = {
    "workout": ["باشگاه", "ورزش", "تمرین", "دویدن", "پیاده روی", "قدم زدن", "دوچرخه سواری", "workout", "gym", "running", "walking", "cycling"],
    "commute": ["رفت و آمد", "مسیر رفت", "مترو", "اتوبوس", "commute", "commuting"],
    "driving": ["رانندگی", "ماشین", "جاده", "drive", "driving", "road trip"],
    "sleep": ["قبل خواب", "خوابیدن", "خواب", "sleep", "bedtime"],
    "party": ["مهمونی", "مهمانی", "رقص", "جشن", "party", "dance"],
    "study": ["امتحان", "مطالعه", "مطالعه کردن", "درس", "درس خوندن", "درس خواندن", "study", "reading"],
    "relax": ["استراحت", "ریلکس", "مدیتیشن", "آرامش", "relax", "meditation"],
}

NEGATIONS = ("نه", "بدون", "نمیخوام", "نمی خوام", "نباشه", "نمی پسندم", "not", "no", "don't", "do not")


def _normalize(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = text.replace("\u200c", " ").replace("\u200f", "")
    return re.sub(r"\s+", " ", text).strip()


def _contains_term(text, term):
    term = _normalize(term)
    if not term:
        return False
    if re.fullmatch(r"[a-z0-9 '\-]+", term):
        return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text))
    return term in text


def _find_term(text, term):
    term = _normalize(term)
    if not term:
        return -1
    if re.fullmatch(r"[a-z0-9 '\-]+", term):
        match = re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text)
        return match.start() if match else -1
    return text.find(term)


def _is_negated(text, start, term_length=0):
    prefix = text[max(0, start - 32):start]
    suffix_start = start + term_length
    suffix = text[suffix_start:suffix_start + 24]
    return any(_contains_term(prefix, negation) for negation in NEGATIONS) or any(
        _contains_term(suffix, negation) for negation in NEGATIONS
    )


class MoodContextParser:
    """Rule-based Persian/English mood and activity parser.

    This is a lightweight intent hint, not an emotion detector or diagnosis.
    """

    @classmethod
    def parse(cls, text):
        normalized = _normalize(text)
        result = {
            "mood": None,
            "activity": None,
            "energy": None,
            "valence": None,
        }

        matches = []
        for mood, config in MOOD_MAP.items():
            for term in sorted(config["terms"], key=len, reverse=True):
                normalized_term = _normalize(term)
                position = _find_term(normalized, normalized_term)
                if position >= 0 and not _is_negated(normalized, position, len(normalized_term)):
                    matches.append((position, mood, config))
                    break
        if matches:
            _, mood, config = min(matches, key=lambda item: item[0])
            result.update({
                "mood": mood,
                "energy": config["energy"],
                "valence": config["valence"],
            })

        activity_matches = []
        for activity, terms in ACTIVITY_MAP.items():
            for term in sorted(terms, key=len, reverse=True):
                position = _find_term(normalized, term)
                if position >= 0 and not _is_negated(normalized, position, len(_normalize(term))):
                    activity_matches.append((position, activity))
                    break
        if activity_matches:
            result["activity"] = min(activity_matches, key=lambda item: item[0])[1]
        return result
