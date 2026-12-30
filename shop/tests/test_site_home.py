from django.test import TestCase
from django.urls import reverse

from music.models import Artist, Song


class SiteHomeDashboardTests(TestCase):
    def test_root_dashboard_renders_night_home_and_shortcuts(self):
        response = self.client.get(reverse("site_home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "shop_ui/site_home.html")
        self.assertTemplateUsed(response, "shop_ui/base.html")
        self.assertContains(response, "site-home.css?v=20261230-night-1")
        self.assertContains(response, "دنیای موسیقی")
        self.assertContains(response, "فروشگاه یادگاری")
        self.assertContains(response, "گپ با DJ Austin")
        self.assertContains(response, "راهنمای خرید Mike")
        self.assertContains(response, "پروفایل من")
        self.assertContains(response, "سفارش‌های من")

    def test_dashboard_only_features_artists_with_published_songs(self):
        published_artist = Artist.objects.create(name="Published Night Artist")
        published_song = Song.objects.create(
            title="Published Night Song",
            slug="published-night-song",
            audio_file="music/audio/published-night-song.mp3",
            status=Song.Status.PUBLISHED,
        )
        published_song.artists.add(published_artist)

        draft_artist = Artist.objects.create(name="Draft Only Artist")
        draft_song = Song.objects.create(
            title="Draft Only Song",
            slug="draft-only-song",
            audio_file="music/audio/draft-only-song.mp3",
            status=Song.Status.DRAFT,
        )
        draft_song.artists.add(draft_artist)

        response = self.client.get(reverse("site_home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, published_artist.name)
        self.assertNotContains(response, draft_artist.name)
        self.assertEqual(
            [artist.name for artist in response.context["featured_artists"]],
            [published_artist.name],
        )
