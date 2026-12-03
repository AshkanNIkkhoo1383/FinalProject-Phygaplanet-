from django.contrib import admin
from .models import (
    MusicSongMemory, MusicKnowledgeDocument, MusicKnowledgeChunk,
    MusicConversation, MusicMessage, MusicHumanHandoffRequest,
)


@admin.register(MusicSongMemory)
class MusicSongMemoryAdmin(admin.ModelAdmin):
    list_display = ("song", "index_status", "memory_level", "importance_score", "access_count", "indexed_at")
    list_filter = ("index_status", "memory_level", "is_protected")
    search_fields = ("song__title", "searchable_text", "summary")
    readonly_fields = ("content_hash", "indexed_at", "created_at", "updated_at")


class MusicKnowledgeChunkInline(admin.TabularInline):
    model = MusicKnowledgeChunk
    extra = 0
    readonly_fields = ("chunk_index", "is_embedded", "embedding_model", "created_at")


@admin.register(MusicKnowledgeDocument)
class MusicKnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "knowledge_type", "status", "priority", "access_count", "updated_at")
    list_filter = ("knowledge_type", "status", "is_protected")
    search_fields = ("title", "question", "answer", "content", "tags")
    inlines = (MusicKnowledgeChunkInline,)


@admin.register(MusicConversation)
class MusicConversationAdmin(admin.ModelAdmin):
    list_display = ("public_id", "user", "title", "status", "last_message_at")
    list_filter = ("status",)
    search_fields = ("public_id", "title", "user__username")
    readonly_fields = ("public_id", "created_at", "updated_at", "last_message_at")


@admin.register(MusicMessage)
class MusicMessageAdmin(admin.ModelAdmin):
    list_display = ("conversation", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("content", "conversation__public_id")
    readonly_fields = ("created_at",)


@admin.register(MusicHumanHandoffRequest)
class MusicHumanHandoffAdmin(admin.ModelAdmin):
    list_display = ("reference_id", "user", "reason", "status", "assigned_to", "created_at")
    list_filter = ("reason", "status")
    search_fields = ("reference_id", "user_message", "user__username")
    readonly_fields = ("reference_id", "created_at", "updated_at")
