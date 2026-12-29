import re
from itertools import islice

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from music.models import Song
from ..models import MusicSongMemory, MusicKnowledgeDocument, MusicKnowledgeChunk
from .document_builder import build_song_document, text_hash
from .embeddings import EmbeddingService


class MusicIndexingService:
    """Idempotent, batch-aware indexing for songs and curated music knowledge."""

    @staticmethod
    def _song_batch(queryset, batch_size):
        iterator = queryset.iterator(chunk_size=batch_size)
        while True:
            batch = list(islice(iterator, batch_size))
            if not batch:
                break
            yield batch

    @classmethod
    def _index_song_batch(cls, songs, force=False):
        if not songs:
            return {
                "indexed": 0, "skipped": 0, "failed": 0,
                "errors": [], "failed_song_ids": [],
            }

        song_ids = [song.pk for song in songs]
        existing = {
            item.song_id: item
            for item in MusicSongMemory.objects.filter(song_id__in=song_ids)
        }
        current_model = EmbeddingService.model_name()
        pending = []
        skipped = 0

        for song in songs:
            document = build_song_document(song)
            digest = text_hash(document)
            memory = existing.get(song.pk)
            if memory and not force and (
                memory.content_hash == digest
                and memory.embedding_model == current_model
                and memory.embedding
                and memory.index_status == MusicSongMemory.IndexStatus.READY
            ):
                skipped += 1
                continue
            pending.append({"song": song, "document": document, "digest": digest, "memory": memory})

        if not pending:
            return {
                "indexed": 0, "skipped": skipped, "failed": 0,
                "errors": [], "failed_song_ids": [],
            }

        # Create missing one-to-one memory rows before embedding.
        for item in pending:
            if item["memory"] is None:
                item["memory"], _ = MusicSongMemory.objects.get_or_create(song=item["song"])

        now = timezone.now()
        for item in pending:
            song = item["song"]
            memory = item["memory"]
            memory.index_status = MusicSongMemory.IndexStatus.PENDING
            memory.searchable_text = item["document"]
            memory.summary = song.ai_summary or (song.description or "")[:700]
            memory.keywords = song.search_keywords or []
            memory.extracted_features = {
                "genres": [obj.name for obj in song.genres.all()],
                "mood_tags": song.mood_tags or [],
                "activity_tags": song.activity_tags or [],
                "energy": float(song.energy) if song.energy is not None else None,
                "valence": float(song.valence) if song.valence is not None else None,
                "tempo_bpm": float(song.tempo_bpm) if song.tempo_bpm is not None else None,
                "danceability": float(song.danceability) if song.danceability is not None else None,
                "acousticness": float(song.acousticness) if song.acousticness is not None else None,
                "instrumentalness": float(song.instrumentalness) if song.instrumentalness is not None else None,
            }
            memory.updated_at = now
        MusicSongMemory.objects.bulk_update(
            [item["memory"] for item in pending],
            ["index_status", "searchable_text", "summary", "keywords", "extracted_features", "updated_at"],
        )

        try:
            vectors = EmbeddingService.encode_documents([item["document"] for item in pending])
        except Exception as exc:
            failed_at = timezone.now()
            for item in pending:
                item["memory"].index_status = MusicSongMemory.IndexStatus.FAILED
                item["memory"].updated_at = failed_at
            MusicSongMemory.objects.bulk_update(
                [item["memory"] for item in pending], ["index_status", "updated_at"]
            )
            return {
                "indexed": 0,
                "skipped": skipped,
                "failed": len(pending),
                "failed_song_ids": [item["song"].pk for item in pending],
                "errors": [f"Song batch: {type(exc).__name__}: {exc}"],
            }

        now = timezone.now()
        memories = []
        for item, vector in zip(pending, vectors):
            song = item["song"]
            memory = item["memory"]
            memory.searchable_text = item["document"]
            memory.summary = song.ai_summary or (song.description or "")[:700]
            memory.keywords = song.search_keywords or []
            memory.extracted_features = {
                "genres": [obj.name for obj in song.genres.all()],
                "mood_tags": song.mood_tags or [],
                "activity_tags": song.activity_tags or [],
                "energy": float(song.energy) if song.energy is not None else None,
                "valence": float(song.valence) if song.valence is not None else None,
                "tempo_bpm": float(song.tempo_bpm) if song.tempo_bpm is not None else None,
                "danceability": float(song.danceability) if song.danceability is not None else None,
                "acousticness": float(song.acousticness) if song.acousticness is not None else None,
                "instrumentalness": float(song.instrumentalness) if song.instrumentalness is not None else None,
            }
            memory.embedding = vector
            memory.embedding_model = current_model
            memory.content_hash = item["digest"]
            memory.index_status = MusicSongMemory.IndexStatus.READY
            memory.indexed_at = now
            memory.updated_at = now
            memories.append(memory)

        MusicSongMemory.objects.bulk_update(
            memories,
            [
                "searchable_text", "summary", "keywords", "extracted_features",
                "embedding", "embedding_model", "content_hash", "index_status",
                "indexed_at", "updated_at",
            ],
            batch_size=max(1, int(getattr(settings, "MUSIC_MEMORY_DB_BATCH_SIZE", 200))),
        )
        return {
            "indexed": len(memories), "skipped": skipped, "failed": 0,
            "errors": [], "failed_song_ids": [],
        }

    @classmethod
    def index_song(cls, song_or_id, force=False):
        song = song_or_id if isinstance(song_or_id, Song) else Song.objects.get(pk=song_or_id)
        result = cls._index_song_batch([song], force=force)
        return MusicSongMemory.objects.get(song_id=song.pk)

    @classmethod
    def index_published_songs(cls, force=False, batch_size=None):
        try:
            batch_size = int(
                batch_size or getattr(settings, "MUSIC_MEMORY_INDEX_BATCH_SIZE", 32)
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Music memory batch size must be an integer.") from exc
        batch_size = max(1, min(batch_size, 128))
        queryset = Song.objects.filter(status=Song.Status.PUBLISHED).select_related(
            "album"
        ).prefetch_related("artists", "genres").order_by("pk")
        totals = {
            "indexed": 0,
            "skipped": 0,
            "failed": 0,
            "errors": [],
            "failed_song_ids": [],
        }
        for batch in cls._song_batch(queryset, batch_size):
            result = cls._index_song_batch(batch, force=force)
            for key in ("indexed", "skipped", "failed"):
                totals[key] += result[key]
            totals["errors"].extend(result.get("errors", []))
            totals["failed_song_ids"].extend(result.get("failed_song_ids", []))
        totals["total"] = totals["indexed"] + totals["skipped"] + totals["failed"]
        return totals

    @classmethod
    def index_draft_songs_for_preview(cls, force=False, batch_size=None):
        """Index draft songs for the staff-only preview catalog."""
        try:
            batch_size = int(
                batch_size or getattr(settings, "MUSIC_MEMORY_INDEX_BATCH_SIZE", 32)
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Music memory batch size must be an integer.") from exc
        batch_size = max(1, min(batch_size, 128))
        queryset = Song.objects.filter(status=Song.Status.DRAFT).select_related(
            "album"
        ).prefetch_related("artists", "genres").order_by("pk")
        totals = {
            "indexed": 0,
            "skipped": 0,
            "failed": 0,
            "errors": [],
            "failed_song_ids": [],
        }
        for batch in cls._song_batch(queryset, batch_size):
            result = cls._index_song_batch(batch, force=force)
            for key in ("indexed", "skipped", "failed"):
                totals[key] += result[key]
            totals["errors"].extend(result.get("errors", []))
            totals["failed_song_ids"].extend(result.get("failed_song_ids", []))
        totals["total"] = totals["indexed"] + totals["skipped"] + totals["failed"]
        return totals

    @staticmethod
    def split_text(text, chunk_size=850, overlap=120):
        chunk_size = int(chunk_size)
        overlap = int(overlap)
        if chunk_size < 1:
            raise ValueError("chunk_size must be greater than zero.")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be >= 0 and smaller than chunk_size.")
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
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= len(text):
                break
            next_start = end - overlap
            start = max(next_start, start + 1)
        return chunks

    @classmethod
    def index_knowledge_document(cls, document_or_id, force=False):
        document = (
            document_or_id
            if isinstance(document_or_id, MusicKnowledgeDocument)
            else MusicKnowledgeDocument.objects.get(pk=document_or_id)
        )
        if document.status != MusicKnowledgeDocument.Status.PUBLISHED:
            # Keep archived/draft material out of retrieval.
            document.chunks.all().delete()
            return []

        text = document.get_rag_text()
        parts = cls.split_text(
            text,
            chunk_size=getattr(settings, "MUSIC_MEMORY_CHUNK_SIZE", 850),
            overlap=getattr(settings, "MUSIC_MEMORY_CHUNK_OVERLAP", 120),
        )
        current_model = EmbeddingService.model_name()
        existing = list(document.chunks.all().order_by("chunk_index"))
        if (
            existing
            and not force
            and [item.content for item in existing] == parts
            and all(item.is_embedded and item.embedding_model == current_model and item.embedding for item in existing)
        ):
            return existing

        # Compute the complete replacement first. A failed embedding must not
        # delete the last known-good chunk set.
        try:
            vectors = EmbeddingService.encode_documents(parts) if parts else []
        except Exception:
            if existing and [item.content for item in existing] != parts:
                # A changed document must not be answered from stale chunks.
                document.chunks.all().update(is_embedded=False)
            # If the text is unchanged, retain its previous vectors for lexical
            # retrieval. The retriever separately excludes old-model vectors from
            # dense ranking, so this does not mix incompatible embedding spaces.
            raise
        replacement = [
            MusicKnowledgeChunk(
                document=document,
                chunk_index=index,
                content=content,
                embedding=vector,
                embedding_model=current_model,
                is_embedded=True,
            )
            for index, (content, vector) in enumerate(zip(parts, vectors))
        ]
        with transaction.atomic():
            document.chunks.all().delete()
            if replacement:
                MusicKnowledgeChunk.objects.bulk_create(
                    replacement,
                    batch_size=max(1, int(getattr(settings, "MUSIC_MEMORY_DB_BATCH_SIZE", 200))),
                )
        return list(document.chunks.all().order_by("chunk_index"))
