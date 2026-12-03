from django.conf import settings
from django.urls import reverse, NoReverseMatch

from music.models import Song


def song_detail_url(song):
    route_name = getattr(settings, "MUSIC_MEMORY_SONG_DETAIL_URL", "music:song_detail")
    try:
        return reverse(route_name, kwargs={"slug": song.slug})
    except NoReverseMatch:
        # Safe fallback; adjust MUSIC_MEMORY_SONG_DETAIL_URL to your actual URL name.
        return f"/music/song/{song.slug}/"


def serialize_song_cards(song_ids, recommendation_map=None):
    recommendation_map = recommendation_map or {}
    songs = Song.objects.filter(
        pk__in=song_ids, status=Song.Status.PUBLISHED
    ).select_related("album").prefetch_related("artists", "genres")
    by_id = {song.pk: song for song in songs}
    cards = []
    for song_id in song_ids:
        song = by_id.get(song_id)
        if song is None:
            continue
        cover = song.cover
        if not cover and song.album_id and song.album.cover:
            cover = song.album.cover
        try:
            cover_url = cover.url if cover else ""
        except ValueError:
            cover_url = ""
        recommendation = recommendation_map.get(song_id, {})
        cards.append({
            "id": song.pk,
            "title": song.title,
            "artists": list(song.artists.values_list("name", flat=True)),
            "genres": list(song.genres.values_list("name", flat=True)),
            "cover_url": cover_url,
            "detail_url": song_detail_url(song),
            "duration_seconds": song.duration_seconds,
            "match_score": recommendation.get("match_score"),
            "reasons": recommendation.get("reasons", []),
        })
    return cards
