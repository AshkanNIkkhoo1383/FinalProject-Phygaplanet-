from django.conf import settings
from django.db.models import F
from django.utils import timezone

from music.models import Song

from ..models import MusicKnowledgeDocument, MusicSongMemory
from .indexing import MusicIndexingService


class MusicMemoryManager:
    """High-level indexing and memory-maintenance operations for DJ Austin."""

    @staticmethod
    def index_song(song_id, force=False):
        return MusicIndexingService.index_song(song_id, force=force)

    @staticmethod
    def index_all_published_songs(force=False, batch_size=None):
        return MusicIndexingService.index_published_songs(force=force, batch_size=batch_size)

    @staticmethod
    def index_draft_songs_for_preview(force=False, batch_size=None):
        """Create embeddings for draft songs used only by the staff preview."""
        return MusicIndexingService.index_draft_songs_for_preview(
            force=force, batch_size=batch_size
        )

    @staticmethod
    def index_published_knowledge(force=False):
        results = []
        documents = MusicKnowledgeDocument.objects.filter(
            status=MusicKnowledgeDocument.Status.PUBLISHED
        ).order_by("pk")
        for document in documents.iterator(chunk_size=100):
            try:
                chunks = MusicIndexingService.index_knowledge_document(
                    document, force=force
                )
                results.append({
                    "document_id": document.pk,
                    "chunks": len(chunks),
                    "failed": False,
                    "error": "",
                })
            except Exception as exc:
                results.append({
                    "document_id": document.pk,
                    "chunks": 0,
                    "failed": True,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        return results

    @staticmethod
    def rebalance_song_memory_levels():
        """Assign lightweight frequency tiers; never deletes Song records."""
        memories = list(
            MusicSongMemory.objects.filter(
                song__status=Song.Status.PUBLISHED,
                index_status=MusicSongMemory.IndexStatus.READY,
                is_protected=False,
            ).order_by("-access_count", "-last_accessed_at", "pk")
        )
        total = len(memories)
        now = timezone.now()
        for index, memory in enumerate(memories):
            percentile = index / max(total, 1)
            if memory.access_count <= 0:
                memory.memory_level = MusicSongMemory.MemoryLevel.LOW
                memory.importance_score = 10
            elif percentile < 0.20:
                memory.memory_level = MusicSongMemory.MemoryLevel.FREQUENT
                memory.importance_score = 90
            elif percentile < 0.75:
                memory.memory_level = MusicSongMemory.MemoryLevel.NORMAL
                memory.importance_score = 55
            else:
                memory.memory_level = MusicSongMemory.MemoryLevel.LOW
                memory.importance_score = 25
            memory.updated_at = now

        if memories:
            MusicSongMemory.objects.bulk_update(
                memories,
                ["memory_level", "importance_score", "updated_at"],
                batch_size=max(1, int(getattr(settings, "MUSIC_MEMORY_DB_BATCH_SIZE", 200))),
            )
        return {"updated": total}
