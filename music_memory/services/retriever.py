import math
from django.conf import settings
from django.db.models import F
from django.utils import timezone

from ..models import MusicSongMemory, MusicKnowledgeChunk, MusicKnowledgeDocument


def cosine_similarity(left, right):
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(a) ** 2 for a in left))
    right_norm = math.sqrt(sum(float(b) ** 2 for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


class MusicRetriever:
    """Small-catalog cosine retriever over JSON embeddings.

    For a large catalogue, replace this implementation with pgvector or a
    dedicated vector database while keeping the public search methods.
    """

    @staticmethod
    def search_songs(query_vector, top_k=8, min_score=None, filters=None):
        threshold = min_score
        if threshold is None:
            threshold = float(getattr(settings, "MUSIC_MEMORY_MIN_SIMILARITY", 0.20))
        queryset = MusicSongMemory.objects.filter(
            index_status=MusicSongMemory.IndexStatus.READY,
            song__status="published",
        ).select_related("song", "song__album").prefetch_related("song__artists", "song__genres")
        filters = filters or {}
        genre = filters.get("genre")
        if genre:
            queryset = queryset.filter(song__genres__name__iexact=genre).distinct()
        language = filters.get("language")
        if language:
            queryset = queryset.filter(song__language_code__iexact=language)

        ranked = []
        for memory in queryset:
            score = cosine_similarity(query_vector, memory.embedding)
            if score >= threshold:
                ranked.append((score, memory))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        now = timezone.now()
        for _, memory in ranked[:top_k]:
            MusicSongMemory.objects.filter(pk=memory.pk).update(
                access_count=F("access_count") + 1,
                last_accessed_at=now,
            )
        return ranked[:top_k]

    @staticmethod
    def search_knowledge(query_vector, top_k=5, min_score=0.18):
        queryset = MusicKnowledgeChunk.objects.filter(
            is_embedded=True,
            document__status=MusicKnowledgeDocument.Status.PUBLISHED,
        ).select_related("document")
        ranked = []
        for chunk in queryset:
            score = cosine_similarity(query_vector, chunk.embedding)
            if score >= min_score:
                ranked.append((score, chunk))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        now = timezone.now()
        for _, chunk in ranked[:top_k]:
            MusicKnowledgeChunk.objects.filter(pk=chunk.pk).update(
                access_count=F("access_count") + 1,
                last_accessed_at=now,
            )
        return ranked[:top_k]
