import tempfile
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from music.forms import UserMusicProfileForm
from music.models import Album, Artist, Genre, Song
from music.models_extra import FavoriteSong, MusicInteraction, Playlist, PlaylistSong, UserMusicProfile
from music.services.genre_themes import resolve_genre_theme
from music.services.personality import calculate_music_match


class MusicTestDataMixin:
    def setUp(self):
        super().setUp()
        self.media_dir = tempfile.TemporaryDirectory()
        self._media_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        self._media_override.enable()
        self.artist = Artist.objects.create(name="Test Artist")
        self.rock = Genre.objects.create(name="Rock")
        self.song = Song.objects.create(
            title="Test Track",
            audio_file=SimpleUploadedFile("track.mp3", b"0123456789abcdef"),
            status=Song.Status.PUBLISHED,
            rights_status=Song.RightsStatus.AUTHORIZED,
            allow_download=True,
            duration_seconds=180,
            energy=Decimal("0.800"),
            danceability=Decimal("0.600"),
            valence=Decimal("0.400"),
            mood_tags=["انرژی بالا", "نوستالژیک"],
            activity_tags=["ورزش"],
        )
        self.song.artists.add(self.artist)
        self.song.genres.add(self.rock)

    def tearDown(self):
        self._media_override.disable()
        self.media_dir.cleanup()
        super().tearDown()


class MusicInteractionViewTests(MusicTestDataMixin, TestCase):
    def test_play_creates_interaction_and_returns_id(self):
        response = self.client.post(reverse("music:track_play", args=[self.song.slug]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["interaction_id"])
        interaction = MusicInteraction.objects.get(pk=payload["interaction_id"])
        self.assertEqual(interaction.event, MusicInteraction.Event.PLAY)
        self.assertEqual(interaction.song, self.song)
        self.assertTrue(interaction.session_key)

    def test_progress_is_bound_to_guest_session(self):
        play_response = self.client.post(reverse("music:track_play", args=[self.song.slug]))
        interaction_id = play_response.json()["interaction_id"]
        response = self.client.post(
            reverse("music:track_progress", args=[self.song.slug]),
            {"interaction_id": interaction_id, "listened_seconds": "42"},
        )
        self.assertEqual(response.status_code, 200)
        interaction = MusicInteraction.objects.get(pk=interaction_id)
        self.assertEqual(interaction.listened_seconds, 42)

    def test_progress_rejects_another_guest_session(self):
        play_response = self.client.post(reverse("music:track_play", args=[self.song.slug]))
        interaction_id = play_response.json()["interaction_id"]
        other_client = self.client_class()
        other_session = other_client.session
        other_session.create()
        other_session.save()
        response = other_client.post(
            reverse("music:track_progress", args=[self.song.slug]),
            {"interaction_id": interaction_id, "listened_seconds": "50"},
        )
        self.assertEqual(response.status_code, 404)

    def test_progress_is_clamped_to_song_duration(self):
        play_response = self.client.post(reverse("music:track_play", args=[self.song.slug]))
        interaction_id = play_response.json()["interaction_id"]
        self.client.post(
            reverse("music:track_progress", args=[self.song.slug]),
            {"interaction_id": interaction_id, "listened_seconds": "9999"},
        )
        interaction = MusicInteraction.objects.get(pk=interaction_id)
        self.assertEqual(interaction.listened_seconds, 180)

    def test_progress_never_decreases_when_requests_arrive_out_of_order(self):
        play_response = self.client.post(reverse("music:track_play", args=[self.song.slug]))
        interaction_id = play_response.json()["interaction_id"]
        progress_url = reverse("music:track_progress", args=[self.song.slug])
        self.client.post(progress_url, {"interaction_id": interaction_id, "listened_seconds": "80"})
        self.client.post(progress_url, {"interaction_id": interaction_id, "listened_seconds": "25"})
        interaction = MusicInteraction.objects.get(pk=interaction_id)
        self.assertEqual(interaction.listened_seconds, 80)

    def test_stream_supports_single_byte_range(self):
        response = self.client.get(
            reverse("music:song_stream", args=[self.song.slug]),
            HTTP_RANGE="bytes=2-6",
        )
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response["Content-Range"], "bytes 2-6/16")
        body = b"".join(response.streaming_content)
        self.assertEqual(body, b"23456")

    def test_stream_rejects_unknown_rights(self):
        self.song.rights_status = Song.RightsStatus.UNKNOWN
        self.song.save(update_fields=["rights_status"])
        response = self.client.get(reverse("music:song_stream", args=[self.song.slug]))
        self.assertEqual(response.status_code, 404)

    def test_download_requires_explicit_permission(self):
        self.song.allow_download = False
        self.song.save(update_fields=["allow_download"])
        response = self.client.get(reverse("music:song_download", args=[self.song.slug]))
        self.assertEqual(response.status_code, 404)


