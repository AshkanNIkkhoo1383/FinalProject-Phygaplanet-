from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from shared.conversation_intents import classify_smalltalk, smalltalk_reply

from music.models import Artist, Genre, Song
from music.models_extra import MusicInteraction
from ..models import (
    MusicSongMemory, MusicKnowledgeDocument, MusicKnowledgeChunk,
    MusicHumanHandoffRequest,
)
from .dj_austin import DJAustinRAG
from .embeddings import EmbeddingService
from .exceptions import EmbeddingServiceError
from .recommendation import MusicRecommendationService
from .memory_manager import MusicMemoryManager
from .song_cards import serialize_song_cards

from .document_builder import normalize_text, text_hash
from .indexing import MusicIndexingService
from .mood_parser import MoodContextParser
from .retriever import (
    cosine_similarity, reciprocal_rank_fusion, _lexical_score, MusicRetriever,
)
from .scope_guard import MusicScopeGuard


@dataclass
class _Item:
    pk: int
    label: str


class MusicServiceUtilityTests(SimpleTestCase):
    def test_persian_text_normalization(self):
        self.assertEqual(normalize_text("ي  ك\u200cسلام  "), "ی ک سلام")

    def test_hash_is_stable_after_whitespace_normalization(self):
        self.assertEqual(text_hash("a   b"), text_hash("a b"))

    def test_cosine_similarity_normalized_vectors(self):
        self.assertAlmostEqual(cosine_similarity([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)

    def test_cosine_similarity_rejects_bad_vectors(self):
        self.assertEqual(cosine_similarity([1, 2], [1]), 0.0)
        self.assertEqual(cosine_similarity([float("nan")], [1]), 0.0)
        self.assertEqual(cosine_similarity([0, 0], [1, 0]), 0.0)

    def test_rrf_combines_ranked_lists_and_deduplicates(self):
        first = _Item(1, "one")
        second = _Item(2, "two")
        third = _Item(3, "three")
        fused = reciprocal_rank_fusion([[first, second], [second, third]])
        self.assertEqual([item.pk for _, item in fused], [2, 1, 3])

    def test_lexical_score_prefers_exact_phrase(self):
        exact = _lexical_score("pink floyd", ["Pink Floyd - The Wall"])
        partial = _lexical_score("pink floyd", ["Pink artist, Floyd era"])
        self.assertGreater(exact, partial)

    def test_lexical_score_does_not_match_inside_another_word(self):
        self.assertEqual(_lexical_score("art", ["artist biography"]), 0.0)

    def test_split_text_validates_overlap(self):
        with self.assertRaises(ValueError):
            MusicIndexingService.split_text("some text", chunk_size=100, overlap=100)
        self.assertTrue(MusicIndexingService.split_text("one two three", chunk_size=7, overlap=2))

    def test_mood_parser_detects_mood_and_activity(self):
        parsed = MoodContextParser.parse("برای ورزش یه موسیقی پرانرژی می‌خوام")
        self.assertEqual(parsed["mood"], "energetic")
        self.assertEqual(parsed["activity"], "workout")

    def test_common_happy_mood_and_walking_activity(self):
        parsed = MoodContextParser.parse("یه موسیقی شاد برای پیاده‌روی می‌خوام")
        self.assertEqual(parsed["mood"], "energetic")
        self.assertEqual(parsed["activity"], "workout")

    def test_mood_parser_does_not_assign_negated_mood(self):
        parsed = MoodContextParser.parse("موسیقی غمگین نمی‌خوام")
        self.assertIsNone(parsed["mood"])

    def test_mood_parser_does_not_assign_negated_activity(self):
        parsed = MoodContextParser.parse("برای ورزش موسیقی نمی‌خوام")
        self.assertIsNone(parsed["activity"])

    def test_generic_night_does_not_become_commute(self):
        parsed = MoodContextParser.parse("امشب بیرون می‌روم")
        self.assertIsNone(parsed["activity"])

    def test_scope_guard_accepts_music_description(self):
        result = MusicScopeGuard.classify("یه آهنگ با پیانو و ویولن معرفی کن")
        self.assertEqual(result["decision"], "in_scope")

    def test_scope_guard_accepts_standalone_instrument_keyword(self):
        result = MusicScopeGuard.classify("یه قطعه با ساز سنتور معرفی کن")
        self.assertEqual(result["decision"], "in_scope")

    def test_scope_guard_routes_copyright_to_human(self):
        result = MusicScopeGuard.classify("درباره حق نشر این آهنگ سؤال دارم")
        self.assertEqual(result["decision"], "needs_human")
        self.assertTrue(result["reason_code"])

    def test_scope_guard_rejects_unrelated_question(self):
        result = MusicScopeGuard.classify("چطور یک سرور DNS بسازم؟")
        self.assertEqual(result["decision"], "out_of_scope")



class MusicMemoryDatabaseTestMixin:
    def create_song(self, title, genre_name="Rock"):
        artist, _ = Artist.objects.get_or_create(name="Memory Test Artist")
        genre, _ = Genre.objects.get_or_create(name=genre_name)
        song = Song.objects.create(
            title=title,
            audio_file="music/audio/memory-test.mp3",
            status=Song.Status.PUBLISHED,
        )
        song.artists.add(artist)
        song.genres.add(genre)
        return song


class MusicKnowledgeManagerFailureTests(TestCase):
    def test_one_failed_document_does_not_stop_later_documents(self):
        first = MusicKnowledgeDocument.objects.create(
            title="First guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="First guide content.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )
        second = MusicKnowledgeDocument.objects.create(
            title="Second guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="Second guide content.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )

        with patch.object(
            MusicIndexingService,
            "index_knowledge_document",
            side_effect=[RuntimeError("temporary embedding failure"), []],
        ) as index_document:
            results = MusicMemoryManager.index_published_knowledge()

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["document_id"], first.pk)
        self.assertTrue(results[0]["failed"])
        self.assertIn("temporary embedding failure", results[0]["error"])
        self.assertEqual(results[1]["document_id"], second.pk)
        self.assertFalse(results[1]["failed"])
        self.assertEqual(index_document.call_count, 2)


class MusicKnowledgeDocumentFreshnessTests(TestCase):
    def test_editing_published_document_disables_stale_chunks(self):
        document = MusicKnowledgeDocument.objects.create(
            title="Old ambient guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="Old text about ambient music.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )
        old_chunk = MusicKnowledgeChunk.objects.create(
            document=document,
            chunk_index=0,
            content="Old text about ambient music.",
            embedding=[0.1, 0.2, 0.3],
            embedding_model=EmbeddingService.model_name(),
            is_embedded=True,
        )

        document.title = "Updated electronic guide"
        document.content = "New text about electronic soundscapes."
        document.save(update_fields=["title", "content", "updated_at"])

        old_chunk.refresh_from_db()
        self.assertFalse(old_chunk.is_embedded)

        results = MusicRetriever.search_knowledge(
            [], top_k=5, query_text="electronic soundscapes"
        )
        self.assertTrue(results)
        self.assertEqual(results[0][1].document.pk, document.pk)
        self.assertIn("electronic soundscapes", results[0][1].content.lower())


class MusicKnowledgeReindexFallbackTests(TestCase):
    def test_unchanged_chunks_remain_available_for_lexical_search_if_reembedding_fails(self):
        document = MusicKnowledgeDocument.objects.create(
            title="Ambient electronic music guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="Ambient electronic music uses atmosphere and texture.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )
        parts = MusicIndexingService.split_text(document.get_rag_text())
        old_chunks = [
            MusicKnowledgeChunk(
                document=document,
                chunk_index=index,
                content=part,
                embedding=[0.1, 0.2, 0.3],
                embedding_model=f"{EmbeddingService.model_name()}-previous",
                is_embedded=True,
            )
            for index, part in enumerate(parts)
        ]
        MusicKnowledgeChunk.objects.bulk_create(old_chunks)

        with patch.object(
            EmbeddingService,
            "encode_documents",
            side_effect=EmbeddingServiceError("embedding service unavailable"),
        ):
            with self.assertRaises(EmbeddingServiceError):
                MusicIndexingService.index_knowledge_document(document)

        self.assertTrue(
            MusicKnowledgeChunk.objects.filter(
                document=document,
                is_embedded=True,
            ).exists()
        )
        results = MusicRetriever.search_knowledge(
            [], top_k=5, query_text="ambient electronic music"
        )
        self.assertTrue(results)


class MusicSongIndexBatchFailureTests(MusicMemoryDatabaseTestMixin, TestCase):
    def test_failed_song_batch_does_not_stop_later_batches(self):
        failed_song = self.create_song("Song With Temporary Embedding Failure")
        successful_song = self.create_song("Song Indexed After Failure")

        with patch.object(
            EmbeddingService,
            "encode_documents",
            side_effect=[
                EmbeddingServiceError("temporary model failure"),
                [[0.1, 0.2, 0.3]],
            ],
        ):
            result = MusicIndexingService.index_published_songs(batch_size=1)

        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["indexed"], 1)
        self.assertEqual(result["failed_song_ids"], [failed_song.pk])
        failed_memory = MusicSongMemory.objects.get(song=failed_song)
        successful_memory = MusicSongMemory.objects.get(song=successful_song)
        self.assertEqual(
            failed_memory.index_status, MusicSongMemory.IndexStatus.FAILED
        )
        self.assertIn(failed_song.title, failed_memory.searchable_text)
        self.assertEqual(
            successful_memory.index_status, MusicSongMemory.IndexStatus.READY
        )
        fallback_hits = MusicRetriever.search_songs(
            [], top_k=5, query_text="Song With Temporary Embedding Failure"
        )
        self.assertIn(
            failed_song.pk,
            [memory.song_id for _score, memory in fallback_hits],
        )


