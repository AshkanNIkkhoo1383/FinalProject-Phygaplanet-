from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.contrib.staticfiles import finders
from django.template.loader import get_template
from django.test import TestCase, SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from music.models import Album, Artist, Genre, Song
from music.models_extra import (
    FavoriteSong,
    MusicInteraction,
    Playlist,
    PlaylistSong,
    UserMusicProfile,
)
from music_memory.models import (
    MusicConversation,
    MusicHumanHandoffRequest,
    MusicKnowledgeDocument,
    MusicMessage,
    MusicSongMemory,
)


class MusicMemoryAdminPanelStructureTests(SimpleTestCase):
    def test_all_admin_templates_are_discoverable(self):
        names = [
            "music_memory/admin_panel/base.html",
            "music_memory/admin_panel/dashboard.html",
            "music_memory/admin_panel/draft_preview.html",
            "music_memory/admin_panel/songs.html",
            "music_memory/admin_panel/song_form.html",
            "music_memory/admin_panel/artists.html",
            "music_memory/admin_panel/albums.html",
            "music_memory/admin_panel/genres.html",
            "music_memory/admin_panel/catalog_form.html",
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
            "music_memory/admin_panel/playlists.html",
            "music_memory/admin_panel/pagination.html",
        ]
        for name in names:
            with self.subTest(template=name):
                self.assertIsNotNone(get_template(name))

    def test_all_primary_routes_reverse(self):
        routes = {
            "dashboard": reverse("music_memory_admin:dashboard"),
            "draft_preview": reverse("music_memory_admin:draft_preview"),
            "songs": reverse("music_memory_admin:songs"),
            "song_create": reverse("music_memory_admin:song_create"),
            "artists": reverse("music_memory_admin:artists"),
            "artist_create": reverse("music_memory_admin:artist_create"),
            "albums": reverse("music_memory_admin:albums"),
            "album_create": reverse("music_memory_admin:album_create"),
            "genres": reverse("music_memory_admin:genres"),
            "genre_create": reverse("music_memory_admin:genre_create"),
            "memories": reverse("music_memory_admin:memories"),
            "knowledge": reverse("music_memory_admin:knowledge"),
            "knowledge_create": reverse("music_memory_admin:knowledge_create"),
            "handoffs": reverse("music_memory_admin:handoffs"),
            "conversations": reverse("music_memory_admin:conversations"),
            "interactions": reverse("music_memory_admin:interactions"),
            "profiles": reverse("music_memory_admin:profiles"),
            "playlists": reverse("music_memory_admin:playlists"),
        }
        self.assertEqual(routes["dashboard"], "/staff/music-memory/")
        self.assertEqual(routes["draft_preview"], "/staff/music-memory/draft-preview/")
        self.assertEqual(routes["artists"], "/staff/music-memory/artists/")
        self.assertEqual(routes["albums"], "/staff/music-memory/albums/")
        self.assertEqual(routes["genres"], "/staff/music-memory/genres/")
        self.assertEqual(routes["playlists"], "/staff/music-memory/playlists/")

    def test_admin_static_assets_are_discoverable(self):
        self.assertIsNotNone(finders.find("music_memory/admin_panel/css/music.css"))
        self.assertIsNotNone(finders.find("music_memory/admin_panel/js/admin.js"))


