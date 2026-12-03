from django.test import SimpleTestCase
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
