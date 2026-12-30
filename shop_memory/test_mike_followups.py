from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from shop.models import Category, Product
from shop_memory.models import ProductMemory
from shop_memory.rag.mike import MikeRAG
from shop_memory.services.scope_guard import ShopScopeGuard
from shop_memory.views import _safe_history


class MikeProductFollowupScopeTests(SimpleTestCase):
    def setUp(self):
        self.history = [
            {
                "role": "assistant",
                "content": "این آلبوم را پیشنهاد می‌کنم.",
                "product_ids": [42],
            }
        ]

    def test_artist_biography_followup_is_in_scope_with_previous_product_context(self):
        query = "بیوگرافی خواننده‌اش رو هم بگو"
        self.assertTrue(ShopScopeGuard.is_product_followup(query, self.history))
        self.assertEqual(
            ShopScopeGuard.classify(query, history=self.history)["decision"],
            "in_scope",
        )

    def test_release_year_followup_is_in_scope_with_previous_product_context(self):
        self.assertTrue(
            ShopScopeGuard.is_product_followup("این آلبوم چه سالی منتشر شده؟", self.history)
        )

    def test_colloquial_release_date_followup_is_in_scope_without_classifier_llm(self):
        query = "این آلبوم توی چه تاریخی منتشر شده؟"
        self.assertTrue(ShopScopeGuard.is_product_followup(query, self.history))
        with patch("shop_memory.services.scope_guard.LLMClient.chat") as llm_chat:
            result = ShopScopeGuard.classify(query, history=self.history)
        self.assertEqual(result["decision"], "in_scope")
        llm_chat.assert_not_called()

    def test_artist_biography_without_previous_product_is_not_product_followup(self):
        self.assertFalse(
            ShopScopeGuard.is_product_followup("بیوگرافی خواننده را بگو", [])
        )

    def test_new_physical_album_recommendation_is_shop_intent(self):
        self.assertTrue(ShopScopeGuard._is_obvious_shop_request("یک آلبوم جدید معرفی کن"))

    def test_general_rock_album_discovery_stays_distinct_from_shop_intent(self):
        self.assertFalse(ShopScopeGuard._is_obvious_shop_request("بهترین آلبوم راک کدام است؟"))

    def test_unrelated_question_is_not_allowed_by_product_context_alone(self):
        with patch(
            "shop_memory.services.scope_guard.LLMClient.chat",
            return_value='{"decision":"out_of_scope","reason":"Unrelated question"}',
        ) as llm_chat:
            result = ShopScopeGuard.classify("یک جوک تعریف کن", history=self.history)
        self.assertEqual(result["decision"], "out_of_scope")
        llm_chat.assert_called_once()

    def test_product_reference_without_a_product_question_does_not_bypass_scope(self):
        with patch(
            "shop_memory.services.scope_guard.LLMClient.chat",
            return_value='{"decision":"out_of_scope","reason":"Programming request"}',
        ) as llm_chat:
            result = ShopScopeGuard.classify(
                "این آلبوم را ببین و یک برنامه پایتون بنویس",
                history=self.history,
            )
        self.assertEqual(result["decision"], "out_of_scope")
        llm_chat.assert_called_once()

    def test_scope_guard_does_not_need_llm_for_product_followup(self):
        with patch("shop_memory.services.scope_guard.LLMClient.chat") as llm_chat:
            result = ShopScopeGuard.classify("خواننده‌اش کیه؟", history=self.history)
        self.assertEqual(result["decision"], "in_scope")
        llm_chat.assert_not_called()

    def test_safe_history_preserves_only_valid_assistant_product_ids(self):
        history = _safe_history([
            {"role": "assistant", "content": "آلبوم را ببین.", "product_ids": [42, "43", -1, True, 42]},
            {"role": "user", "content": "خواننده‌اش کیه؟", "product_ids": [42]},
        ])
        self.assertEqual(history[0]["product_ids"], [42])
        self.assertNotIn("product_ids", history[1])


