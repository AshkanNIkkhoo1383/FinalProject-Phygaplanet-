"""Resolve a safe, predictable visual theme from a song's genre labels."""

import unicodedata

THEME_RULES = (
    (("metal", "rock", "punk", "راک", "متال", "پانک"), "rock"),
    (("jazz", "blues", "swing", "جاز", "بلوز"), "jazz"),
    (("electronic", "edm", "techno", "house", "ترنس", "الکترونیک", "الکترو"), "electronic"),
    (("classical", "orchestral", "کلاسیک"), "classical"),
    (("hip hop", "hip-hop", "rap", "رپ", "هیپ هاپ", "هیپ‌هاپ"), "hiphop"),
    (("ambient", "chill", "lofi", "lo-fi", "آرام", "امبینت", "چیل", "لوفای"), "ambient"),
    (("pop", "پاپ"), "pop"),
)


def _normalise(value):
    value = unicodedata.normalize("NFKC", str(value or ""))
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.casefold().split()).strip()


def resolve_genre_theme(genres):
    names = [_normalise(getattr(genre, "name", genre)) for genre in genres]
    for terms, theme in THEME_RULES:
        for term in terms:
            token = _normalise(term)
            if any(name == token or f" {token} " in f" {name} " for name in names):
                return theme
    return "default"
