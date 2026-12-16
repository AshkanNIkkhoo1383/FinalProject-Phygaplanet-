from django.contrib import admin

from .models_extra import (
    FavoriteSong,
    MusicInteraction,
    Playlist,
    PlaylistSong,
    UserMusicProfile,
)


@admin.register(UserMusicProfile)
class UserMusicProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "updated_at")
    search_fields = ("user__username", "user__email")
    filter_horizontal = ("preferred_genres",)
    readonly_fields = ("updated_at",)


@admin.register(MusicInteraction)
class MusicInteractionAdmin(admin.ModelAdmin):
    list_display = ("song", "event", "user", "listened_seconds", "created_at")
    list_filter = ("event", "created_at")
    search_fields = ("song__title", "user__username", "session_key")
    readonly_fields = ("created_at",)
    list_select_related = ("song", "user")


@admin.register(FavoriteSong)
class FavoriteSongAdmin(admin.ModelAdmin):
    list_display = ("user", "song", "created_at")
    search_fields = ("user__username", "song__title")
    readonly_fields = ("created_at",)
    list_select_related = ("user", "song")


class PlaylistSongInline(admin.TabularInline):
    model = PlaylistSong
    extra = 0
    autocomplete_fields = ("song",)


@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "is_public", "updated_at")
    list_filter = ("is_public", "created_at")
    search_fields = ("name", "user__username")
    inlines = (PlaylistSongInline,)
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ("user",)