class MikeProductFollowupRAGTests(TestCase):
    def setUp(self):
        category = Category.objects.create(name="Follow-up Test Music")
        self.product = Product.objects.create(
            name="آلبوم فیزیکی آزمون",
            category=category,
            product_type="album",
            status="published",
            price=Decimal("250000"),
            currency_code="IRR",
            artist_name="Artist Example",
            album_name="Example Album",
            release_year=1998,
            short_description="نسخه فیزیکی آزمایشی آلبوم",
            description="توضیحات ثبت‌شده برای آلبوم آزمایشی.",
        )
        ProductMemory.objects.create(
            product=self.product,
            searchable_text="آلبوم فیزیکی آزمون Artist Example Example Album",
            summary="خلاصه ثبت‌شده آلبوم آزمایشی.",
            index_status=ProductMemory.IndexStatus.READY,
        )

    def test_followup_reuses_previous_product_and_searches_artist_knowledge(self):
        query = "بیوگرافی خواننده‌اش رو هم بگو"
        history = [{
            "role": "assistant",
            "content": "آلبوم فیزیکی آزمون را پیشنهاد می‌کنم.",
            "product_ids": [self.product.pk],
        }]
        answer = f"برای «{self.product.name}»، هنرمند ثبت‌شده Artist Example است."

        knowledge_chunk = SimpleNamespace(
            document_id=77,
            document=SimpleNamespace(
                title="Artist Example Biography",
                question="",
                answer="",
                content="",
                knowledge_type="guide",
                source="Curated test source",
            ),
            content="Published biography notes for Artist Example.",
        )
        with (
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[0.1, 0.2]),
            patch("shop_memory.rag.mike.ShopRetriever.search_products") as product_search,
            patch("shop_memory.rag.mike.ShopRetriever.search_knowledge", return_value=[knowledge_chunk]) as knowledge_search,
            patch("shop_memory.rag.mike.LLMClient.chat", return_value=answer) as llm_chat,
        ):
            result = MikeRAG.answer(query, history=history, session_key="followup-test")

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["product_ids"], [self.product.pk])
        product_search.assert_not_called()
        self.assertIn("Artist Example", knowledge_search.call_args.kwargs["query_text"])
        prompt = llm_chat.call_args.args[0][-1]["content"]
        self.assertIn('"release_year": 1998', prompt)
        self.assertIn('"artist": "Artist Example"', prompt)
        self.assertIn("conversation_product_context", prompt)
        self.assertIn("Published biography notes", prompt)

    def test_unrelated_knowledge_is_not_used_as_artist_biography(self):
        history = [{
            "role": "assistant",
            "content": f"{self.product.name} را ببین.",
            "product_ids": [self.product.pk],
        }]
        unrelated_chunk = SimpleNamespace(
            document_id=78,
            document=SimpleNamespace(
                title="General music guide",
                question="",
                answer="",
                content="",
                knowledge_type="guide",
                source="Test source",
            ),
            content="This is unrelated content about music merchandise.",
        )
        with (
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[0.1, 0.2]),
            patch("shop_memory.rag.mike.ShopRetriever.search_knowledge", return_value=[unrelated_chunk]),
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("بیوگرافی خواننده‌اش را بگو", history=history)
        self.assertIn("بیوگرافی تأییدشده", result["answer"])
        llm_chat.assert_not_called()

    def test_release_year_followup_uses_structured_product_field_without_llm(self):
        history = [{
            "role": "assistant",
            "content": f"{self.product.name} را ببین.",
            "product_ids": [self.product.pk],
        }]
        with (
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[0.1, 0.2]),
            patch("shop_memory.rag.mike.ShopRetriever.search_knowledge", return_value=[]),
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("این آلبوم چه سالی منتشر شده؟", history=history)
        self.assertEqual(result["status"], "answered")
        self.assertIn("1998", result["answer"])
        self.assertEqual(result["product_ids"], [self.product.pk])
        llm_chat.assert_not_called()

    def test_artist_biography_without_published_knowledge_is_not_invented(self):
        history = [{
            "role": "assistant",
            "content": f"{self.product.name} را ببین.",
            "product_ids": [self.product.pk],
        }]
        with (
            patch("shop_memory.services.scope_guard.LLMClient.chat") as unused_classifier,
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[0.1, 0.2]),
            patch("shop_memory.rag.mike.ShopRetriever.search_knowledge", return_value=[]),
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("بیوگرافی خواننده‌اش رو بگو", history=history)
        self.assertEqual(result["status"], "answered")
        self.assertIn("Artist Example", result["answer"])
        self.assertIn("بیوگرافی تأییدشده", result["answer"])
        self.assertEqual(result["product_ids"], [self.product.pk])
        llm_chat.assert_not_called()

    def test_exact_release_date_followup_reports_year_without_inventing_day_or_month(self):
        history = [{
            "role": "assistant",
            "content": f"{self.product.name} را پیشنهاد می‌کنم.",
            "product_ids": [self.product.pk],
        }]
        with (
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[0.1, 0.2]),
            patch("shop_memory.rag.mike.ShopRetriever.search_knowledge", return_value=[]),
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer(
                "این آلبوم توی چه تاریخی منتشر شده؟",
                history=history,
            )
        self.assertEqual(result["status"], "answered")
        self.assertIn("1998", result["answer"])
        self.assertIn("روز و ماه", result["answer"])
        self.assertEqual(result["product_ids"], [self.product.pk])
        llm_chat.assert_not_called()