class MusicRetrieverFallbackTests(MusicMemoryDatabaseTestMixin, TestCase):
    def test_published_knowledge_without_chunks_is_lexically_searchable(self):
        document = MusicKnowledgeDocument.objects.create(
            title="Ambient electronic music guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="Ambient electronic music uses atmosphere and texture.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )

        results = MusicRetriever.search_knowledge(
            [], top_k=5, query_text="ambient electronic music"
        )

        self.assertTrue(results)
        self.assertEqual(results[0][1].document.pk, document.pk)
        self.assertIn("Ambient electronic music", results[0][1].content)

    def test_song_lexical_search_works_when_embedding_model_is_different(self):
        song = self.create_song("Pink Floyd - The Wall")
        MusicSongMemory.objects.create(
            song=song,
            searchable_text="Title: Pink Floyd - The Wall",
            keywords=["Pink Floyd", "The Wall"],
            embedding=[0.1, 0.2, 0.3],
            embedding_model=f"{EmbeddingService.model_name()}-previous",
            index_status=MusicSongMemory.IndexStatus.READY,
        )

        results = MusicRetriever.search_songs([], top_k=5, query_text="Pink Floyd")

        self.assertEqual([memory.song_id for _score, memory in results], [song.pk])

    def test_knowledge_lexical_search_works_when_embedding_model_is_different(self):
        document = MusicKnowledgeDocument.objects.create(
            title="Ambient electronic music guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="Ambient electronic music uses atmosphere and texture.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
        )
        chunk = MusicKnowledgeChunk.objects.create(
            document=document,
            chunk_index=0,
            content="Ambient electronic music uses atmosphere and texture.",
            embedding=[0.1, 0.2, 0.3],
            embedding_model=f"{EmbeddingService.model_name()}-previous",
            is_embedded=True,
        )

        results = MusicRetriever.search_knowledge(
            [], top_k=5, query_text="ambient electronic music"
        )

        self.assertEqual([item.pk for _score, item in results], [chunk.pk])