class MusicMemoryAdminPanelTests(TestCase):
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
        cls.artist = Artist.objects.create(name="Test Artist", bio="Artist bio")
        cls.genre = Genre.objects.create(name="Test Genre", description="Genre bio")
        cls.album = Album.objects.create(title="Test Album")
        cls.album.artists.add(cls.artist)
        cls.song = Song.objects.create(
            title="Test Track",
            audio_file=ContentFile(b"test-audio-bytes", name="admin-panel-test.mp3"),
            status=Song.Status.PUBLISHED,
            rights_status=Song.RightsStatus.UNKNOWN,
            language_code="en",
            ai_summary="A test track for admin panel coverage.",
        )
        cls.song.artists.add(cls.artist)
        cls.song.genres.add(cls.genre)
        cls.memory = MusicSongMemory.objects.create(
            song=cls.song,
            searchable_text="Test Track Test Artist Test Genre",
            summary="Test track summary",
            index_status=MusicSongMemory.IndexStatus.READY,
            embedding=[0.1, 0.2],
            embedding_model="test-model",
        )
        cls.document = MusicKnowledgeDocument.objects.create(
            title="Test Music Guide",
            knowledge_type=MusicKnowledgeDocument.KnowledgeType.GENRE_GUIDE,
            content="A short guide to a music genre.",
            status=MusicKnowledgeDocument.Status.PUBLISHED,
            created_by=cls.staff_user,
        )
        cls.handoff = MusicHumanHandoffRequest.objects.create(
            user=cls.regular_user,
            user_message="Please review this music rights question.",
            reason=MusicHumanHandoffRequest.Reason.RIGHTS,
        )
        cls.conversation = MusicConversation.objects.create(
            user=cls.regular_user,
            session_key="admin-panel-test-session",
            title="Test DJ Austin conversation",
        )
        MusicMessage.objects.create(
            conversation=cls.conversation,
            role=MusicMessage.Role.USER,
            content="Recommend some jazz.",
        )
        MusicMessage.objects.create(
            conversation=cls.conversation,
            role=MusicMessage.Role.ASSISTANT,
            content="Here are a few jazz ideas.",
            metadata={"retrieval_mode": "hybrid"},
        )
        MusicInteraction.objects.create(
            user=cls.regular_user,
            song=cls.song,
            event=MusicInteraction.Event.PLAY,
            listened_seconds=45,
        )
        cls.profile = UserMusicProfile.objects.create(
            user=cls.regular_user,
            preferred_moods=["calm"],
            preferred_activities=["reading"],
        )
        cls.profile.preferred_genres.add(cls.genre)
        FavoriteSong.objects.create(user=cls.regular_user, song=cls.song)
        cls.playlist = Playlist.objects.create(
            user=cls.regular_user,
            name="Test Playlist",
            description="A playlist for admin tests",
        )
        PlaylistSong.objects.create(playlist=cls.playlist, song=cls.song, position=1)

    @classmethod
    def tearDownClass(cls):
        try:
            if getattr(cls, "song", None) and cls.song.audio_file:
                cls.song.audio_file.delete(save=False)
        finally:
            super().tearDownClass()

    def setUp(self):
        self.client.force_login(self.staff_user)

    def test_staff_can_open_every_read_only_list_and_dashboard(self):
        urls = [
            reverse("music_memory_admin:dashboard"),
            reverse("music_memory_admin:draft_preview"),
            reverse("music_memory_admin:songs"),
            reverse("music_memory_admin:artists"),
            reverse("music_memory_admin:albums"),
            reverse("music_memory_admin:genres"),
            reverse("music_memory_admin:memories"),
            reverse("music_memory_admin:knowledge"),
            reverse("music_memory_admin:handoffs"),
            reverse("music_memory_admin:conversations"),
            reverse("music_memory_admin:interactions"),
            reverse("music_memory_admin:profiles"),
            reverse("music_memory_admin:playlists"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_staff_can_open_each_existing_record_form(self):
        urls = [
            reverse("music_memory_admin:song_edit", kwargs={"pk": self.song.pk}),
            reverse("music_memory_admin:artist_edit", kwargs={"pk": self.artist.pk}),
            reverse("music_memory_admin:album_edit", kwargs={"pk": self.album.pk}),
            reverse("music_memory_admin:genre_edit", kwargs={"pk": self.genre.pk}),
            reverse("music_memory_admin:memory_edit", kwargs={"pk": self.memory.pk}),
            reverse("music_memory_admin:knowledge_edit", kwargs={"pk": self.document.pk}),
            reverse("music_memory_admin:handoff_update", kwargs={"pk": self.handoff.pk}),
            reverse("music_memory_admin:conversation_detail", kwargs={"pk": self.conversation.pk}),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_non_staff_user_cannot_open_admin_pages(self):
        self.client.force_login(self.regular_user)
        urls = [
            reverse("music_memory_admin:dashboard"),
            reverse("music_memory_admin:draft_preview"),
            reverse("music_memory_admin:songs"),
            reverse("music_memory_admin:artists"),
            reverse("music_memory_admin:albums"),
            reverse("music_memory_admin:genres"),
            reverse("music_memory_admin:memories"),
            reverse("music_memory_admin:knowledge"),
            reverse("music_memory_admin:handoffs"),
            reverse("music_memory_admin:conversations"),
            reverse("music_memory_admin:interactions"),
            reverse("music_memory_admin:profiles"),
            reverse("music_memory_admin:playlists"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/admin/login/", response.url)

    def test_anonymous_user_is_redirected_to_admin_login(self):
        self.client.logout()
        response = self.client.get(reverse("music_memory_admin:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_knowledge_create_saves_creator_tags_and_indexes_document(self):
        with patch("music_memory.admin_panel.views.MusicIndexingService.index_knowledge_document") as index_document:
            index_document.return_value = [object(), object()]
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

    def test_faq_cannot_be_published_without_question_and_answer(self):
        response = self.client.post(
            reverse("music_memory_admin:knowledge_create"),
            {
                "title": "FAQ ناقص",
                "knowledge_type": MusicKnowledgeDocument.KnowledgeType.FAQ,
                "question": "",
                "answer": "",
                "content": "",
                "source": "",
                "priority": "3",
                "status": MusicKnowledgeDocument.Status.PUBLISHED,
                "tags_text": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MusicKnowledgeDocument.objects.filter(title="FAQ ناقص").exists())
        self.assertContains(response, "برای سند FAQ")

    def test_knowledge_delete_requires_post_and_removes_document(self):
        url = reverse("music_memory_admin:knowledge_delete", kwargs={"pk": self.document.pk})
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url)
        self.assertRedirects(response, reverse("music_memory_admin:knowledge"))
        self.assertFalse(MusicKnowledgeDocument.objects.filter(pk=self.document.pk).exists())

    def test_knowledge_index_action_passes_force_flag(self):
        with patch("music_memory.admin_panel.views.MusicMemoryManager.index_published_knowledge") as index_docs:
            index_docs.return_value = [{"document_id": self.document.pk, "chunks": 2, "failed": False}]
            response = self.client.post(
                reverse("music_memory_admin:run_indexing"),
                {"action": "knowledge", "force": "1"},
            )
        self.assertRedirects(response, reverse("music_memory_admin:dashboard"))
        index_docs.assert_called_once_with(force=True)

    def test_song_index_action_passes_force_flag(self):
        with patch("music_memory.admin_panel.views.MusicMemoryManager.index_all_published_songs") as index_songs:
            index_songs.return_value = {
                "indexed": 1, "skipped": 0, "failed": 0, "total": 1, "errors": [],
            }
            response = self.client.post(
                reverse("music_memory_admin:run_indexing"),
                {"action": "songs", "force": "1"},
            )
        self.assertRedirects(response, reverse("music_memory_admin:dashboard"))
        index_songs.assert_called_once_with(force=True)

    def test_draft_indexing_is_explicit_and_keeps_song_unpublished(self):
        from music_memory.services.indexing import MusicIndexingService

        draft_song = Song.objects.create(
            title="Preview Index Draft",
            status=Song.Status.DRAFT,
            language_code="en",
            description="A draft track used for isolated preview indexing.",
        )
        with patch(
            "music_memory.services.indexing.EmbeddingService.encode_documents",
            return_value=[[0.3, 0.7]],
        ):
            result = MusicIndexingService.index_draft_songs_for_preview()

        self.assertEqual(result["indexed"], 1)
        self.assertEqual(result["failed"], 0)
        draft_song.refresh_from_db()
        self.assertEqual(draft_song.status, Song.Status.DRAFT)
        memory = MusicSongMemory.objects.get(song=draft_song)
        self.assertEqual(memory.index_status, MusicSongMemory.IndexStatus.READY)
        self.assertEqual(memory.embedding, [0.3, 0.7])

    def test_draft_retrieval_is_separate_from_public_song_retrieval(self):
        from music_memory.services.retriever import MusicRetriever

        draft_song = Song.objects.create(
            title="Aurora Night Sandbox",
            status=Song.Status.DRAFT,
            language_code="en",
            description="Private experimental ambient piano piece.",
        )
        draft_song.artists.add(self.artist)
        draft_memory = MusicSongMemory.objects.create(
            song=draft_song,
            searchable_text="Aurora Night Sandbox experimental ambient piano",
            index_status=MusicSongMemory.IndexStatus.FAILED,
        )

        query = "Aurora Night Sandbox"
        public_results = MusicRetriever.search_songs(None, query_text=query)
        draft_results = MusicRetriever.search_draft_songs_for_admin(
            None, query_text=query
        )

        self.assertEqual(public_results, [])
        self.assertEqual(len(draft_results), 1)
        self.assertEqual(draft_results[0][1].song_id, draft_song.pk)
        draft_memory.refresh_from_db()
        self.assertEqual(draft_memory.access_count, 0)

    def test_memory_rebalancing_ignores_draft_preview_memories(self):
        from music_memory.services.memory_manager import MusicMemoryManager

        draft_song = Song.objects.create(
            title="Draft Rebalance Isolation",
            status=Song.Status.DRAFT,
            language_code="en",
        )
        draft_memory = MusicSongMemory.objects.create(
            song=draft_song,
            index_status=MusicSongMemory.IndexStatus.READY,
            embedding=[0.1, 0.2],
            embedding_model="test-model",
            access_count=100,
        )

        result = MusicMemoryManager.rebalance_song_memory_levels()

        self.assertEqual(result["updated"], 1)
        draft_memory.refresh_from_db()
        self.assertEqual(draft_memory.memory_level, MusicSongMemory.MemoryLevel.NORMAL)
        self.assertEqual(draft_memory.importance_score, 50)

    def test_staff_draft_preview_page_searches_only_draft_catalog(self):
        draft_song = Song.objects.create(
            title="Velvet Preview Only",
            status=Song.Status.DRAFT,
            language_code="en",
            description="A private draft for staff preview testing.",
        )
        MusicSongMemory.objects.create(
            song=draft_song,
            searchable_text="Velvet Preview Only private test song",
            summary="Preview-only song summary.",
            index_status=MusicSongMemory.IndexStatus.FAILED,
        )
        from music_memory.services.exceptions import EmbeddingServiceError

        with patch(
            "music_memory.admin_panel.views.EmbeddingService.encode_query",
            side_effect=EmbeddingServiceError("embedding unavailable in this test"),
        ):
            response = self.client.get(
                reverse("music_memory_admin:draft_preview"),
                {"q": "Velvet Preview Only"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, draft_song.title)
        self.assertEqual(response.context["retrieval_mode"], "lexical fallback")

    def test_draft_index_action_is_staff_only_and_redirects_to_preview(self):
        with patch(
            "music_memory.admin_panel.views.MusicMemoryManager.index_draft_songs_for_preview"
        ) as index_drafts:
            index_drafts.return_value = {
                "indexed": 2, "skipped": 0, "failed": 0, "total": 2, "errors": [],
            }
            response = self.client.post(
                reverse("music_memory_admin:run_indexing"),
                {"action": "draft_songs"},
            )
        self.assertRedirects(response, reverse("music_memory_admin:draft_preview"))
        index_drafts.assert_called_once_with(force=False)

    def test_memory_protection_can_be_updated(self):
        response = self.client.post(
            reverse("music_memory_admin:memory_edit", kwargs={"pk": self.memory.pk}),
            {"is_protected": "on"},
        )
        self.assertRedirects(response, reverse("music_memory_admin:memories"))
        self.memory.refresh_from_db()
        self.assertTrue(self.memory.is_protected)

    def test_handoff_resolution_sets_timestamp_and_staff_assignee(self):
        response = self.client.post(
            reverse("music_memory_admin:handoff_update", kwargs={"pk": self.handoff.pk}),
            {
                "status": MusicHumanHandoffRequest.Status.RESOLVED,
                "assigned_to": str(self.staff_user.pk),
                "admin_note": "بررسی و پاسخ داده شد.",
            },
        )
        self.assertRedirects(response, reverse("music_memory_admin:handoffs"))
        self.handoff.refresh_from_db()
        self.assertEqual(self.handoff.status, MusicHumanHandoffRequest.Status.RESOLVED)
        self.assertEqual(self.handoff.assigned_to, self.staff_user)
        self.assertIsNotNone(self.handoff.resolved_at)

    def test_handoff_form_rejects_non_staff_assignee(self):
        response = self.client.post(
            reverse("music_memory_admin:handoff_update", kwargs={"pk": self.handoff.pk}),
            {
                "status": MusicHumanHandoffRequest.Status.IN_PROGRESS,
                "assigned_to": str(self.regular_user.pk),
                "admin_note": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.handoff.refresh_from_db()
        self.assertIsNone(self.handoff.assigned_to)

    def test_conversation_status_can_be_changed_without_editing_messages(self):
        original_count = self.conversation.messages.count()
        response = self.client.post(
            reverse("music_memory_admin:conversation_detail", kwargs={"pk": self.conversation.pk}),
            {"status": MusicConversation.Status.CLOSED},
        )
        self.assertRedirects(
            response,
            reverse("music_memory_admin:conversation_detail", kwargs={"pk": self.conversation.pk}),
        )
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.status, MusicConversation.Status.CLOSED)
        self.assertEqual(self.conversation.messages.count(), original_count)

    def test_invalid_index_action_does_not_run_indexing(self):
        with patch("music_memory.admin_panel.views.MusicMemoryManager.index_all_published_songs") as index_songs:
            response = self.client.post(
                reverse("music_memory_admin:run_indexing"),
                {"action": "invalid"},
            )
        self.assertRedirects(response, reverse("music_memory_admin:dashboard"))
        index_songs.assert_not_called()

    def test_catalog_lists_support_search_and_pagination_context(self):
        response = self.client.get(reverse("music_memory_admin:artists"), {"q": "Test"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.artist.name)
        self.assertIn("pagination_query", response.context)

        response = self.client.get(reverse("music_memory_admin:albums"), {"q": "Test"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.album.title)

        response = self.client.get(reverse("music_memory_admin:genres"), {"q": "Test"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.genre.name)

    def test_playlist_list_shows_song_count(self):
        response = self.client.get(reverse("music_memory_admin:playlists"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.playlist.name)
        self.assertContains(response, "1")

    def test_song_download_permission_requires_rights_status(self):
        from music_memory.admin_panel.forms import SongAdminForm

        form = SongAdminForm(
            data={
                "title": self.song.title,
                "artists": [str(self.artist.pk)],
                "album": "",
                "genres": [str(self.genre.pk)],
                "description": "",
                "duration_seconds": "",
                "release_date": "",
                "language_code": "en",
                "record_label": "",
                "track_number": "",
                "is_explicit": "",
                "tempo_bpm": "",
                "energy": "",
                "danceability": "",
                "valence": "",
                "acousticness": "",
                "instrumentalness": "",
                "mood_tags_text": "",
                "activity_tags_text": "",
                "search_keywords_text": "",
                "ai_summary": "",
                "status": Song.Status.PUBLISHED,
                "rights_status": Song.RightsStatus.UNKNOWN,
                "allow_download": "on",
            },
            instance=self.song,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("allow_download", form.errors)


    def test_staff_can_create_artist_album_and_genre(self):
        artist_response = self.client.post(
            reverse("music_memory_admin:artist_create"),
            {"name": "New Admin Artist", "bio": "Created through the staff panel."},
        )
        self.assertRedirects(artist_response, reverse("music_memory_admin:artists"))
        artist = Artist.objects.get(name="New Admin Artist")

        genre_response = self.client.post(
            reverse("music_memory_admin:genre_create"),
            {"name": "New Admin Genre", "description": "A test genre"},
        )
        self.assertRedirects(genre_response, reverse("music_memory_admin:genres"))
        genre = Genre.objects.get(name="New Admin Genre")

        album_response = self.client.post(
            reverse("music_memory_admin:album_create"),
            {
                "title": "New Admin Album",
                "artists": [str(artist.pk)],
                "release_date": "",
                "description": "Album created through the staff panel.",
            },
        )
        self.assertRedirects(album_response, reverse("music_memory_admin:albums"))
        album = Album.objects.get(title="New Admin Album")
        self.assertEqual(list(album.artists.all()), [artist])
        self.assertEqual(genre.name, "New Admin Genre")

    def test_catalog_deletes_are_post_only(self):
        urls = [
            reverse("music_memory_admin:artist_delete", kwargs={"pk": self.artist.pk}),
            reverse("music_memory_admin:album_delete", kwargs={"pk": self.album.pk}),
            reverse("music_memory_admin:genre_delete", kwargs={"pk": self.genre.pk}),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 405)

    def test_song_reindex_action_is_post_only_and_uses_force(self):
        with patch("music_memory.admin_panel.views.MusicMemoryManager.index_song") as index_song:
            index_song.return_value = MusicSongMemory(
                index_status=MusicSongMemory.IndexStatus.READY
            )
            response = self.client.post(
                reverse("music_memory_admin:song_reindex", kwargs={"pk": self.song.pk})
            )
        self.assertRedirects(response, reverse("music_memory_admin:songs"))
        index_song.assert_called_once_with(self.song.pk, force=True)

    def test_unpublishing_song_keeps_its_memory_history(self):
        response = self.client.post(
            reverse("music_memory_admin:song_edit", kwargs={"pk": self.song.pk}),
            {
                "title": self.song.title,
                "artists": [str(self.artist.pk)],
                "album": "",
                "genres": [str(self.genre.pk)],
                "description": "",
                "duration_seconds": "",
                "release_date": "",
                "language_code": "en",
                "record_label": "",
                "track_number": "",
                "is_explicit": "",
                "tempo_bpm": "",
                "energy": "",
                "danceability": "",
                "valence": "",
                "acousticness": "",
                "instrumentalness": "",
                "mood_tags_text": "",
                "activity_tags_text": "",
                "search_keywords_text": "",
                "ai_summary": "",
                "status": Song.Status.DRAFT,
                "rights_status": Song.RightsStatus.UNKNOWN,
                "allow_download": "",
            },
        )
        self.assertRedirects(response, reverse("music_memory_admin:songs"))
        self.song.refresh_from_db()
        self.assertEqual(self.song.status, Song.Status.DRAFT)
        self.assertTrue(MusicSongMemory.objects.filter(song=self.song).exists())

    def test_dashboard_contains_catalog_and_recent_song_links(self):
        response = self.client.get(reverse("music_memory_admin:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "آخرین قطعه‌های ثبت‌شده")
        self.assertEqual(response.context["artist_count"], Artist.objects.count())
