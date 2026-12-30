import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class MusicSongMemory(models.Model):
    """Semantic-memory record for an existing music.Song."""

    class IndexStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    class MemoryLevel(models.TextChoices):
        FREQUENT = "frequent", "Frequent"
        NORMAL = "normal", "Normal"
        LOW = "low", "Low"

    song = models.OneToOneField(
        "music.Song", on_delete=models.CASCADE, related_name="memory_record"
    )
    searchable_text = models.TextField(blank=True)
    summary = models.TextField(blank=True)
    keywords = models.JSONField(default=list, blank=True)
    extracted_features = models.JSONField(default=dict, blank=True)
    embedding = models.JSONField(default=list, blank=True)
    embedding_model = models.CharField(max_length=180, blank=True)
    content_hash = models.CharField(max_length=64, blank=True)
    index_status = models.CharField(
        max_length=16, choices=IndexStatus.choices, default=IndexStatus.PENDING
    )
    indexed_at = models.DateTimeField(null=True, blank=True)
    access_count = models.PositiveBigIntegerField(default=0)
    last_accessed_at = models.DateTimeField(null=True, blank=True)
    importance_score = models.PositiveSmallIntegerField(default=50)
    memory_level = models.CharField(
        max_length=12, choices=MemoryLevel.choices, default=MemoryLevel.NORMAL
    )
    is_protected = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Song memory"
        verbose_name_plural = "Song memories"
        indexes = [
            models.Index(fields=["index_status", "memory_level"], name="mm_song_status_level_idx"),
            models.Index(fields=["last_accessed_at"], name="mm_song_last_access_idx"),
        ]

    def __str__(self):
        return f"Memory: {self.song.title}"


class MusicKnowledgeDocument(models.Model):
    """Curated music knowledge: FAQs, genre guides, listening guides and policies."""

    class KnowledgeType(models.TextChoices):
        FAQ = "faq", "Frequently asked question"
        GENRE_GUIDE = "genre_guide", "Genre guide"
        LISTENING_GUIDE = "listening_guide", "Listening guide"
        ARTIST_CONTEXT = "artist_context", "Artist context"
        PLATFORM_POLICY = "platform_policy", "Platform policy"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        ARCHIVED = "archived", "Archived"

    title = models.CharField(max_length=220)
    knowledge_type = models.CharField(max_length=24, choices=KnowledgeType.choices)
    question = models.TextField(blank=True)
    answer = models.TextField(blank=True)
    content = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    source = models.CharField(max_length=220, blank=True)
    priority = models.PositiveSmallIntegerField(default=3)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    is_protected = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="music_knowledge_documents"
    )
    access_count = models.PositiveBigIntegerField(default=0)
    last_accessed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-priority", "-updated_at"]
        indexes = [
            models.Index(fields=["status", "knowledge_type"], name="mm_knowledge_status_type_idx"),
        ]

    def save(self, *args, **kwargs):
        indexed_fields = {
            "title", "knowledge_type", "question", "answer",
            "content", "tags", "source",
        }
        update_fields = kwargs.get("update_fields")
        fields_to_check = (
            indexed_fields if update_fields is None
            else indexed_fields.intersection(update_fields)
        )
        previous = None
        if self.pk and fields_to_check:
            previous = type(self).objects.filter(pk=self.pk).values(
                *fields_to_check
            ).first()

        super().save(*args, **kwargs)

        if previous and any(
            previous[field] != getattr(self, field)
            for field in fields_to_check
        ):
            # Do not let the retriever serve chunks from an older revision.
            # Current document text remains available to lexical fallback.
            self.chunks.filter(is_embedded=True).update(is_embedded=False)

    def get_rag_text(self):
        parts = [
            f"Title: {self.title}",
            f"Type: {self.get_knowledge_type_display()}",
            f"Tags: {', '.join(self.tags or [])}",
        ]
        if self.question:
            parts.append(f"Question: {self.question}")
        if self.answer:
            parts.append(f"Answer: {self.answer}")
        if self.content:
            parts.append(f"Content: {self.content}")
        if self.source:
            parts.append(f"Source: {self.source}")
        return "\n".join(parts)

    def __str__(self):
        return self.title


class MusicKnowledgeChunk(models.Model):
    document = models.ForeignKey(
        MusicKnowledgeDocument, on_delete=models.CASCADE, related_name="chunks"
    )
    chunk_index = models.PositiveIntegerField()
    content = models.TextField()
    embedding = models.JSONField(default=list, blank=True)
    embedding_model = models.CharField(max_length=180, blank=True)
    is_embedded = models.BooleanField(default=False)
    access_count = models.PositiveBigIntegerField(default=0)
    last_accessed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["document_id", "chunk_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "chunk_index"], name="mm_unique_doc_chunk"
            )
        ]
        indexes = [models.Index(fields=["is_embedded"], name="mm_chunk_embedded_idx")]

    def __str__(self):
        return f"{self.document.title} / {self.chunk_index}"


class MusicConversation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"
        ARCHIVED = "archived", "Archived"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="dj_austin_conversations"
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    title = models.CharField(max_length=180, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    context = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-last_message_at"]
        indexes = [
            models.Index(fields=["user", "status", "last_message_at"], name="mm_conv_user_status_idx"),
        ]

    def __str__(self):
        return self.title or f"DJ Austin chat {self.public_id}"


class MusicMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "DJ Austin"

    conversation = models.ForeignKey(
        MusicConversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=12, choices=Role.choices)
    content = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["conversation", "created_at"], name="mm_message_conv_date_idx"),
        ]

    def __str__(self):
        return f"{self.role}: {self.content[:60]}"


class MusicHumanHandoffRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In progress"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    class Reason(models.TextChoices):
        OUT_OF_SCOPE = "out_of_scope", "Out of music scope"
        NEEDS_HUMAN = "needs_human", "Needs human review"
        RIGHTS = "rights", "Copyright or permission question"
        TECHNICAL = "technical", "Technical issue"

    reference_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="music_handoff_requests"
    )
    conversation = models.ForeignKey(
        MusicConversation, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="handoff_requests"
    )
    session_key = models.CharField(max_length=64, blank=True)
    user_message = models.TextField()
    reason = models.CharField(max_length=16, choices=Reason.choices)
    classification_reason = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="assigned_music_handoffs"
    )
    admin_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"], name="mm_handoff_status_date_idx"),
        ]

    def __str__(self):
        return f"Music handoff {self.reference_id}"
