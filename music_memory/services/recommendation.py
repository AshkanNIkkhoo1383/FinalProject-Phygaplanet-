from collections import Counter
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from music.models import Song
from music.models_extra import UserMusicProfile, MusicInteraction, FavoriteSong

from .mood_parser import MoodContextParser


FEATURE_FIELDS = ("energy", "valence", "danceability", "acousticness", "instrumentalness")
FEATURE_WEIGHTS = {
    "energy": 12,
    "valence": 10,
    "danceability": 8,
    "acousticness": 7,
    "instrumentalness": 5,
}

TAG_ALIASES = {
    "calm": {"calm", "آرام", "آروم", "relaxed", "relaxing", "peaceful"},
    "energetic": {"energetic", "پرانرژی", "شاداب", "upbeat", "high energy"},
    "melancholic": {"melancholic", "غمگین", "دلگیر", "sad", "moody"},
    "focused": {"focused", "متمرکز", "تمرکز", "focus"},
    "intense": {"intense", "سنگین", "قدرتی", "aggressive"},
    "romantic": {"romantic", "عاشقانه", "رمانتیک"},
    "workout": {"workout", "ورزش", "تمرین", "gym"},
    "study": {"study", "مطالعه", "درس", "reading"},
    "driving": {"driving", "رانندگی", "drive"},
    "commute": {"commute", "رفت و آمد", "مسیر"},
    "sleep": {"sleep", "خواب", "قبل خواب", "bedtime"},
    "party": {"party", "مهمانی", "مهمونی", "رقص"},
    "relax": {"relax", "استراحت", "ریلکس"},
}


def _norm(value):
    return (
        str(value or "").strip().lower()
        .replace("ي", "ی").replace("ك", "ک")
        .replace("\u200c", " ")
    )


def _canonical_tag(value):
    value = _norm(value)
    for canonical, aliases in TAG_ALIASES.items():
        if value == canonical or value in {_norm(alias) for alias in aliases}:
            return canonical
    return value


def _normalized_set(values):
    return {_canonical_tag(item) for item in (values or []) if _norm(item)}


def _tags_match(wanted, actual):
    wanted_set = _normalized_set(wanted)
    actual_set = _normalized_set(actual)
    return bool(wanted_set and actual_set and wanted_set & actual_set)


def _safe_limit(value, default=5, maximum=50):
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


