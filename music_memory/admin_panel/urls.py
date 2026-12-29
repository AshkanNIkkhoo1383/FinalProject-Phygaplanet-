from django.urls import path

from . import views

app_name = "music_memory_admin"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("songs/", views.songs, name="songs"),
    path("songs/new/", views.song_form, name="song_create"),
    path("songs/<int:pk>/edit/", views.song_form, name="song_edit"),
    path("songs/<int:pk>/reindex/", views.reindex_song, name="song_reindex"),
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