class MusicGuestPersonalizationTests(MusicMemoryDatabaseTestMixin, TestCase):
    def test_guest_listening_history_personalizes_recommendations_by_session(self):
        seed = self.create_song("Guest Rock Seed", genre_name="Rock")
        rock_candidate = self.create_song("Guest Rock Candidate", genre_name="Rock")
        jazz_candidate = self.create_song("Guest Jazz Candidate", genre_name="Jazz")
        MusicInteraction.objects.create(
            user=None,
            song=seed,
            event=MusicInteraction.Event.PLAY,
            session_key="guest-session-a",
            listened_seconds=90,
        )

        self.assertTrue(
            MusicRecommendationService.has_personalization_signal(
                user=None, session_key="guest-session-a"
            )
        )
        self.assertFalse(
            MusicRecommendationService.has_personalization_signal(
                user=None, session_key="guest-session-b"
            )
        )

        results = MusicRecommendationService.recommend(
            user=None,
            session_key="guest-session-a",
            limit=3,
            exclude_ids=[seed.pk],
        )

        self.assertGreaterEqual(len(results), 2)
        self.assertEqual(results[0]["song"].pk, rock_candidate.pk)
        self.assertNotEqual(results[0]["song"].pk, jazz_candidate.pk)
        self.assertEqual(results[0]["match_score"], 100)




