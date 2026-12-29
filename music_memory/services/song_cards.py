from django.conf import settings
from django.urls import NoReverseMatch, reverse

from music.models import Song


def song_detail_url(song):
    route_name = getattr(settings, "MUSIC_MEMORY_SONG_DETAIL_URL", "music:song_detail")
    try:
        return reverse(route_name, kwargs={"slug": song.slug})
    except NoReverseMatch:
        fallback = getattr(settings, "MUSIC_MEMORY_SONG_DETAIL_FALLBACK", "/music/song/{slug}/")
        return fallback.format(slug=song.slug)


def serialize_song_cards(song_ids, recommendation_map=None, include_drafts=False):
    recommendation_map = recommendation_map or {}
    ordered_ids = list(dict.fromkeys(song_ids or []))
    if not ordered_ids:
        return []
    visible_statuses = [Song.Status.PUBLISHED]
    if include_drafts:
        visible_statuses.append(Song.Status.DRAFT)
    songs = Song.objects.filter(
        pk__in=ordered_ids,
        status__in=visible_statuses,
    ).select_related("album").prefetch_related("artists", "genres")
    by_id = {song.pk: song for song in songs}
    cards = []
    for song_id in ordered_ids:
        song = by_id.get(song_id)
        if song is None:
            continue
        cover = song.cover
        if not cover and song.album_id and song.album:
            cover = song.album.cover
        try:
            cover_url = cover.url if cover else ""
        except (ValueError, AttributeError):
            cover_url = ""
        recommendation = recommendation_map.get(song_id, {})
        cards.append({
            "id": song.pk,
            "title": song.title,
            "status": song.status,
            "artists": [artist.name for artist in song.artists.all()],
            "genres": [genre.name for genre in song.genres.all()],
            "cover_url": cover_url,
            "detail_url": song_detail_url(song),
            "duration_seconds": song.duration_seconds,
            "match_score": recommendation.get("match_score"),
            "match_confidence": recommendation.get("match_confidence"),
            "reasons": recommendation.get("reasons", []),
        })
    return cards
