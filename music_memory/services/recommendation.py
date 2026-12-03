from collections import Counter

from django.db.models import Count, Q

from music.models import Song
from music.models_extra import UserMusicProfile, MusicInteraction, FavoriteSong

from .mood_parser import MoodContextParser


FEATURE_FIELDS = ("energy", "valence", "danceability", "acousticness", "instrumentalness")


def _norm(value):
    return str(value or "").strip().lower().replace("ي", "ی").replace("ك", "ک")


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


def _canonical_tag(value):
    value = _norm(value)
    for canonical, aliases in TAG_ALIASES.items():
        if value == canonical or value in {_norm(alias) for alias in aliases}:
            return canonical
    return value


def _tags_match(wanted, actual):
    wanted = {_canonical_tag(item) for item in (wanted or []) if _norm(item)}
    actual = {_canonical_tag(item) for item in (actual or []) if _norm(item)}
    if not wanted or not actual:
        return False
    return bool(wanted & actual)


class MusicRecommendationService:
    """Transparent metadata/profile recommender; no personality diagnosis."""

    @classmethod
    def recommend(cls, user=None, query="", limit=5, mood_context=None):
        context = mood_context or MoodContextParser.parse(query)
        profile = None
        if user is not None and getattr(user, "is_authenticated", False):
            try:
                profile = user.music_profile
            except (UserMusicProfile.DoesNotExist, AttributeError):
                profile = None

        preferred_genres = set()
        preferred_moods = []
        preferred_activities = []
        profile_targets = {}
        if profile:
            preferred_genres = {_norm(x) for x in profile.preferred_genres.values_list("name", flat=True)}
            preferred_moods = profile.preferred_moods or []
            preferred_activities = profile.preferred_activities or []
            for field in FEATURE_FIELDS:
                value = getattr(profile, field, None)
                if value is not None:
                    profile_targets[field] = float(value)

        targets = dict(profile_targets)
        if context.get("energy") is not None:
            targets["energy"] = float(context["energy"])
        if context.get("valence") is not None:
            targets["valence"] = float(context["valence"])

        songs = Song.objects.filter(status=Song.Status.PUBLISHED).select_related("album").prefetch_related(
            "artists", "genres"
        ).annotate(
            play_count=Count("interactions", filter=Q(interactions__event=MusicInteraction.Event.PLAY), distinct=True),
            favorite_count=Count("favorited_by", distinct=True),
        )

        history_genres = Counter()
        if user is not None and getattr(user, "is_authenticated", False):
            played = MusicInteraction.objects.filter(
                user=user, event=MusicInteraction.Event.PLAY
            ).select_related("song").prefetch_related("song__genres").order_by("-created_at")[:80]
            for item in played:
                for genre in item.song.genres.all():
                    history_genres[_norm(genre.name)] += 1

        ranked = []
        for song in songs:
            score = 0.0
            maximum = 0.0
            reasons = []
            song_genres = {_norm(x) for x in song.genres.values_list("name", flat=True)}
            mood_tags = song.mood_tags or []
            activity_tags = song.activity_tags or []

            if preferred_genres and song_genres:
                maximum += 25
                if preferred_genres & song_genres:
                    score += 25
                    reasons.append("ژانر با سلیقه ثبت‌شده‌ات هم‌خوان است")
            if (context.get("mood") or preferred_moods) and mood_tags:
                maximum += 20
                if _tags_match([context.get("mood")] + preferred_moods, mood_tags):
                    score += 20
                    reasons.append("برچسب حال‌وهوا با درخواستت هماهنگ است")
            if (context.get("activity") or preferred_activities) and activity_tags:
                maximum += 20
                if _tags_match([context.get("activity")] + preferred_activities, activity_tags):
                    score += 20
                    reasons.append("برای فعالیت موردنظرت برچسب مناسبی دارد")

            numeric_weights = {
                "energy": 12, "valence": 10, "danceability": 8,
                "acousticness": 7, "instrumentalness": 5,
            }
            for field, weight in numeric_weights.items():
                target = targets.get(field)
                actual = getattr(song, field, None)
                if target is None or actual is None:
                    continue
                maximum += weight
                closeness = max(0.0, 1.0 - abs(float(actual) - target))
                score += weight * closeness
                if closeness >= 0.75:
                    reasons.append(f"ویژگی {field} به ترجیحت نزدیک است")

            if history_genres:
                maximum += 5
                if any(genre in history_genres for genre in song_genres):
                    score += 5
                    reasons.append("به ژانرهایی نزدیک است که قبلاً پخش کرده‌ای")

            if maximum:
                match = round((score / maximum) * 100)
            else:
                # No profile/context yet: popularity is a fallback ranking, not a match claim.
                match = None
            ranked.append({
                "song": song,
                "match_score": match,
                "reasons": reasons[:3],
                "popularity": int(song.play_count or 0) + int(song.favorite_count or 0),
            })

        if not any(item["match_score"] is not None for item in ranked):
            ranked.sort(key=lambda item: (item["popularity"], item["song"].created_at), reverse=True)
        else:
            ranked.sort(
                key=lambda item: (
                    item["match_score"] if item["match_score"] is not None else -1,
                    item["popularity"],
                ), reverse=True
            )
        return ranked[:limit]


class UserTasteService:
    """Rebuild the existing UserMusicProfile from meaningful play history."""

    @classmethod
    def rebuild_from_interactions(cls, user, limit=100):
        interactions = list(
            MusicInteraction.objects.filter(user=user, event=MusicInteraction.Event.PLAY)
            .select_related("song").prefetch_related("song__genres")
            .order_by("-created_at")[:limit]
        )
        # Prefer plays with measurable listening time; fallback to recent play events.
        meaningful = [item for item in interactions if item.listened_seconds >= 30] or interactions
        profile, _ = UserMusicProfile.objects.get_or_create(user=user)
        if not meaningful:
            return profile

        for field in FEATURE_FIELDS:
            values = [float(getattr(item.song, field)) for item in meaningful if getattr(item.song, field) is not None]
            if values:
                setattr(profile, field, sum(values) / len(values))

        genre_counts = Counter()
        mood_counts = Counter()
        activity_counts = Counter()
        for item in meaningful:
            for genre in item.song.genres.all():
                genre_counts[genre.pk] += 1
            mood_counts.update(_norm(value) for value in (item.song.mood_tags or []))
            activity_counts.update(_norm(value) for value in (item.song.activity_tags or []))

        profile.save()
        if genre_counts:
            profile.preferred_genres.set([pk for pk, _ in genre_counts.most_common(5)])
        profile.preferred_moods = [value for value, _ in mood_counts.most_common(8)]
        profile.preferred_activities = [value for value, _ in activity_counts.most_common(8)]
        profile.save(update_fields=["preferred_moods", "preferred_activities", "updated_at"])
        return profile