class MusicRecommendationService:
    """Explainable profile/context recommender; it does not infer psychology."""

    @staticmethod
    def _listening_queryset(user=None, session_key=""):
        """Return meaningful play events owned by this user or anonymous session."""
        queryset = MusicInteraction.objects.filter(
            event=MusicInteraction.Event.PLAY,
            listened_seconds__gte=30,
            song__status=Song.Status.PUBLISHED,
        )
        if user is not None and getattr(user, "is_authenticated", False):
            owner_filter = Q(user=user)
            if session_key:
                owner_filter |= Q(user__isnull=True, session_key=session_key)
            return queryset.filter(owner_filter)
        if session_key:
            return queryset.filter(user__isnull=True, session_key=session_key)
        return queryset.none()

    @classmethod
    def has_personalization_signal(cls, user=None, session_key=""):
        """Check whether recommendations can use profile, listening or favorite data."""
        if cls._listening_queryset(user, session_key).exists():
            return True
        return bool(
            user is not None
            and getattr(user, "is_authenticated", False)
            and FavoriteSong.objects.filter(
                user=user,
                song__status=Song.Status.PUBLISHED,
            ).exists()
        )

    @classmethod
    def recommend(
        cls, user=None, query="", limit=5, mood_context=None, exclude_ids=None,
        session_key="",
    ):
        limit = _safe_limit(limit)
        context = mood_context if mood_context is not None else MoodContextParser.parse(query)
        profile = None
        if user is not None and getattr(user, "is_authenticated", False):
            profile = (
                UserMusicProfile.objects.filter(user=user)
                .prefetch_related("preferred_genres")
                .first()
            )

        preferred_genres = set()
        preferred_moods = []
        preferred_activities = []
        profile_targets = {}
        if profile:
            preferred_genres = {_norm(obj.name) for obj in profile.preferred_genres.all()}
            preferred_moods = profile.preferred_moods or []
            preferred_activities = profile.preferred_activities or []
            for field in FEATURE_FIELDS:
                value = getattr(profile, field, None)
                if value is not None:
                    profile_targets[field] = float(value)

        targets = dict(profile_targets)
        # Current request is more important than a long-term preference for these two dimensions.
        for field in ("energy", "valence"):
            if context.get(field) is not None:
                targets[field] = float(context[field])

        songs_query = Song.objects.filter(status=Song.Status.PUBLISHED).select_related(
            "album"
        ).prefetch_related("artists", "genres").annotate(
            play_count=Count(
                "interactions",
                filter=Q(interactions__event=MusicInteraction.Event.PLAY),
                distinct=True,
            ),
            favorite_count=Count("favorited_by", distinct=True),
        )
        if exclude_ids:
            songs_query = songs_query.exclude(pk__in=list(exclude_ids))
        max_candidates = max(
            limit,
            int(getattr(settings, "MUSIC_MEMORY_RECOMMENDATION_MAX_CANDIDATES", 3000)),
        )
        songs = list(
            songs_query.order_by("-play_count", "-favorite_count", "-created_at")[:max_candidates]
        )

        history_genres = Counter()
        played = (
            cls._listening_queryset(user, session_key)
            .select_related("song")
            .prefetch_related("song__genres")
            .order_by("-created_at")[:80]
        )
        now = timezone.now()
        for item in played:
            age_days = max((now - item.created_at).total_seconds() / 86400, 0)
            recency_weight = 1.0 / (1.0 + age_days / 45.0)
            duration_weight = min(max(item.listened_seconds / 30.0, 0.25), 3.0)
            weight = recency_weight * duration_weight
            for genre in item.song.genres.all():
                history_genres[_norm(genre.name)] += weight

        if user is not None and getattr(user, "is_authenticated", False):
            favorites = (
                FavoriteSong.objects.filter(user=user, song__status=Song.Status.PUBLISHED)
                .select_related("song")
                .prefetch_related("song__genres")
                .order_by("-created_at")[:80]
            )
            for favorite in favorites:
                age_days = max((now - favorite.created_at).total_seconds() / 86400, 0)
                weight = 1.5 / (1.0 + age_days / 90.0)
                for genre in favorite.song.genres.all():
                    history_genres[_norm(genre.name)] += weight

        ranked = []
        requested_moods = [context.get("mood")] + list(preferred_moods)
        requested_activities = [context.get("activity")] + list(preferred_activities)

        for song in songs:
            song_genres = {_norm(obj.name) for obj in song.genres.all()}
            mood_tags = song.mood_tags or []
            activity_tags = song.activity_tags or []
            score = 0.0
            expected_weight = 0.0
            available_weight = 0.0
            reasons = []

            if preferred_genres:
                expected_weight += 25
                if song_genres:
                    available_weight += 25
                    if preferred_genres & song_genres:
                        score += 25
                        reasons.append("ژانر با سلیقه ثبت‌شده‌ات هم‌خوان است")

            has_mood_target = any(_norm(item) for item in requested_moods if item)
            if has_mood_target:
                expected_weight += 20
                if mood_tags:
                    available_weight += 20
                    if _tags_match(requested_moods, mood_tags):
                        score += 20
                        reasons.append("حال‌وهوای آهنگ با درخواستت هماهنگ است")

            has_activity_target = any(_norm(item) for item in requested_activities if item)
            if has_activity_target:
                expected_weight += 20
                if activity_tags:
                    available_weight += 20
                    if _tags_match(requested_activities, activity_tags):
                        score += 20
                        reasons.append("برای فعالیت موردنظرت برچسب مناسبی دارد")

            for field, weight in FEATURE_WEIGHTS.items():
                target = targets.get(field)
                if target is None:
                    continue
                expected_weight += weight
                actual = getattr(song, field, None)
                if actual is None:
                    continue
                available_weight += weight
                closeness = max(0.0, 1.0 - abs(float(actual) - target))
                score += weight * closeness
                if closeness >= 0.75:
                    labels = {
                        "energy": "انرژی آهنگ",
                        "valence": "حال‌وهوای صوتی",
                        "danceability": "ریتم‌پذیری",
                        "acousticness": "فضای آکوستیک",
                        "instrumentalness": "بی‌کلام بودن",
                    }
                    reasons.append(f"{labels[field]} به ترجیحت نزدیک است")

            if history_genres:
                expected_weight += 5
                if song_genres:
                    available_weight += 5
                    history_match = sum(history_genres.get(genre, 0.0) for genre in song_genres)
                    if history_match > 0:
                        score += 5 * min(history_match / max(history_genres.values()), 1.0)
                        reasons.append("با ژانرهایی که اخیراً گوش داده‌ای هم‌خوانی دارد")

            coverage = (available_weight / expected_weight) if expected_weight else 0.0
            if expected_weight and available_weight and coverage >= float(
                getattr(settings, "MUSIC_MEMORY_MIN_RECOMMENDATION_COVERAGE", 0.35)
            ):
                match_score = round((score / expected_weight) * 100)
            else:
                match_score = None

            popularity = int(song.play_count or 0) + int(song.favorite_count or 0)
            ranked.append({
                "song": song,
                "match_score": match_score,
                "match_confidence": round(coverage, 3),
                "reasons": reasons[:3],
                "popularity": popularity,
            })

        if not any(item["match_score"] is not None for item in ranked):
            ranked.sort(
                key=lambda item: (item["popularity"], item["song"].created_at),
                reverse=True,
            )
        else:
            ranked.sort(
                key=lambda item: (
                    item["match_score"] if item["match_score"] is not None else -1,
                    item["match_confidence"],
                    item["popularity"],
                ),
                reverse=True,
            )
        return ranked[:limit]