class MusicDraftStaffPreviewTests(MusicMemoryDatabaseTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.staff_user = get_user_model().objects.create_user(
            username="music-memory-staff-preview",
            email="music-memory-staff-preview@example.test",
            password="safe-test-password-987",
            is_staff=True,
        )
        self.draft_song = self.create_song("Staff Preview Draft Song")
        self.draft_song.status = Song.Status.DRAFT
        self.draft_song.save(update_fields=["status", "updated_at"])
        self.memory = MusicSongMemory.objects.create(
            song=self.draft_song,
            searchable_text="Staff Preview Draft Song ambient piano",
            keywords=["ambient", "piano"],
            embedding=[0.1, 0.2, 0.3],
            embedding_model=EmbeddingService.model_name(),
            index_status=MusicSongMemory.IndexStatus.READY,
        )

    def test_public_retrieval_excludes_drafts_but_staff_preview_can_retrieve_them(self):
        public_hits = MusicRetriever.search_songs(
            [0.1, 0.2, 0.3],
            query_text="Staff Preview Draft Song",
        )
        staff_hits = MusicRetriever.search_draft_songs_for_admin(
            [0.1, 0.2, 0.3],
            query_text="Staff Preview Draft Song",
        )

        self.assertEqual(public_hits, [])
        self.assertEqual(
            [memory.song_id for _score, memory in staff_hits],
            [self.draft_song.pk],
        )

    def test_song_cards_include_drafts_only_when_explicitly_enabled(self):
        self.assertEqual(
            serialize_song_cards([self.draft_song.pk]),
            [],
        )
        cards = serialize_song_cards(
            [self.draft_song.pk],
            include_drafts=True,
        )
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["status"], Song.Status.DRAFT)

    def test_dj_austin_uses_draft_memory_for_staff_preview_only(self):
        with (
            patch("music_memory.services.dj_austin.MusicScopeGuard.classify",
                  return_value={"decision": "in_scope", "reason": "test"}),
            patch("music_memory.services.dj_austin.EmbeddingService.encode_query",
                  return_value=[0.1, 0.2, 0.3]),
            patch("music_memory.services.dj_austin.MusicLLMClient.chat",
                  return_value="این آهنگ در کاتالوگ پیش‌نمایش کارکنان پیدا شد."),
        ):
            staff_result = DJAustinRAG.answer(
                query="این آهنگ را در کاتالوگ پیدا کن",
                user=self.staff_user,
                history=[],
                session_key="staff-preview-session",
            )
            guest_result = DJAustinRAG.answer(
                query="این آهنگ را در کاتالوگ پیدا کن",
                user=None,
                history=[],
                session_key="guest-preview-session",
            )

        self.assertIn(self.draft_song.pk, staff_result["song_ids"])
        self.assertEqual(guest_result["song_ids"], [])
        self.assertEqual(guest_result["status"], "no_results")


