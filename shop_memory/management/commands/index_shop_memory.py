from django.core.management.base import BaseCommand, CommandError

from shop_memory.models import ProductMemory
from shop_memory.rag.indexer import MemoryIndexer


class Command(BaseCommand):
    help = "Generate pending Shop Memory embeddings."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=16)
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Reset failed product memories to pending before indexing.",
        )
        parser.add_argument(
            "--force-reindex",
            action="store_true",
            help="Rebuild embeddings for all product memories and published chunks.",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        if not 1 <= batch_size <= 128:
            raise CommandError("batch-size must be between 1 and 128.")

        if options["retry_failed"]:
            ProductMemory.objects.filter(index_status="failed").update(
                index_status="pending"
            )

        total_products = 0
        total_chunks = 0
        failed_products = 0
        failed_chunks = 0
        skipped_chunks = 0
        errors = []
        excluded_chunk_ids = set()
        force_reindex = bool(options["force_reindex"])

        while True:
            result = MemoryIndexer.index_pending(
                batch_size=batch_size,
                force_reindex=force_reindex,
                exclude_chunk_ids=excluded_chunk_ids,
            )
            # A force pass uses keyset pagination internally. Subsequent
            # iterations use the normal pending-only query.
            force_reindex = False

            products = result.get("products", 0)
            chunks = result.get("chunks", 0)
            batch_failed_products = result.get("failed_products", 0)
            batch_failed_chunks = result.get("failed_chunks", 0)
            batch_skipped_chunks = result.get("skipped_chunks", 0)

            total_products += products
            total_chunks += chunks
            failed_products += batch_failed_products
            failed_chunks += batch_failed_chunks
            skipped_chunks += batch_skipped_chunks
            errors.extend(result.get("errors", []))

            excluded_chunk_ids.update(result.get("failed_chunk_ids", []))
            excluded_chunk_ids.update(result.get("skipped_chunk_ids", []))

            processed = (
                products + chunks + batch_failed_products
                + batch_failed_chunks + batch_skipped_chunks
            )
            if processed == 0:
                break

            self.stdout.write(
                f"Indexed products: {products}, chunks: {chunks}, "
                f"failed products: {batch_failed_products}, "
                f"failed chunks: {batch_failed_chunks}, "
                f"skipped empty chunks: {batch_skipped_chunks}"
            )

        summary = (
            f"Products indexed: {total_products}; "
            f"chunks indexed: {total_chunks}; "
            f"failed products: {failed_products}; "
            f"failed chunks: {failed_chunks}; "
            f"skipped empty chunks: {skipped_chunks}."
        )

        if failed_products or failed_chunks:
            detail = " | ".join(str(item) for item in errors[:5])
            self.stderr.write(self.style.ERROR("Indexing incomplete. " + summary))
            if detail:
                self.stderr.write(detail)
            raise CommandError(
                "Some embeddings failed. Correct the reported errors and "
                "run the command again; use --retry-failed for failed products."
            )

        self.stdout.write(self.style.SUCCESS("Indexing completed. " + summary))