class UserTasteService:
    """Rebuild UserMusicProfile from meaningful, recent listening and favorites."""

    @classmethod
    def rebuild_from_interactions(cls, user, limit=100):
        if user is None or not getattr(user, "is_authenticated", False):
            raise ValueError("An authenticated user is required to rebuild a taste profile.")
        limit = _safe_limit(limit, default=100, maximum=500)
        interactions = list(
            MusicInteraction.objects.filter(
                user=user,
                event=MusicInteraction.Event.PLAY,
                listened_seconds__gte=30,
                song__status=Song.Status.PUBLISHED,
            )
            .select_related("song")
            .prefetch_related("song__genres")
            .order_by("-created_at")[:limit]
        )
        favorites = list(
            FavoriteSong.objects.filter(user=user, song__status=Song.Status.PUBLISHED)
            .select_related("song")
            .prefetch_related("song__genres")
            .order_by("-created_at")[:limit]
        )
        profile, _ = UserMusicProfile.objects.get_or_create(user=user)
        if not interactions and not favorites:
            return profile

        now = timezone.now()
        feature_totals = {field: 0.0 for field in FEATURE_FIELDS}
        feature_weights = {field: 0.0 for field in FEATURE_FIELDS}
        genre_counts = Counter()
        mood_counts = Counter()
        activity_counts = Counter()
        signals = []

        for item in interactions:
            age_days = max((now - item.created_at).total_seconds() / 86400, 0)
            recency_weight = 1.0 / (1.0 + age_days / 60.0)
            if item.song.duration_seconds:
                listen_ratio = min(item.listened_seconds / max(item.song.duration_seconds, 1), 1.0)
                listen_weight = max(0.25, listen_ratio)
            else:
                listen_weight = 1.0
            signals.append((item.song, recency_weight * listen_weight))

        for item in favorites:
            age_days = max((now - item.created_at).total_seconds() / 86400, 0)
            signals.append((item.song, 1.5 / (1.0 + age_days / 90.0)))

        for song, weight in signals:
            for field in FEATURE_FIELDS:
                value = getattr(song, field, None)
                if value is not None:
                    feature_totals[field] += float(value) * weight
                    feature_weights[field] += weight
            for genre in song.genres.all():
                genre_counts[genre.pk] += weight
            for value in (song.mood_tags or []):
                if _norm(value):
                    mood_counts[_norm(value)] += weight
            for value in (song.activity_tags or []):
                if _norm(value):
                    activity_counts[_norm(value)] += weight

        with transaction.atomic():
            for field in FEATURE_FIELDS:
                if feature_weights[field] > 0:
                    value = feature_totals[field] / feature_weights[field]
                    setattr(profile, field, Decimal(str(round(value, 3))))
            if mood_counts:
                profile.preferred_moods = [key for key, _ in mood_counts.most_common(8)]
            if activity_counts:
                profile.preferred_activities = [key for key, _ in activity_counts.most_common(8)]
            profile.save()
            if genre_counts:
                profile.preferred_genres.set([pk for pk, _ in genre_counts.most_common(5)])
        return profile
