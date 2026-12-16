from django.contrib import admin

from .models import Album, Artist, Genre, Song


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name", "bio")
    readonly_fields = ("created_at",)


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name", "description")


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ("title", "release_date", "created_at")
    search_fields = ("title", "artists__name")
    list_filter = ("release_date",)
    filter_horizontal = ("artists",)
    readonly_fields = ("created_at",)


@admin.register(Song)
class SongAdmin(admin.ModelAdmin):
    list_display = (
        "title", "status", "rights_status", "allow_download",
        "release_date", "created_at",
    )
    list_filter = ("status", "rights_status", "allow_download", "is_explicit", "genres")
    search_fields = ("title", "artists__name", "album__title", "ai_summary")
    filter_horizontal = ("artists", "genres")
    readonly_fields = ("slug", "created_at", "updated_at")
    list_select_related = ("album",)
    date_hierarchy = "created_at"
    fieldsets = (
        ("اطلاعات اصلی", {"fields": ("title", "slug", "artists", "album", "genres", "description")}),
        ("رسانه", {"fields": ("audio_file", "cover", "duration_seconds")}),
        ("فراداده موسیقی", {"fields": ("release_date", "language_code", "record_label", "track_number", "is_explicit")}),
        ("ویژگی‌های پیشنهاد", {"fields": (
            "tempo_bpm", "energy", "danceability", "valence",
            "acousticness", "instrumentalness", "mood_tags", "activity_tags",
        )}),
        ("جستجوی هوشمند", {"fields": ("ai_summary", "search_keywords")}),
        ("انتشار و حقوق", {"fields": ("status", "rights_status", "allow_download", "created_by")}),
        ("زمان‌ها", {"fields": ("created_at", "updated_at")}),
    )


# Django autodiscovers admin.py, not arbitrary modules such as admin_extra.py.
# Importing this module here registers the auxiliary models exactly once.
from . import admin_extra  # noqa: E402,F401
