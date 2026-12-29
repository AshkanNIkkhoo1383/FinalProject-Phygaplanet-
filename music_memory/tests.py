from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from music_memory.models import MusicConversation, MusicMessage
from music_memory.services.mood_parser import MoodContextParser
from music_memory.services.retriever import cosine_similarity
from music_memory.services.indexing import MusicIndexingService


class MoodContextParserTests(SimpleTestCase):
    def test_persian_mood_and_activity(self):
        result = MoodContextParser.parse("یه آهنگ آروم برای درس خوندن می‌خوام")
        self.assertEqual(result["mood"], "calm")
        self.assertEqual(result["activity"], "study")
        self.assertAlmostEqual(result["energy"], 0.25)

    def test_english_mood(self):
        result = MoodContextParser.parse("energetic music for workout")
        self.assertEqual(result["mood"], "energetic")
        self.assertEqual(result["activity"], "workout")


class VectorTests(SimpleTestCase):
    def test_cosine_similarity_normalized_vectors(self):
        self.assertAlmostEqual(cosine_similarity([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertEqual(cosine_similarity([], [1]), 0.0)


class ChunkingTests(SimpleTestCase):
    def test_chunks_overlap_and_nonempty(self):
        chunks = MusicIndexingService.split_text("word " * 400, chunk_size=100, overlap=20)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(chunks))



class MusicConversationAPITests(TestCase):
    def setUp(self):
        self.client.get(reverse("music_memory:chat"))
        self.conversation = MusicConversation.objects.get()

    def test_conversation_messages_returns_only_the_latest_hundred(self):
        for index in range(120):
            MusicMessage.objects.create(
                conversation=self.conversation,
                role=MusicMessage.Role.USER,
                content=f"Message {index}",
            )

        response = self.client.get(
            reverse(
                "music_memory:conversation_messages",
                kwargs={"public_id": self.conversation.public_id},
            ),
            {"limit": 500},
        )

        self.assertEqual(response.status_code, 200)
        messages = response.json()["messages"]
        self.assertEqual(len(messages), 100)
        self.assertEqual(messages[0]["content"], "Message 20")
        self.assertEqual(messages[-1]["content"], "Message 119")

    def test_guest_cannot_read_another_session_conversation(self):
        other_client = self.client_class()
        response = other_client.get(
            reverse(
                "music_memory:conversation_messages",
                kwargs={"public_id": self.conversation.public_id},
            )
        )
        self.assertEqual(response.status_code, 404)


    def test_chat_api_rejects_non_object_json_payload(self):
        response = self.client.post(
            reverse("music_memory:chat_message"),
            data="[]",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


    def test_owner_can_delete_conversation_and_its_messages(self):
        message = MusicMessage.objects.create(
            conversation=self.conversation,
            role=MusicMessage.Role.USER,
            content="این گفت‌وگو باید پاک شود.",
        )
        response = self.client.post(
            reverse(
                "music_memory:delete_conversation",
                kwargs={"public_id": self.conversation.public_id},
            ),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.redirect_chain)
        self.assertEqual(response.redirect_chain[0][0], reverse("music_memory:chat"))
        self.assertFalse(
            MusicConversation.objects.filter(pk=self.conversation.pk).exists()
        )
        self.assertFalse(MusicMessage.objects.filter(pk=message.pk).exists())
        fresh_conversation = MusicConversation.objects.order_by("-last_message_at", "-pk").first()
        self.assertIsNotNone(fresh_conversation)
        self.assertNotEqual(fresh_conversation.pk, self.conversation.pk)
        self.assertFalse(fresh_conversation.messages.exists())

    def test_guest_cannot_delete_another_session_conversation(self):
        other_client = self.client_class()
        other_client.get(reverse("music_memory:chat"))
        response = other_client.post(
            reverse(
                "music_memory:delete_conversation",
                kwargs={"public_id": self.conversation.public_id},
            )
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            MusicConversation.objects.filter(pk=self.conversation.pk).exists()
        )


    def test_chat_page_contains_native_csrf_protected_delete_form(self):
        response = self.client.get(reverse("music_memory:chat"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="delete-conversation-form"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'type="submit" class="delete-conversation-button"')
