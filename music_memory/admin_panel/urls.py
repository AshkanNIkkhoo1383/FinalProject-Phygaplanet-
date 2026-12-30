from django.urls import path

from . import views

app_name = "music_memory_admin"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("draft-preview/", views.draft_preview, name="draft_preview"),
    path("songs/", views.songs, name="songs"),
    path("songs/new/", views.song_form, name="song_create"),
    path("songs/<int:pk>/edit/", views.song_form, name="song_edit"),
    path("songs/<int:pk>/reindex/", views.reindex_song, name="song_reindex"),
    path("artists/", views.artists, name="artists"),
    path("artists/new/", views.artist_form, name="artist_create"),
    path("artists/<int:pk>/edit/", views.artist_form, name="artist_edit"),
    path("artists/<int:pk>/delete/", views.artist_delete, name="artist_delete"),
    path("albums/", views.albums, name="albums"),
    path("albums/new/", views.album_form, name="album_create"),
    path("albums/<int:pk>/edit/", views.album_form, name="album_edit"),
    path("albums/<int:pk>/delete/", views.album_delete, name="album_delete"),
    path("genres/", views.genres, name="genres"),
    path("genres/new/", views.genre_form, name="genre_create"),
    path("genres/<int:pk>/edit/", views.genre_form, name="genre_edit"),
    path("genres/<int:pk>/delete/", views.genre_delete, name="genre_delete"),
    path("playlists/", views.playlists, name="playlists"),
    path("memories/", views.memories, name="memories"),
    path("memories/<int:pk>/edit/", views.memory_edit, name="memory_edit"),
    path("knowledge/", views.knowledge_list, name="knowledge"),
    path("knowledge/new/", views.knowledge_form, name="knowledge_create"),
    path("knowledge/<int:pk>/edit/", views.knowledge_form, name="knowledge_edit"),
    path("knowledge/<int:pk>/delete/", views.knowledge_delete, name="knowledge_delete"),
    path("index/", views.run_indexing, name="run_indexing"),
    path("memories/rebalance/", views.rebalance_memories, name="rebalance"),
    path("handoffs/", views.handoff_list, name="handoffs"),
    path("handoffs/<int:pk>/", views.handoff_update, name="handoff_update"),
    path("conversations/", views.conversations, name="conversations"),
    path("conversations/<int:pk>/", views.conversation_detail, name="conversation_detail"),
    path("interactions/", views.interactions, name="interactions"),
    path("profiles/", views.profiles, name="profiles"),
]
