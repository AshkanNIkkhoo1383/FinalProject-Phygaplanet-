from dataclasses import dataclass

from django.test import SimpleTestCase

from .document_builder import normalize_text, text_hash
from .indexing import MusicIndexingService
from .mood_parser import MoodContextParser
from .retriever import cosine_similarity, reciprocal_rank_fusion, _lexical_score
from .scope_guard import MusicScopeGuard


@dataclass
class _Item:
    pk: int
    label: str


class MusicServiceUtilityTests(SimpleTestCase):
    def test_persian_text_normalization(self):
        self.assertEqual(normalize_text("ي  ك\u200cسلام  "), "ی ک سلام")

    def test_hash_is_stable_after_whitespace_normalization(self):
        self.assertEqual(text_hash("a   b"), text_hash("a b"))

    def test_cosine_similarity_normalized_vectors(self):
        self.assertAlmostEqual(cosine_similarity([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)

    def test_cosine_similarity_rejects_bad_vectors(self):
        self.assertEqual(cosine_similarity([1, 2], [1]), 0.0)
        self.assertEqual(cosine_similarity([float("nan")], [1]), 0.0)
        self.assertEqual(cosine_similarity([0, 0], [1, 0]), 0.0)

    def test_rrf_combines_ranked_lists_and_deduplicates(self):
        first = _Item(1, "one")
        second = _Item(2, "two")
        third = _Item(3, "three")
        fused = reciprocal_rank_fusion([[first, second], [second, third]])
        self.assertEqual([item.pk for _, item in fused], [2, 1, 3])

    def test_lexical_score_prefers_exact_phrase(self):
        exact = _lexical_score("pink floyd", ["Pink Floyd - The Wall"])
        partial = _lexical_score("pink floyd", ["Pink artist, Floyd era"])
        self.assertGreater(exact, partial)

    def test_split_text_validates_overlap(self):
        with self.assertRaises(ValueError):
            MusicIndexingService.split_text("some text", chunk_size=100, overlap=100)
        self.assertTrue(MusicIndexingService.split_text("one two three", chunk_size=7, overlap=2))

    def test_mood_parser_detects_mood_and_activity(self):
        parsed = MoodContextParser.parse("برای ورزش یه موسیقی پرانرژی می‌خوام")
        self.assertEqual(parsed["mood"], "energetic")
        self.assertEqual(parsed["activity"], "workout")

    def test_mood_parser_does_not_assign_negated_mood(self):
        parsed = MoodContextParser.parse("موسیقی غمگین نمی‌خوام")
        self.assertIsNone(parsed["mood"])

    def test_generic_night_does_not_become_commute(self):
        parsed = MoodContextParser.parse("امشب بیرون می‌روم")
        self.assertIsNone(parsed["activity"])

    def test_scope_guard_accepts_music_description(self):
        result = MusicScopeGuard.classify("یه آهنگ با پیانو و ویولن معرفی کن")
        self.assertEqual(result["decision"], "in_scope")

    def test_scope_guard_accepts_standalone_instrument_keyword(self):
        result = MusicScopeGuard.classify("یه قطعه با ساز سنتور معرفی کن")
        self.assertEqual(result["decision"], "in_scope")

    def test_scope_guard_routes_copyright_to_human(self):
        result = MusicScopeGuard.classify("درباره حق نشر این آهنگ سؤال دارم")
        self.assertEqual(result["decision"], "needs_human")
        self.assertTrue(result["reason_code"])

    def test_scope_guard_rejects_unrelated_question(self):
        result = MusicScopeGuard.classify("چطور یک سرور DNS بسازم؟")
        self.assertEqual(result["decision"], "out_of_scope")
