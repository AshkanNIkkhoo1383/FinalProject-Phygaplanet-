from django.core.management.base import BaseCommand
from music_memory.services.memory_manager import MusicMemoryManager


class Command(BaseCommand):
    help = "Reclassify song memory rows by access frequency. Does not delete songs."

    def handle(self, *args, **options):
        result = MusicMemoryManager.rebalance_song_memory_levels()
        self.stdout.write(self.style.SUCCESS(f"Updated {result['updated']} song-memory rows."))
