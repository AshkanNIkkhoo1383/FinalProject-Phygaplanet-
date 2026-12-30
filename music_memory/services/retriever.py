import math
import re
import unicodedata
from types import SimpleNamespace

from django.conf import settings
from django.db.models import F, Q
from django.utils import timezone

from music.models import Song
from ..models import MusicSongMemory, MusicKnowledgeChunk, MusicKnowledgeDocument
from .embeddings import EmbeddingService


def _finite_vector(values):
    try:
        vector = [float(value) for value in values]
    except (TypeError, ValueError):
        return None
    if not vector or not all(math.isfinite(value) for value in vector):
        return None
    return vector


def cosine_similarity(left, right):
    left = _finite_vector(left or [])
    right = _finite_vector(right or [])
    if left is None or right is None or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm <= 1e-12 or right_norm <= 1e-12:
        return 0.0
    score = dot / (left_norm * right_norm)
    return max(-1.0, min(1.0, score)) if math.isfinite(score) else 0.0




def _rank_dense(query_vector, candidates, threshold):
    """Vectorized cosine ranking with a safe Python fallback."""
    query = _finite_vector(query_vector or [])
    if query is None:
        return []
    valid = []
    for item in candidates:
        vector = _finite_vector(item.embedding)
        if vector is not None and len(vector) == len(query):
            valid.append((item, vector))
    if not valid:
        return []
    try:
        import numpy as np

        matrix = np.asarray([vector for _, vector in valid], dtype=np.float32)
        query_array = np.asarray(query, dtype=np.float32)
        matrix_norms = np.linalg.norm(matrix, axis=1)
        query_norm = float(np.linalg.norm(query_array))
        if query_norm <= 1e-12:
            return []
        denominators = matrix_norms * query_norm
        dot_products = matrix @ query_array
        scores = np.divide(
            dot_products,
            denominators,
            out=np.zeros_like(dot_products, dtype=np.float32),
            where=denominators > 1e-12,
        )
        ranked = [
            (float(score), item)
            for (item, _), score in zip(valid, scores.tolist())
            if math.isfinite(float(score)) and float(score) >= threshold
        ]
    except ImportError:
        ranked = []
        for item, vector in valid:
            score = cosine_similarity(query, vector)
            if score >= threshold:
                ranked.append((score, item))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return ranked


