"""Transparent music-taste matching (not psychological personality analysis)."""

import unicodedata

from music.models_extra import UserMusicProfile

FEATURE_LABELS = {
    "energy": "انرژی موسیقی",
    "danceability": "ریتم و رقص‌پذیری",
    "valence": "حال‌وهوای مثبت آهنگ",
    "acousticness": "آکوستیک بودن",
    "instrumentalness": "بی‌کلام بودن",
}

FEATURE_WEIGHT = 0.14
GENRE_WEIGHT = 0.30
MOOD_WEIGHT = 0.10
ACTIVITY_WEIGHT = 0.10
MAX_WEIGHT = GENRE_WEIGHT + (len(FEATURE_LABELS) * FEATURE_WEIGHT) + MOOD_WEIGHT + ACTIVITY_WEIGHT


def normalise_tag(value):
    value = unicodedata.normalize("NFKC", str(value or ""))
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.casefold().split()).strip()


def _tag_set(values):
    return {normalise_tag(value) for value in (values or []) if normalise_tag(value)}


def _jaccard(left, right):
    if not left or not right:
        return None
    union = left | right
    return len(left & right) / len(union) if union else None


def calculate_music_match(user, song):
    """Return an explainable taste-fit score, or None when evidence is insufficient."""
    if not getattr(user, "is_authenticated", False):
        return None

    try:
        profile = user.music_profile
    except (AttributeError, UserMusicProfile.DoesNotExist):
        return None

    weighted_parts = []
    independent_signals = 0

    preferred_genre_ids = set(profile.preferred_genres.values_list("pk", flat=True))
    song_genre_ids = set(song.genres.values_list("pk", flat=True))
    if preferred_genre_ids and song_genre_ids:
        matched = bool(preferred_genre_ids & song_genre_ids)
        weighted_parts.append((1.0 if matched else 0.0, GENRE_WEIGHT,
            "ژانر این آهنگ در میان ژانرهای انتخابی تو هست" if matched
            else "ژانر این آهنگ با ژانرهای انتخابی تو هم‌پوشانی ندارد"))
        independent_signals += 1

    for field, label in FEATURE_LABELS.items():
        user_value = getattr(profile, field, None)
        song_value = getattr(song, field, None)
        if user_value is None or song_value is None:
            continue
        score = 1.0 - min(1.0, abs(float(user_value) - float(song_value)))
        weighted_parts.append((score, FEATURE_WEIGHT,
            f"{label} به ترجیح ثبت‌شدهٔ تو نزدیک است" if score >= 0.70
            else f"{label} با ترجیح ثبت‌شدهٔ تو فاصله دارد"))
        independent_signals += 1

    mood_score = _jaccard(_tag_set(profile.preferred_moods), _tag_set(song.mood_tags))
    if mood_score is not None:
        weighted_parts.append((mood_score, MOOD_WEIGHT,
            "حال‌وهوای آهنگ با تگ‌های موردعلاقه‌ات هم‌خوانی دارد" if mood_score > 0
            else "تگ حال‌وهوای مشترکی پیدا نشد"))
        independent_signals += 1

    activity_score = _jaccard(_tag_set(profile.preferred_activities), _tag_set(song.activity_tags))
    if activity_score is not None:
        weighted_parts.append((activity_score, ACTIVITY_WEIGHT,
            "برای یکی از فعالیت‌های موردعلاقه‌ات پیشنهاد شده" if activity_score > 0
            else "فعالیت مشترکی در تگ‌ها پیدا نشد"))
        independent_signals += 1

    # Do not present a confident percentage from one weak signal alone.
    if independent_signals < 2 or not weighted_parts:
        return None

    available_weight = sum(weight for _score, weight, _reason in weighted_parts)
    if available_weight <= 0:
        return None

    score = round(100 * sum(value * weight for value, weight, _reason in weighted_parts) / available_weight)
    confidence = round(100 * min(1.0, available_weight / MAX_WEIGHT))
    reasons = [reason for _value, _weight, reason in sorted(
        weighted_parts, key=lambda part: part[1], reverse=True
    )[:4]]

    return {
        "score": max(0, min(100, score)),
        "confidence": confidence,
        "label": "سازگاری بالا" if score >= 80 else "سازگاری متوسط" if score >= 60 else "سازگاری کمتر",
        "reasons": reasons,
        "basis": "ژانر، ویژگی‌های صوتی و تگ‌های سلیقهٔ ثبت‌شده",
        "signals_used": independent_signals,
    }
