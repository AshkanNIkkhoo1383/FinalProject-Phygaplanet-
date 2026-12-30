from django.core.management.base import BaseCommand, CommandError

from music_memory.services.memory_manager import MusicMemoryManager


class Command(BaseCommand):
    help = "Create or refresh DJ Austin semantic memories for published songs and knowledge documents."

    def add_arguments(self, parser):
        parser.add_argument("--all-songs", action="store_true", help="Index all published songs.")
        parser.add_argument(
            "--draft-songs",
            action="store_true",
            help="Index draft songs for the staff-only preview catalog.",
        )
        parser.add_argument("--knowledge", action="store_true", help="Index published knowledge documents.")
        parser.add_argument("--force", action="store_true", help="Rebuild vectors even when content has not changed.")

    def handle(self, *args, **options):
        all_songs = options["all_songs"]
        knowledge = options["knowledge"]
        draft_songs = options["draft_songs"]
        if not all_songs and not draft_songs and not knowledge:
            all_songs = True
            knowledge = True

        errors = []
        try:
            if all_songs:
                result = MusicMemoryManager.index_all_published_songs(
                    force=options["force"]
                )
                self.stdout.write(
                    "Songs indexed: "
                    f"{result['indexed']} | unchanged: {result['skipped']} | "
                    f"failed: {result['failed']} | total: {result['total']}"
                )
                errors.extend(result.get("errors", []))

            if draft_songs:
                result = MusicMemoryManager.index_draft_songs_for_preview(
                    force=options["force"]
                )
                self.stdout.write(
                    "Draft preview songs indexed: "
                    f"{result['indexed']} | unchanged: {result['skipped']} | "
                    f"failed: {result['failed']} | total: {result['total']}"
                )
                errors.extend(result.get("errors", []))

            if knowledge:
                results = MusicMemoryManager.index_published_knowledge(
                    force=options["force"]
                )
                failed_documents = [
                    item for item in results if item.get("failed")
                ]
                chunk_count = sum(item.get("chunks", 0) for item in results)
                self.stdout.write(
                    f"Knowledge documents processed: {len(results)} | "
                    f"chunks: {chunk_count} | failed documents: {len(failed_documents)}"
                )
                errors.extend(
                    f"Knowledge document {item['document_id']}: {item['error']}"
                    for item in failed_documents
                )
        except Exception as exc:
            raise CommandError(f"Music memory indexing failed: {exc}") from exc

        if errors:
            self.stderr.write(self.style.ERROR("Indexing completed with errors:"))
            for error in errors[:10]:
                self.stderr.write(f"- {error}")
            raise CommandError(
                "Some music memories could not be indexed. Successful records were kept; "
                "fix the reported issue and run the command again."
            )

        self.stdout.write(self.style.SUCCESS("Music memory indexing completed successfully."))
