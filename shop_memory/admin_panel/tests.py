from django.contrib.staticfiles import finders
from django.template.loader import get_template
from django.test import SimpleTestCase
from django.urls import reverse


class ShopMemoryAdminPanelStructureTests(SimpleTestCase):
    def test_admin_templates_are_discoverable(self):
        templates = [
            "shop_memory/admin_panel/base.html",
            "shop_memory/admin_panel/dashboard.html",
            "shop_memory/admin_panel/product_memories.html",
            "shop_memory/admin_panel/product_memory_form.html",
            "shop_memory/admin_panel/knowledge_list.html",
            "shop_memory/admin_panel/knowledge_form.html",
            "shop_memory/admin_panel/knowledge_ai_draft.html",
            "shop_memory/admin_panel/requested_products.html",
            "shop_memory/admin_panel/requested_product_form.html",
            "shop_memory/admin_panel/handoffs.html",
            "shop_memory/admin_panel/handoff_update.html",
            "shop_memory/admin_panel/communications.html",
            "shop_memory/admin_panel/communication_ticket.html",
            "shop_memory/admin_panel/llm_configurations.html",
            "shop_memory/admin_panel/llm_form.html",
            "admin/base_site.html",
        ]
        for template_name in templates:
            with self.subTest(template=template_name):
                self.assertIsNotNone(get_template(template_name))

    def test_custom_shop_memory_routes_are_registered(self):
        routes = {
            "dashboard": reverse("shop_memory_admin:dashboard"),
            "products": reverse("shop_memory_admin:product_memories"),
            "product_edit": reverse(
                "shop_memory_admin:product_memory_update", kwargs={"pk": 1}
            ),
            "knowledge": reverse("shop_memory_admin:knowledge_list"),
            "requested": reverse("shop_memory_admin:requested_products"),
            "requested_edit": reverse(
                "shop_memory_admin:requested_product_update", kwargs={"pk": 1}
            ),
            "handoffs": reverse("shop_memory_admin:handoffs"),
            "communications": reverse("shop_memory_admin:communications"),
            "llm": reverse("shop_memory_admin:llm_configurations"),
        }
        self.assertEqual(routes["dashboard"], "/staff/shop-memory/")
        self.assertEqual(routes["communications"], "/staff/shop-memory/communications/")
        self.assertEqual(routes["llm"], "/staff/shop-memory/llm/")
        self.assertEqual(reverse("mike_chat:page"), "/mike/")
        self.assertIn("/memories/1/edit/", routes["product_edit"])
        self.assertIn("/requested-products/1/edit/", routes["requested_edit"])

    def test_custom_admin_stylesheets_are_discoverable(self):
        self.assertIsNotNone(
            finders.find("shop_memory/admin_panel/css/main.css")
        )
        self.assertIsNotNone(
            finders.find("shop_memory/admin_panel/css/django-admin.css")
        )


    def test_product_card_helper_is_exported_from_services_package(self):
        from shop_memory.services import product_cards_for_ids

        self.assertTrue(callable(product_cards_for_ids))