class DJAustinFallbackTests(MusicMemoryDatabaseTestMixin, TestCase):
    def test_lexical_retrieval_continues_when_query_embedding_fails(self):
        song = self.create_song("Pink Floyd - The Wall")
        MusicSongMemory.objects.create(
            song=song,
            searchable_text="Title: Pink Floyd - The Wall",
            keywords=["Pink Floyd", "The Wall"],
            embedding=[0.1, 0.2, 0.3],
            embedding_model=EmbeddingService.model_name(),
            index_status=MusicSongMemory.IndexStatus.READY,
        )

        with (
            patch.object(
                EmbeddingService,
                "encode_query",
                side_effect=EmbeddingServiceError("embedding service unavailable"),
            ),
            patch("music_memory.services.dj_austin.MusicLLMClient.chat",
                  return_value="این آهنگ در فهرست موسیقی پیدا شد."),
        ):
            result = DJAustinRAG.answer(
                query="یه آهنگ از Pink Floyd معرفی کن",
                user=None,
                history=[],
                session_key="guest-fallback-session",
            )

        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["retrieval_mode"], "lexical_fallback")
        self.assertIn(song.pk, result["song_ids"])




class DJGuestPersonalizationIntegrationTests(MusicMemoryDatabaseTestMixin, TestCase):
    def test_dj_austin_uses_guest_listening_history_without_profile_or_mood(self):
        seed = self.create_song("Guest History Seed", genre_name="Rock")
        matching = self.create_song("Guest History Match", genre_name="Rock")
        self.create_song("Guest History Mismatch", genre_name="Jazz")
        session_key = "dj-guest-history-session"
        MusicInteraction.objects.create(
            user=None,
            song=seed,
            event=MusicInteraction.Event.PLAY,
            session_key=session_key,
            listened_seconds=90,
        )

        with (
            patch.object(EmbeddingService, "encode_query", return_value=[0.1, 0.2]),
            patch.object(MusicRetriever, "search_songs", return_value=[]),
            patch.object(MusicRetriever, "search_knowledge", return_value=[]),
            patch("music_memory.services.dj_austin.MusicLLMClient.chat",
                  return_value="چند آهنگ متناسب با سابقه شنیدنت پیدا کردم."),
        ):
            result = DJAustinRAG.answer(
                query="یه آهنگ پیشنهاد بده",
                user=None,
                history=[],
                session_key=session_key,
            )

        self.assertEqual(result["status"], "ok")
        self.assertIn(matching.pk, result["song_ids"])
        matching_result = next(
            item for item in result["recommendations"]
            if item["song_id"] == matching.pk
        )
        self.assertEqual(matching_result["match_score"], 100)



class DJAustinHandoffIntegrationTests(TestCase):
    def test_copyright_question_creates_a_rights_handoff_without_calling_llm(self):
        with patch("music_memory.services.dj_austin.MusicLLMClient.chat") as llm_chat:
            result = DJAustinRAG.answer(
                query="درباره حق نشر این آهنگ سؤال دارم",
                user=None,
                history=[],
                session_key="copyright-handoff-session",
            )

        self.assertEqual(result["status"], "human_handoff")
        self.assertTrue(result["handoff_id"])
        handoff = MusicHumanHandoffRequest.objects.get(
            reference_id=result["handoff_id"]
        )
        self.assertEqual(handoff.reason, MusicHumanHandoffRequest.Reason.RIGHTS)
        self.assertEqual(handoff.status, MusicHumanHandoffRequest.Status.PENDING)
        self.assertEqual(handoff.session_key, "copyright-handoff-session")
        llm_chat.assert_not_called()


