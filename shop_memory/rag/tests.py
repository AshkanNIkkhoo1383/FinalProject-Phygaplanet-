"""Fast unit tests for RAG helpers (run with: python manage.py test shop_memory.rag)."""

from decimal import Decimal
from unittest.mock import Mock, patch

import numpy as np
from django.test import SimpleTestCase, TestCase, override_settings

from .embeddings import EmbeddingService
from .retriever import ShopRetriever
from shop.models import Category, Product
from shop_memory.models import ProductMemory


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


class ShopColorFilterDatabaseTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Color Filter Test Category")

    def create_memory(self, *, name, color, material="ceramic"):
        product = Product.objects.create(
            name=name,
            category=self.category,
            product_type="mug",
            status="published",
            price=Decimal("125000"),
            currency_code="IRR",
            stock_quantity=3,
            specifications={"color": color, "material": material},
        )
        memory = ProductMemory.objects.create(
            product=product,
            searchable_text=f"{name} {color} {material}",
            summary=f"{color} {material}",
            extracted_attributes={"color": color, "material": material},
            index_status=ProductMemory.IndexStatus.READY,
        )
        return product, memory

    def test_explicit_blue_filter_never_returns_white_ceramic_mug(self):
        blue_product, _ = self.create_memory(name="ماگ آبی", color="blue")
        white_product, _ = self.create_memory(name="ماگ سفید سرامیکی", color="white")

        results = ShopRetriever._lexical_products(
            "ماگ",
            {"product_type": "mug", "color": "blue"},
            top_k=10,
        )

        result_ids = [memory.product_id for memory in results]
        self.assertIn(blue_product.pk, result_ids)
        self.assertNotIn(white_product.pk, result_ids)

    def test_persian_blue_filter_matches_persian_blue_specification(self):
        blue_product, _ = self.create_memory(name="ماگ آبی روشن", color="آبی روشن")

        results = ShopRetriever._lexical_products(
            "ماگ",
            {"product_type": "mug", "color": "blue"},
            top_k=10,
        )

        self.assertIn(blue_product.pk, [memory.product_id for memory in results])


    def test_generic_green_filter_matches_lime_green_specification(self):
        lime_product, _ = self.create_memory(name="ماگ سبز لیمویی", color="سبز لیمویی")

        results = ShopRetriever._lexical_products(
            "ماگ",
            {"product_type": "mug", "color": "green"},
            top_k=10,
        )

        self.assertIn(lime_product.pk, [memory.product_id for memory in results])

    def test_dark_blue_filter_matches_persian_dark_blue_specification(self):
        dark_blue_product, _ = self.create_memory(name="ماگ آبی تیره", color="آبی تیره")

        results = ShopRetriever._lexical_products(
            "ماگ",
            {"product_type": "mug", "color": "dark_blue"},
            top_k=10,
        )

        self.assertIn(dark_blue_product.pk, [memory.product_id for memory in results])
