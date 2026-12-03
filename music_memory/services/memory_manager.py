from ..models import MusicKnowledgeDocument, MusicSongMemory
from .indexing import MusicIndexingService


class MusicMemoryManager:
    """High-level operations for indexing and maintaining DJ Austin memory."""

    @staticmethod
    def index_song(song_id, force=False):
        return MusicIndexingService.index_song(song_id, force=force)

    @staticmethod
    def index_all_published_songs(force=False):
        return MusicIndexingService.index_published_songs(force=force)

    @staticmethod
    def index_published_knowledge(force=False):
        results = []
        documents = MusicKnowledgeDocument.objects.filter(
            status=MusicKnowledgeDocument.Status.PUBLISHED
        )
        for document in documents:
            chunks = MusicIndexingService.index_knowledge_document(document, force=force)
            results.append({"document_id": document.pk, "chunks": len(chunks)})
        return results

    @staticmethod
    def rebalance_song_memory_levels():
        """Classify indexed memories by access; never deletes Song records."""
        memories = list(
            MusicSongMemory.objects.filter(is_protected=False)
            .order_by("-access_count", "-last_accessed_at")
        )
        total = len(memories)
        for index, memory in enumerate(memories):
            percentile = (index / max(total, 1))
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
        if memories:
            MusicSongMemory.objects.bulk_update(
                memories, ["memory_level", "importance_score"]
            )
        return {"updated": total}
