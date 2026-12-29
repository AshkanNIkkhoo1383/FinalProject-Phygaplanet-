import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.core.management.base import CommandError
from django.test import RequestFactory, SimpleTestCase, TestCase

from shop_memory.management.commands.index_shop_memory import Command as IndexCommand
from shop_memory.manager import ShopMemoryManager
from shop_memory.rag.mike import MikeRAG
from shop_memory.rag.retriever import ShopRetriever
from shop_memory.services.llm_client import LLMClient, LLMClientError
from shop_memory.services.scope_guard import ShopScopeGuard
from shop_memory.views import VALID_STATUSES, send_message


class _FakeSession(dict):
    session_key = "test-session-key"
    modified = False


class MikeNoResultsViewTests(SimpleTestCase):
    def test_no_results_is_returned_as_a_normal_status(self):
        request = RequestFactory().post(
            "/mike/message/",
            data=json.dumps({"message": "پوستر گروه راک دارید؟"}),
            content_type="application/json",
        )
        request.user = AnonymousUser()
        request.session = _FakeSession()

        with patch(
            "shop_memory.views.MikeRAG.answer",
            return_value={
                "status": "no_results",
                "answer": "محصول مرتبطی پیدا نشد.",
                "product_ids": [],
                "retrieved_product_count": 0,
            },
        ):
            response = send_message(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "no_results")
        self.assertIn("no_results", VALID_STATUSES)
        self.assertEqual(response.json()["products"], [])


class ShopScopeGuardRegressionTests(SimpleTestCase):
    def test_mug_with_requested_color_and_want_phrase_is_obvious_shop_intent(self):
        self.assertTrue(
            ShopScopeGuard._is_obvious_shop_request("یه ماگ آبی می‌خوام")
        )

    def test_product_color_question_without_buy_word_is_still_shop_intent(self):
        self.assertTrue(
            ShopScopeGuard._is_obvious_shop_request("ماگ رنگ آبی")
        )
        self.assertTrue(
            ShopScopeGuard._is_obvious_shop_request("ماگ آبی هست؟")
        )

    def test_clear_merchandise_purchase_is_fast_pathed_to_shop(self):
        self.assertTrue(
            ShopScopeGuard._is_obvious_shop_request("قیمت ماگ گروه راک چنده؟")
        )

    def test_music_discovery_album_question_is_not_fast_pathed_to_shop(self):
        self.assertFalse(
            ShopScopeGuard._is_obvious_shop_request("بهترین آلبوم راک کدام است؟")
        )

    def test_music_streaming_availability_is_not_a_shop_intent(self):
        self.assertFalse(
            ShopScopeGuard._is_obvious_shop_request(
                "بهترین آلبوم موجود در Spotify برای گوش دادن کدام است؟"
            )
        )

    def test_generic_product_without_shopping_intent_is_not_fast_pathed(self):
        self.assertFalse(
            ShopScopeGuard._is_obvious_shop_request("این محصول چه کاربردی دارد؟")
        )


class ProductFilterRegressionTests(SimpleTestCase):
    def test_in_stock_false_filters_out_of_stock_and_disallows_backorder(self):
        queryset = Mock()
        queryset.filter.return_value = queryset

        result = ShopRetriever._apply_product_filters(
            queryset,
            {"in_stock": False},
        )

        self.assertIs(result, queryset)
        queryset.filter.assert_called_once_with(
            product__stock_quantity__lte=0,
            product__allow_backorder=False,
        )


class MikeProductCardConsistencyTests(SimpleTestCase):
    def test_only_products_named_in_answer_are_returned_for_cards(self):
        products = [
            SimpleNamespace(
                product_id=10,
                product=SimpleNamespace(name="Nirvana Nevermind T-Shirt"),
            ),
            SimpleNamespace(
                product_id=11,
                product=SimpleNamespace(name="Pink Floyd Dark Side Poster"),
            ),
        ]

        ids = MikeRAG._mentioned_product_ids(
            products,
            "The Nirvana Nevermind T-Shirt matches your request.",
        )

        self.assertEqual(ids, [10])