def _normalize_lexical(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = text.replace("\u200c", " ").replace("\u200f", "")
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _lexical_score(query, fields):
    query_norm = _normalize_lexical(query)
    if not query_norm:
        return 0.0
    stopwords = {
        "من", "تو", "ما", "شما", "یه", "یک", "برای", "از", "به", "با", "که", "و",
        "را", "این", "اون", "آن", "می", "خوام", "میخوام", "می خوام",
        "the", "a", "an", "for", "of", "with", "to", "me", "i", "want",
    }
    tokens = [token for token in query_norm.split() if len(token) > 1 and token not in stopwords]
    if not tokens:
        return 0.0
    normalized_fields = [_normalize_lexical(value) for value in fields if value]
    if not normalized_fields:
        return 0.0
    field_tokens = [set(value.split()) for value in normalized_fields]
    phrase_pattern = r"(?<!\w)" + re.escape(query_norm) + r"(?!\w)"
    full_phrase = any(re.search(phrase_pattern, value) for value in normalized_fields)
    unique_tokens = set(tokens)
    matched = sum(
        1 for token in unique_tokens
        if any(token in available for available in field_tokens)
    )
    return (2.0 if full_phrase else 0.0) + matched / max(len(unique_tokens), 1)


def reciprocal_rank_fusion(result_lists, k=60):
    """Merge ranked object lists. Each list item is an object with a stable pk/id."""
    try:
        k = max(1, int(k))
    except (TypeError, ValueError):
        k = 60
    fused = {}
    objects = {}
    for results in result_lists:
        for rank, item in enumerate(results, start=1):
            key = getattr(item, "pk", getattr(item, "id", None))
            if key is None:
                continue
            objects[key] = item
            fused[key] = fused.get(key, 0.0) + 1.0 / (int(k) + rank)
    ordered_ids = sorted(fused, key=lambda key: fused[key], reverse=True)
    return [(fused[key], objects[key]) for key in ordered_ids]


class MusicRetriever:
    """Small/medium-catalog hybrid retrieval over JSON-stored embeddings.

    Keep these public methods stable so this backend can later be replaced by
    pgvector, Qdrant or another vector index without changing DJAustinRAG.
    """

    @staticmethod
    def _top_k(value, default=8):
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = default
        return max(1, min(value, 50))

    @staticmethod
    def _threshold(value, default=0.20):
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = float(default)
        if not math.isfinite(value):
            value = float(default)
        return max(-1.0, min(value, 1.0))

    @staticmethod
    def _candidate_limit(value, minimum):
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = minimum
        return max(minimum, value)

    @staticmethod
    def _bump_song_access(ids):
        if ids:
            MusicSongMemory.objects.filter(pk__in=ids).update(
                access_count=F("access_count") + 1,
                last_accessed_at=timezone.now(),
            )

    @staticmethod
    def _bump_chunk_access(ids):
        # Document-level lexical fallback hits have synthetic string IDs and
        # are not persisted chunks, so only update real database chunk IDs.
        ids = [item_id for item_id in ids if isinstance(item_id, int)]
        if ids:
            MusicKnowledgeChunk.objects.filter(pk__in=ids).update(
                access_count=F("access_count") + 1,
                last_accessed_at=timezone.now(),
            )

    @classmethod
    def _search_song_memories(
        cls, query_vector, *, song_status, top_k=8, min_score=None,
        filters=None, query_text=None, record_access=True,
    ):
        top_k = cls._top_k(top_k)
        threshold = cls._threshold(
            min_score if min_score is not None else getattr(settings, "MUSIC_MEMORY_MIN_SIMILARITY", 0.20),
            default=0.20,
        )
        filters = filters if isinstance(filters, dict) else {}
        current_model = EmbeddingService.model_name()
        queryset = MusicSongMemory.objects.filter(
            index_status__in=[
                MusicSongMemory.IndexStatus.READY,
                MusicSongMemory.IndexStatus.FAILED,
            ],
            song__status=song_status,
        ).select_related("song", "song__album").prefetch_related(
            "song__artists", "song__genres"
        )
        genre = filters.get("genre")
        if genre:
            queryset = queryset.filter(song__genres__name__iexact=str(genre).strip()).distinct()
        language = filters.get("language")
        if language:
            queryset = queryset.filter(song__language_code__iexact=str(language).strip())

        candidate_limit = cls._candidate_limit(
            getattr(settings, "MUSIC_MEMORY_MAX_RETRIEVAL_CANDIDATES", 5000),
            top_k,
        )
        candidates = list(queryset.order_by("pk")[:candidate_limit])
        dense_candidates = [
            memory for memory in candidates
            if (
                memory.index_status == MusicSongMemory.IndexStatus.READY
                and memory.embedding_model == current_model
            )
        ]
        dense = _rank_dense(query_vector, dense_candidates, threshold)
        dense_objects = [memory for _, memory in dense[:max(top_k * 4, 20)]]

        lexical_objects = []
        if query_text and query_text.strip():
            lexical_ranked = []
            for memory in candidates:
                song = memory.song
                fields = [
                    song.title, song.description, song.ai_summary,
                    song.album.title if song.album_id and song.album else "",
                    " ".join(item.name for item in song.artists.all()),
                    " ".join(item.name for item in song.genres.all()),
                    " ".join(memory.keywords or []), memory.searchable_text,
                ]
                score = _lexical_score(query_text, fields)
                if score > 0:
                    lexical_ranked.append((score, memory))
            lexical_ranked.sort(key=lambda pair: pair[0], reverse=True)
            lexical_objects = [memory for _, memory in lexical_ranked[:max(top_k * 4, 20)]]

        fused = reciprocal_rank_fusion(
            [dense_objects, lexical_objects],
            k=getattr(settings, "MUSIC_MEMORY_RRF_K", 60),
        ) if lexical_objects else dense[:]
        results = []
        seen = set()
        for retrieval_score, memory in fused:
            if memory.pk in seen:
                continue
            seen.add(memory.pk)
            results.append((retrieval_score, memory))
            if len(results) >= top_k:
                break
        if record_access:
            cls._bump_song_access([memory.pk for _, memory in results])
        return results

    @classmethod
    def search_songs(cls, query_vector, top_k=8, min_score=None, filters=None, query_text=None):
        """Public retrieval: only published songs can enter DJ Austin context."""
        return cls._search_song_memories(
            query_vector,
            song_status=Song.Status.PUBLISHED,
            top_k=top_k,
            min_score=min_score,
            filters=filters,
            query_text=query_text,
            record_access=True,
        )

    @classmethod
    def search_draft_songs_for_admin(
        cls, query_vector, top_k=8, min_score=None, filters=None, query_text=None,
    ):
        """Staff preview only: search indexed drafts without affecting real access metrics."""
        return cls._search_song_memories(
            query_vector,
            song_status=Song.Status.DRAFT,
            top_k=top_k,
            min_score=min_score,
            filters=filters,
            query_text=query_text,
            record_access=False,
        )

    @classmethod
    def search_knowledge(cls, query_vector, top_k=5, min_score=None, query_text=None):
        top_k = cls._top_k(top_k, default=5)
        if min_score is None:
            min_score = getattr(settings, "MUSIC_MEMORY_KNOWLEDGE_MIN_SIMILARITY", 0.18)
        threshold = cls._threshold(min_score, default=0.18)
        current_model = EmbeddingService.model_name()
        queryset = MusicKnowledgeChunk.objects.filter(
            is_embedded=True,
            document__status=MusicKnowledgeDocument.Status.PUBLISHED,
        ).select_related("document")
        candidate_limit = cls._candidate_limit(
            getattr(settings, "MUSIC_MEMORY_MAX_KNOWLEDGE_CANDIDATES", 3000),
            top_k,
        )
        candidates = list(queryset.order_by("pk")[:candidate_limit])
        dense_candidates = [
            chunk for chunk in candidates
            if chunk.embedding_model == current_model
        ]
        dense = _rank_dense(query_vector, dense_candidates, threshold)
        dense_objects = [chunk for _, chunk in dense[:max(top_k * 4, 20)]]

        lexical_objects = []
        if query_text and query_text.strip():
            lexical_ranked = []
            active_document_ids = {chunk.document_id for chunk in candidates}
            for chunk in candidates:
                document = chunk.document
                score = _lexical_score(query_text, [
                    document.title, document.question, document.answer,
                    document.content, " ".join(document.tags or []), chunk.content,
                ])
                if score > 0:
                    lexical_ranked.append((score, chunk))

            # A published document may not have chunks yet (for example, its
            # first embedding attempt failed). Search its current text directly
            # rather than making the entire knowledge record invisible.
            fallback_documents = (
                MusicKnowledgeDocument.objects.filter(
                    status=MusicKnowledgeDocument.Status.PUBLISHED
                )
                .exclude(pk__in=active_document_ids)
                .order_by("pk")[:candidate_limit]
            )
            for document in fallback_documents:
                document_text = document.get_rag_text()
                score = _lexical_score(query_text, [
                    document.title,
                    document.question,
                    document.answer,
                    document.content,
                    " ".join(document.tags or []),
                    document_text,
                ])
                if score > 0:
                    lexical_ranked.append((
                        score,
                        SimpleNamespace(
                            pk=f"document:{document.pk}",
                            document=document,
                            content=document_text,
                        ),
                    ))

            lexical_ranked.sort(key=lambda pair: pair[0], reverse=True)
            lexical_objects = [chunk for _, chunk in lexical_ranked[:max(top_k * 4, 20)]]

        fused = reciprocal_rank_fusion(
            [dense_objects, lexical_objects],
            k=getattr(settings, "MUSIC_MEMORY_RRF_K", 60),
        ) if lexical_objects else dense[:]
        results = []
        seen = set()
        for retrieval_score, chunk in fused:
            if chunk.pk in seen:
                continue
            seen.add(chunk.pk)
            results.append((retrieval_score, chunk))
            if len(results) >= top_k:
                break
        cls._bump_chunk_access([chunk.pk for _, chunk in results])
        return results
