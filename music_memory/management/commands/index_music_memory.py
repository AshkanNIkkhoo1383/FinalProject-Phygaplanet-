from django.core.management.base import BaseCommand, CommandError

from music_memory.services.memory_manager import MusicMemoryManager


class Command(BaseCommand):
    help = "Create or refresh DJ Austin semantic memories for published songs and knowledge documents."

    def add_arguments(self, parser):
        parser.add_argument("--all-songs", action="store_true", help="Index all published songs.")
        parser.add_argument("--knowledge", action="store_true", help="Index published knowledge documents.")
        parser.add_argument("--force", action="store_true", help="Rebuild vectors even when content has not changed.")

    def handle(self, *args, **options):
        all_songs = options["all_songs"]
        knowledge = options["knowledge"]
        if not all_songs and not knowledge:
            all_songs = True
            knowledge = True
        try:
            if all_songs:
                result = MusicMemoryManager.index_all_published_songs(force=options["force"])
                self.stdout.write(self.style.SUCCESS(
                    f"Songs indexed: {result['indexed']} | unchanged: {result['skipped']}"
                ))
            if knowledge:
                results = MusicMemoryManager.index_published_knowledge(force=options["force"])
                self.stdout.write(self.style.SUCCESS(
                    f"Knowledge documents indexed: {len(results)} | chunks: {sum(item['chunks'] for item in results)}"
                ))
        except Exception as exc:
            raise CommandError(f"Music memory indexing failed: {exc}") from exc