class LLMMalformedResponseTests(SimpleTestCase):
    @patch("shop_memory.services.llm_client.requests.post")
    def test_null_choices_raise_llm_client_error_not_type_error(self, post):
        response = Mock()
        response.json.return_value = {"choices": None}
        post.return_value = response
        config = SimpleNamespace(
            base_url="http://127.0.0.1:11434/v1",
            provider="ollama",
            model_name="qwen3:1.7b",
            temperature=0.3,
            max_output_tokens=400,
            timeout_seconds=90,
        )

        with self.assertRaises(LLMClientError):
            LLMClient.complete(
                config,
                [{"role": "user", "content": "hello"}],
            )

    @patch("shop_memory.services.llm_client.requests.post")
    def test_non_dictionary_json_response_is_rejected(self, post):
        response = Mock()
        response.json.return_value = ["not", "an", "object"]
        post.return_value = response
        config = SimpleNamespace(
            base_url="http://127.0.0.1:11434/v1",
            provider="ollama",
            model_name="qwen3:1.7b",
            temperature=0.3,
            max_output_tokens=400,
            timeout_seconds=90,
        )

        with self.assertRaises(LLMClientError):
            LLMClient.complete(
                config,
                [{"role": "user", "content": "hello"}],
            )


class IndexCommandRegressionTests(SimpleTestCase):
    def test_failed_chunk_is_excluded_and_command_reports_incomplete_indexing(self):
        first_result = {
            "products": 0,
            "chunks": 0,
            "failed_products": 0,
            "failed_chunks": 1,
            "skipped_products": 0,
            "skipped_chunks": 0,
            "errors": ["Chunk batch: RuntimeError: embedding failed"],
            "failed_chunk_ids": [42],
            "skipped_chunk_ids": [],
        }
        empty_result = {
            "products": 0,
            "chunks": 0,
            "failed_products": 0,
            "failed_chunks": 0,
            "skipped_products": 0,
            "skipped_chunks": 0,
            "errors": [],
            "failed_chunk_ids": [],
            "skipped_chunk_ids": [],
        }
        calls = []

        def fake_index_pending(**kwargs):
            calls.append(kwargs)
            return first_result if len(calls) == 1 else empty_result

        with patch(
            "shop_memory.management.commands.index_shop_memory.MemoryIndexer.index_pending",
            side_effect=fake_index_pending,
        ):
            with self.assertRaises(CommandError):
                IndexCommand().handle(
                    batch_size=16,
                    retry_failed=False,
                    force_reindex=False,
                )

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["exclude_chunk_ids"], {42})


