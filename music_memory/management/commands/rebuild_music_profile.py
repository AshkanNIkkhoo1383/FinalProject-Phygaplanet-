from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from music_memory.services.recommendation import UserTasteService


class Command(BaseCommand):
    help = "Rebuild a user's music taste profile from recent play interactions."

    def add_arguments(self, parser):
        parser.add_argument("username", help="Username to rebuild profile for.")

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            user = User.objects.get(username=options["username"])
        except User.DoesNotExist as exc:
            raise CommandError("User not found.") from exc
        profile = UserTasteService.rebuild_from_interactions(user)
        self.stdout.write(self.style.SUCCESS(
            f"Music profile rebuilt for {user.username} at {profile.updated_at}."
        ))
