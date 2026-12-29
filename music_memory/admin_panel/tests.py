from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.template.loader import get_template
from django.test import TestCase, SimpleTestCase
from django.urls import reverse

from music_memory.models import MusicKnowledgeDocument


class MusicMemoryAdminPanelStructureTests(SimpleTestCase):
    def test_admin_templates_are_discoverable(self):
        names = [
            "music_memory/admin_panel/base.html",
            "music_memory/admin_panel/dashboard.html",
            "music_memory/admin_panel/songs.html",
            "music_memory/admin_panel/song_form.html",
            "music_memory/admin_panel/memories.html",
            "music_memory/admin_panel/memory_form.html",
            "music_memory/admin_panel/knowledge.html",
            "music_memory/admin_panel/knowledge_form.html",
            "music_memory/admin_panel/handoffs.html",
            "music_memory/admin_panel/handoff_form.html",
            "music_memory/admin_panel/conversations.html",
            "music_memory/admin_panel/conversation_detail.html",
            "music_memory/admin_panel/interactions.html",
            "music_memory/admin_panel/profiles.html",
            "music_memory/admin_panel/pagination.html",
        ]
        for name in names:
            with self.subTest(template=name):
                self.assertIsNotNone(get_template(name))

    def test_music_memory_routes_are_registered(self):
        self.assertEqual(reverse("music_memory_admin:dashboard"), "/staff/music-memory/")
        self.assertEqual(reverse("music_memory_admin:songs"), "/staff/music-memory/songs/")
        self.assertEqual(reverse("music_memory_admin:knowledge"), "/staff/music-memory/knowledge/")
        self.assertEqual(reverse("music_memory_admin:handoffs"), "/staff/music-memory/handoffs/")
        self.assertEqual(reverse("music_memory_admin:conversations"), "/staff/music-memory/conversations/")

    def test_custom_admin_stylesheet_is_discoverable(self):
        self.assertIsNotNone(finders.find("music_memory/admin_panel/css/music.css"))


class MusicMemoryAdminPanelAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.staff_user = User.objects.create_user(
            username="music-admin",
            email="music-admin@example.test",
            password="Safe-test-password-123",
            is_staff=True,
        )
        cls.regular_user = User.objects.create_user(
            username="music-listener",
            email="listener@example.test",
            password="Safe-test-password-123",
        )

    def test_dashboard_requires_staff_access(self):
        response = self.client.get(reverse("music_memory_admin:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_regular_user_cannot_open_dashboard(self):
        self.client.force_login(self.regular_user)
        response = self.client.get(reverse("music_memory_admin:dashboard"))
        self.assertEqual(response.status_code, 302)

    def test_staff_dashboard_renders(self):
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("music_memory_admin:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "DJ Austin")

    @patch("music_memory.admin_panel.views.MusicIndexingService.index_knowledge_document")
    def test_staff_can_create_knowledge_and_trigger_indexing(self, index_document):
        index_document.return_value = [object(), object()]
        self.client.force_login(self.staff_user)
        response = self.client.post(
            reverse("music_memory_admin:knowledge_create"),
            {
                "title": "راهنمای تست موسیقی",
                "knowledge_type": MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
                "question": "",
                "answer": "",
                "content": "راهنمایی برای شناخت سبک‌های موسیقی و انتخاب قطعه.",
                "source": "آزمون پنل",
                "priority": "3",
                "status": MusicKnowledgeDocument.Status.PUBLISHED,
                "is_protected": "on",
                "tags_text": "موسیقی، راهنما",
            },
        )
        self.assertRedirects(response, reverse("music_memory_admin:knowledge"))
        document = MusicKnowledgeDocument.objects.get(title="راهنمای تست موسیقی")
        self.assertEqual(document.created_by, self.staff_user)
        self.assertEqual(document.tags, ["موسیقی", "راهنما"])
        index_document.assert_called_once_with(document)

    def test_handoff_list_is_staff_only_and_reachable(self):
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse("music_memory_admin:handoffs"))
        self.assertEqual(response.status_code, 200)