class ShopMemoryBatchSyncTests(TestCase):
    def test_sync_products_isolates_individual_failures(self):
        with patch.object(
            ShopMemoryManager,
            "sync_product",
            side_effect=[None, RuntimeError("bad product"), None],
        ):
            result = ShopMemoryManager.sync_products([1, 2, 3, 3])

        self.assertEqual(result["synced"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["errors"][0]["product_id"], 2)


class MikeSmalltalkRegressionTests(SimpleTestCase):
    def test_greeting_and_wellbeing_are_answered_without_scope_or_llm(self):
        with (
            patch("shop_memory.rag.mike.ShopScopeGuard.classify") as classify,
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("سلام مایک، خوبی؟")

        self.assertEqual(result["status"], "answered")
        self.assertIn("سلام", result["answer"])
        classify.assert_not_called()
        llm_chat.assert_not_called()

    def test_greeting_with_a_real_product_request_is_not_swallowed(self):
        with (
            patch(
                "shop_memory.rag.mike.ShopScopeGuard.classify",
                return_value={"decision": "in_scope", "reason": "test"},
            ) as classify,
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[1.0, 0.0]),
            patch("shop_memory.rag.mike.ShopRetriever.search_products", side_effect=[[], []]) as search,
        ):
            result = MikeRAG.answer("سلام، یه ماگ آبی می‌خوام")

        classify.assert_called_once()
        self.assertEqual(search.call_count, 2)
        self.assertEqual(result["status"], "no_results")

    def test_color_parser_recognizes_blue_mug_request(self):
        self.assertEqual(MikeRAG._infer_product_type("یه ماگ رنگ آبی می‌خوام"), "mug")
        self.assertEqual(
            MikeRAG._infer_requested_color("یه ماگ رنگ آبی می‌خوام"),
            {"key": "blue", "label": "آبی", "raw": "یه ماگ رنگ آبی می‌خوام"},
        )

    def test_negated_color_is_not_treated_as_the_requested_variant(self):
        requested = MikeRAG._infer_requested_color(
            "ماگ آبی نمی‌خوام، سفید می‌خوام"
        )
        self.assertEqual(requested["key"], "white")

    def test_positive_color_after_a_negated_color_is_selected(self):
        requested = MikeRAG._infer_requested_color(
            "ماگ آبی نمی‌خوام، سفید می‌خوام"
        )
        self.assertEqual(requested["key"], "white")

    def test_requested_color_is_not_selected_when_the_only_mention_is_negated(self):
        self.assertIsNone(
            MikeRAG._infer_requested_color("ماگ آبی نمی‌خوام")
        )

    def test_persian_color_shade_is_recognized(self):
        requested = MikeRAG._infer_requested_color("یه ماگ سبز لیمویی می‌خوام")
        self.assertEqual(requested["key"], "lime_green")

    def test_out_of_stock_requested_color_offers_an_available_different_color(self):
        blue_product = SimpleNamespace(
            pk=42, name="ماگ آبی", specifications={"color": "blue"},
            is_in_stock=False,
        )
        white_product = SimpleNamespace(
            pk=43, name="ماگ سرامیکی سفید", specifications={"color": "white"},
            is_in_stock=True,
        )
        blue_memory = SimpleNamespace(
            product=blue_product, product_id=42, extracted_attributes={}
        )
        white_memory = SimpleNamespace(
            product=white_product, product_id=43, extracted_attributes={}
        )

        with (
            patch(
                "shop_memory.rag.mike.ShopScopeGuard.classify",
                return_value={"decision": "in_scope", "reason": "test"},
            ),
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[1.0, 0.0]),
            patch(
                "shop_memory.rag.mike.ShopRetriever.search_products",
                side_effect=[[blue_memory], [blue_memory, white_memory]],
            ),
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("یه ماگ آبی می‌خوام")

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["product_ids"], [43])
        self.assertIn("موجود نیست", result["answer"])
        self.assertIn("سفید", result["answer"])
        self.assertIn("نه آبی", result["answer"])
        llm_chat.assert_not_called()

    def test_color_unavailable_answer_labels_white_item_as_an_alternative(self):
        product = SimpleNamespace(
            pk=41,
            name="ماگ سرامیکی سفید",
            specifications={"color": "white ceramic"},
            is_in_stock=True,
        )
        memory = SimpleNamespace(product=product, product_id=41, extracted_attributes={})

        with (
            patch(
                "shop_memory.rag.mike.ShopScopeGuard.classify",
                return_value={"decision": "in_scope", "reason": "test"},
            ),
            patch("shop_memory.rag.mike.EmbeddingService.encode_query", return_value=[1.0, 0.0]),
            patch(
                "shop_memory.rag.mike.ShopRetriever.search_products",
                side_effect=[[], [memory]],
            ) as search,
            patch("shop_memory.rag.mike.LLMClient.chat") as llm_chat,
        ):
            result = MikeRAG.answer("یه ماگ آبی می‌خوام")

        first_filters = search.call_args_list[0].kwargs["filters"]
        second_filters = search.call_args_list[1].kwargs["filters"]
        self.assertEqual(first_filters["color"], "blue")
        self.assertNotIn("color", second_filters)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["product_ids"], [41])
        self.assertIn("آبی", result["answer"])
        self.assertIn("سفید", result["answer"])
        self.assertIn("نه آبی", result["answer"])
        llm_chat.assert_not_called()


