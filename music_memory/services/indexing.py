import re
from django.utils import timezone

from music.models import Song
from ..models import MusicSongMemory, MusicKnowledgeDocument, MusicKnowledgeChunk
from .document_builder import build_song_document, text_hash
from .embeddings import EmbeddingService


class MusicIndexingService:
    """Build and refresh semantic memories for songs and curated documents."""

    @classmethod
    def index_song(cls, song_or_id, force=False):
        song = song_or_id if isinstance(song_or_id, Song) else Song.objects.get(pk=song_or_id)
        document = build_song_document(song)
        digest = text_hash(document)
        memory, _ = MusicSongMemory.objects.get_or_create(song=song)
        if (
            not force
            and memory.content_hash == digest
            and memory.embedding
            and memory.index_status == MusicSongMemory.IndexStatus.READY
        ):
            return memory

        memory.index_status = MusicSongMemory.IndexStatus.PENDING
        memory.searchable_text = document
        memory.summary = song.ai_summary or song.description[:700]
        memory.keywords = song.search_keywords or []
        memory.extracted_features = {
            "genres": list(song.genres.values_list("name", flat=True)),
            "mood_tags": song.mood_tags or [],
            "activity_tags": song.activity_tags or [],
            "energy": float(song.energy) if song.energy is not None else None,
            "valence": float(song.valence) if song.valence is not None else None,
            "tempo_bpm": float(song.tempo_bpm) if song.tempo_bpm is not None else None,
        }
        memory.save()
        try:
            vector = EmbeddingService.encode_document(document)
        except Exception:
            memory.index_status = MusicSongMemory.IndexStatus.FAILED
            memory.save(update_fields=["index_status", "updated_at"])
            raise
        memory.embedding = vector
        memory.embedding_model = EmbeddingService.model_name()
        memory.content_hash = digest
        memory.index_status = MusicSongMemory.IndexStatus.READY
        memory.indexed_at = timezone.now()
        memory.save()
        return memory

    @classmethod
    def index_published_songs(cls, force=False):
        songs = Song.objects.filter(status=Song.Status.PUBLISHED).prefetch_related(
            "artists", "genres"
        ).select_related("album")
        indexed = 0
        skipped = 0
        for song in songs:
            before = MusicSongMemory.objects.filter(song=song).values_list(
                "content_hash", flat=True
            ).first()
            memory = cls.index_song(song, force=force)
            if before == memory.content_hash and not force:
                skipped += 1
            else:
                indexed += 1
        return {"indexed": indexed, "skipped": skipped}

    @staticmethod
    def split_text(text, chunk_size=850, overlap=120):
        text = re.sub(r"\s+", " ", text or "").strip()
        if not text:
            return []
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start, end)
                if boundary > start + chunk_size // 2:
                    end = boundary
            chunks.append(text[start:end].strip())
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
        return [chunk for chunk in chunks if chunk]

    @classmethod
    def index_knowledge_document(cls, document_or_id, force=False):
        document = (
            document_or_id if isinstance(document_or_id, MusicKnowledgeDocument)
            else MusicKnowledgeDocument.objects.get(pk=document_or_id)
        )
        text = document.get_rag_text()
        parts = cls.split_text(text)
        existing = list(document.chunks.all())
        if existing and not force:
            old_content = [item.content for item in existing]
            if old_content == parts and all(item.is_embedded for item in existing):
                return existing
        document.chunks.all().delete()
        chunks = []
        for index, content in enumerate(parts):
            vector = EmbeddingService.encode_document(content)
            chunks.append(MusicKnowledgeChunk(
                document=document,
                chunk_index=index,
                content=content,
                embedding=vector,
                embedding_model=EmbeddingService.model_name(),
                is_embedded=True,
            ))
        return MusicKnowledgeChunk.objects.bulk_create(chunks)
