import hashlib


def build_song_document(song):
    """Create one searchable text document from the structured Song model."""
    artists = ", ".join(song.artists.values_list("name", flat=True))
    genres = ", ".join(song.genres.values_list("name", flat=True))
    album = song.album.title if song.album_id else ""
    lines = [
        f"Title: {song.title}",
        f"Artists: {artists}",
        f"Album: {album}",
        f"Genres: {genres}",
        f"Description: {song.description}",
        f"AI summary: {song.ai_summary}",
        f"Keywords: {', '.join(song.search_keywords or [])}",
        f"Mood tags: {', '.join(song.mood_tags or [])}",
        f"Activity tags: {', '.join(song.activity_tags or [])}",
        f"Tempo BPM: {song.tempo_bpm or ''}",
        f"Energy: {song.energy if song.energy is not None else ''}",
        f"Danceability: {song.danceability if song.danceability is not None else ''}",
        f"Valence: {song.valence if song.valence is not None else ''}",
        f"Acousticness: {song.acousticness if song.acousticness is not None else ''}",
        f"Instrumentalness: {song.instrumentalness if song.instrumentalness is not None else ''}",
        f"Language: {song.language_code}",
    ]
    return "\n".join(line for line in lines if line.split(":", 1)[-1].strip())


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
