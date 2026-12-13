import hashlib
import re
import unicodedata


def normalize_text(value):
    """Normalize common Persian/Arabic variants and whitespace for indexing."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "هٔ")
    text = text.replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"\s+", " ", text).strip()


def _names(manager):
    # Use .all() so Django's prefetch_related cache can be reused.
    return [getattr(item, "name", str(item)) for item in manager.all()]


def build_song_document(song):
    """Build a stable, searchable passage from the structured Song model."""
    artists = ", ".join(_names(song.artists))
    genres = ", ".join(_names(song.genres))
    album = song.album.title if song.album_id and song.album else ""
    fields = [
        ("Title", song.title),
        ("Artists", artists),
        ("Album", album),
        ("Genres", genres),
        ("Description", song.description),
        ("AI summary", song.ai_summary),
        ("Keywords", ", ".join(song.search_keywords or [])),
        ("Mood tags", ", ".join(song.mood_tags or [])),
        ("Activity tags", ", ".join(song.activity_tags or [])),
        ("Tempo BPM", song.tempo_bpm),
        ("Energy", song.energy),
        ("Danceability", song.danceability),
        ("Valence", song.valence),
        ("Acousticness", song.acousticness),
        ("Instrumentalness", song.instrumentalness),
        ("Language", song.language_code),
        ("Release date", song.release_date),
    ]
    lines = []
    for label, value in fields:
        if value is None:
            continue
        cleaned = normalize_text(value)
        if cleaned:
            lines.append(f"{label}: {cleaned}")
    return "\n".join(lines)


def text_hash(text):
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()
