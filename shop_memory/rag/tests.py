"""Fast unit tests for RAG helpers (run with: python manage.py test shop_memory.rag)."""

from unittest.mock import Mock, patch

import numpy as np
from django.test import SimpleTestCase, override_settings

from .embeddings import EmbeddingService
from .retriever import ShopRetriever


class EmbeddingServiceTests(SimpleTestCase):
    @override_settings(SHOP_MEMORY_EMBEDDING_MODEL="test-model")
    def test_query_uses_e5_query_prefix_and_normalizes(self):
        fake_model = Mock()
        fake_model.encode.return_value = np.array([[3.0, 4.0]], dtype=np.float32)
        with patch.object(EmbeddingService, "get_model", return_value=fake_model):
            vector = EmbeddingService.encode_query("  یک پرسش  ")

        self.assertEqual(vector.shape, (2,))
        self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=6)
        args, kwargs = fake_model.encode.call_args
        self.assertEqual(args[0], ["query: یک پرسش"])
        self.assertTrue(kwargs["normalize_embeddings"])

    def test_passages_are_prefixed_and_empty_input_is_safe(self):
        self.assertEqual(EmbeddingService.encode_passages([]).shape, (0, 0))
        fake_model = Mock()
        fake_model.encode.return_value = np.array([[1.0, 0.0]], dtype=np.float32)
        with patch.object(EmbeddingService, "get_model", return_value=fake_model):
            vectors = EmbeddingService.encode_passages(["متن سند"])
        args, _ = fake_model.encode.call_args
        self.assertEqual(args[0], ["passage: متن سند"])
        self.assertEqual(vectors.shape, (1, 2))

    def test_invalid_embedding_values_are_rejected(self):
        with self.assertRaises(RuntimeError):
            EmbeddingService._validate_vectors([[float("nan"), 0.0]], expected_rows=1)


class RetrieverHelperTests(SimpleTestCase):
    def test_cosine_similarity_normalizes_inputs(self):
        score = ShopRetriever.similarity([2.0, 0.0], [3.0, 0.0])
        self.assertAlmostEqual(score, 1.0, places=6)
        self.assertEqual(ShopRetriever.similarity([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertEqual(ShopRetriever.similarity([1.0, 0.0], [float("nan"), 0.0]), 0.0)

    def test_persian_text_normalisation_and_tokenisation(self):
        self.assertEqual(ShopRetriever._normalise_text("ك ي"), "ک ی")
        self.assertEqual(
            ShopRetriever._tokens("ماگ برای طرفداران موسیقی راک"),
            ["ماگ", "برای", "طرفداران", "موسیقی", "راک"],
        )

    def test_rrf_prefers_item_present_in_both_lists(self):
        class Item:
            def __init__(self, pk):
                self.pk = pk

        dense = [Item(1), Item(2)]
        lexical = [Item(2), Item(3)]
        result = ShopRetriever._rrf_fuse(dense, lexical, top_k=2)
        self.assertEqual([item.pk for item in result], [2, 1])
        self.assertIn("dense", result[0]._retrieval_sources)
        self.assertIn("lexical", result[0]._retrieval_sources)

    def test_top_k_is_bounded(self):
        with self.assertRaises(ValueError):
            ShopRetriever._validate_top_k(1000)