class MusicProfileAndPlaylistTests(MusicTestDataMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user(
            username="listener", email="listener@example.test", password="safe-test-password-123"
        )

    def test_profile_form_parses_and_deduplicates_tags(self):
        profile = UserMusicProfile.objects.create(user=self.user)
        form = UserMusicProfileForm(
            data={
                "preferred_moods_text": " آرام، آرام، پرانرژی ",
                "preferred_activities_text": "مطالعه، ورزش",
                "energy": "0.700",
                "danceability": "0.500",
                "valence": "0.600",
                "acousticness": "0.400",
                "instrumentalness": "0.200",
                "preferred_genres": [str(self.rock.pk)],
            },
            instance=profile,
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.preferred_moods, ["آرام", "پرانرژی"])
        self.assertEqual(saved.preferred_activities, ["مطالعه", "ورزش"])

    def test_personality_match_requires_at_least_two_signals(self):
        profile = UserMusicProfile.objects.create(user=self.user, energy=Decimal("0.800"))
        profile.preferred_genres.add(self.rock)
        result = calculate_music_match(self.user, self.song)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 100)
        self.assertIn("confidence", result)

    def test_match_is_none_when_profile_has_no_comparable_data(self):
        UserMusicProfile.objects.create(user=self.user)
        self.assertIsNone(calculate_music_match(self.user, self.song))

    def test_private_playlist_is_not_visible_to_other_user(self):
        playlist = Playlist.objects.create(user=self.user, name="Private")
        other_user = get_user_model().objects.create_user(
            username="other", email="other@example.test", password="safe-test-password-456"
        )
        self.client.force_login(other_user)
        response = self.client.get(reverse("music:playlist_detail", args=[playlist.pk]))
        self.assertEqual(response.status_code, 404)

    def test_playlist_song_updates_playlist_timestamp(self):
        playlist = Playlist.objects.create(user=self.user, name="Fresh")
        entry = PlaylistSong.objects.create(playlist=playlist, song=self.song)
        playlist.refresh_from_db()
        self.assertGreaterEqual(playlist.updated_at, entry.added_at)




class MusicStaffDraftPreviewTests(TestCase):
    def setUp(self):
        self.staff_user = get_user_model().objects.create_user(
            username="music-staff-preview",
            email="music-staff-preview@example.test",
            password="safe-test-password-789",
            is_staff=True,
        )
        self.artist = Artist.objects.create(name="Preview Artist")
        self.genre = Genre.objects.create(name="Preview Genre")
        self.album = Album.objects.create(title="Preview Album")
        self.album.artists.add(self.artist)
        self.draft_song = Song.objects.create(
            title="Draft Preview Track",
            album=self.album,
            status=Song.Status.DRAFT,
            rights_status=Song.RightsStatus.UNKNOWN,
            allow_download=False,
        )
        self.draft_song.artists.add(self.artist)
        self.draft_song.genres.add(self.genre)

    def test_staff_can_see_draft_catalog_across_music_pages(self):
        self.client.force_login(self.staff_user)

        home = self.client.get(reverse("music:home"))
        songs = self.client.get(reverse("music:song_list"))
        artists = self.client.get(reverse("music:artist_list"))
        albums = self.client.get(reverse("music:album_list"))
        song_detail = self.client.get(
            reverse("music:song_detail", args=[self.draft_song.slug])
        )

        self.assertContains(home, "Draft Preview Track")
        self.assertContains(songs, "Draft Preview Track")
        self.assertContains(artists, "Preview Artist")
        self.assertContains(albums, "Preview Album")
        self.assertEqual(song_detail.status_code, 200)
        self.assertContains(song_detail, "حالت پیش‌نمایش مدیریتی فعال است")
        self.assertContains(song_detail, "این آهنگ در حالت پیش‌نمایش است")

    def test_non_staff_users_cannot_see_or_open_draft_catalog(self):
        for url in (
            reverse("music:home"),
            reverse("music:song_list"),
            reverse("music:artist_list"),
            reverse("music:album_list"),
        ):
            self.assertNotContains(
                self.client.get(url),
                "Draft Preview Track",
            )
        detail = self.client.get(
            reverse("music:song_detail", args=[self.draft_song.slug])
        )
        self.assertEqual(detail.status_code, 404)

    def test_draft_tracks_remain_unplayable_and_undownloadable_for_staff(self):
        self.client.force_login(self.staff_user)

        detail = self.client.get(
            reverse("music:song_detail", args=[self.draft_song.slug])
        )
        self.assertNotContains(detail, "js-play-song")
        self.assertContains(detail, "پخش برای این آهنگ در دسترس نیست")
        self.assertEqual(
            self.client.post(
                reverse("music:track_play", args=[self.draft_song.slug])
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("music:song_stream", args=[self.draft_song.slug])
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("music:song_download", args=[self.draft_song.slug])
            ).status_code,
            404,
        )


class MusicThemeTests(TestCase):
    def test_rock_theme(self):
        rock = Genre(name="Rock")
        self.assertEqual(resolve_genre_theme([rock]), "rock")

    def test_unknown_theme_falls_back(self):
        unknown = Genre(name="Experimental Soundscape")
        self.assertEqual(resolve_genre_theme([unknown]), "default")
