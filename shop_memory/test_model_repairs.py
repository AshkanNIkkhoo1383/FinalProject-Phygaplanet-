from django.test import SimpleTestCase

from shop_memory.models import KnowledgeChunk, KnowledgeDocument, RequestedProduct


class ShopMemoryModelFieldTests(SimpleTestCase):
    def test_knowledge_document_memory_fields_are_real_model_fields(self):
        for name in (
            "admin_importance",
            "access_count",
            "last_accessed_at",
            "importance_score",
            "memory_level",
            "is_protected",
        ):
            self.assertIsNotNone(KnowledgeDocument._meta.get_field(name))

    def test_knowledge_chunk_access_fields_are_real_model_fields(self):
        self.assertIsNotNone(KnowledgeChunk._meta.get_field("access_count"))
        self.assertIsNotNone(KnowledgeChunk._meta.get_field("last_accessed_at"))

    def test_requested_product_management_fields_are_real_model_fields(self):
        self.assertIsNotNone(RequestedProduct._meta.get_field("admin_importance"))
        self.assertIsNotNone(RequestedProduct._meta.get_field("is_protected"))