class DJAustinSmalltalkRegressionTests(SimpleTestCase):
    def test_greeting_and_wellbeing_are_answered_before_scope_guard(self):
        with (
            patch("music_memory.services.dj_austin.MusicScopeGuard.classify") as classify,
            patch("music_memory.services.dj_austin.MusicLLMClient.chat") as llm_chat,
            patch("music_memory.services.dj_austin.EmbeddingService.encode_query") as embed,
        ):
            result = DJAustinRAG.answer(
                query="سلام آستین، خوبی؟",
                user=None,
                history=[],
                session_key="greeting-session",
            )

        self.assertEqual(result["status"], "ok")
        self.assertIn("سلام", result["answer"])
        classify.assert_not_called()
        llm_chat.assert_not_called()
        embed.assert_not_called()

    def test_greeting_prefix_does_not_hide_a_music_request(self):
        self.assertIsNone(classify_smalltalk("سلام، یه آهنگ آروم معرفی کن"))
        self.assertEqual(
            MusicScopeGuard.classify("سلام، یه آهنگ آروم معرفی کن")["decision"],
            "in_scope",
        )

    def test_everyday_music_request_phrase_is_in_scope(self):
        self.assertEqual(
            MusicScopeGuard.classify("چی گوش کنم؟")["decision"],
            "in_scope",
        )

    def test_persian_replies_are_selected_for_persian_greeting(self):
        intent = classify_smalltalk("سلام آستین، خوبی؟")
        self.assertEqual(intent, "wellbeing")
        self.assertIn("سلام", smalltalk_reply(intent, "dj_austin", "سلام آستین، خوبی؟"))

    def test_english_greeting_receives_english_reply(self):
        intent = classify_smalltalk("Hi Austin, how are you?")
        self.assertEqual(intent, "wellbeing")
        reply = smalltalk_reply(intent, "dj_austin", "Hi Austin, how are you?")
        self.assertIn("I'm great", reply)
        self.assertNotIn("سلام", reply)

    def test_smalltalk_does_not_consume_a_merch_or_music_request(self):
        self.assertIsNone(classify_smalltalk("سلام، یه آهنگ آروم معرفی کن"))
        self.assertIsNone(classify_smalltalk("سلام، یه ماگ آبی می‌خوام"))




class DJAustinResponseLanguageTests(SimpleTestCase):
    def _system_prompt_for(self, query):
        document = SimpleNamespace(
            title="راهنمای موسیقی",
            knowledge_type="guide",
            source="test",
        )
        chunk = SimpleNamespace(document=document, content="راهنمای آزمایشی برای پیشنهاد موسیقی.")
        with (
            patch("music_memory.services.dj_austin.MusicScopeGuard.classify",
                  return_value={"decision": "in_scope", "reason": "test"}),
            patch("music_memory.services.dj_austin.EmbeddingService.encode_query",
                  return_value=[0.1, 0.2]),
            patch("music_memory.services.dj_austin.MusicRetriever.search_songs",
                  return_value=[]),
            patch("music_memory.services.dj_austin.MusicRetriever.search_knowledge",
                  return_value=[(0.9, chunk)]),
            patch.object(DJAustinRAG, "_profile_has_signal", return_value=False),
            patch("music_memory.services.dj_austin.MusicRecommendationService.has_personalization_signal",
                  return_value=False),
            patch("music_memory.services.dj_austin.MusicRecommendationService.recommend",
                  return_value=[]),
            patch("music_memory.services.dj_austin.MusicLLMClient.chat",
                  return_value="پاسخ آزمایشی") as llm_chat,
        ):
            result = DJAustinRAG.answer(
                query=query,
                user=None,
                history=[],
                session_key="language-test-session",
            )

        self.assertEqual(result["status"], "ok")
        messages = llm_chat.call_args.args[0]
        return messages[0]["content"]

    def test_persian_message_forces_persian_natural_language_response(self):
        system_prompt = self._system_prompt_for("یک آهنگ جاز آرام معرفی کن")
        self.assertIn("الزام قطعی زبان پاسخ", system_prompt)
        self.assertIn("فقط به فارسی روان", system_prompt)
        self.assertIn("مجوز پاسخ انگلیسی نیست", system_prompt)

    def test_english_message_keeps_english_response_language(self):
        system_prompt = self._system_prompt_for("Recommend a calm jazz song")
        self.assertIn("Mandatory response language: English", system_prompt)
