from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User
from apps.audit import services as audit


class Command(BaseCommand):
    help = "Grant or revoke backup access for a platform administrator (only possible on the server)."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--revoke", action="store_true")

    def handle(self, email, revoke, **options):
        user = User.objects.filter(email__iexact=email, role=Role.PLATFORM_ADMIN).first()
        if user is None:
            raise CommandError("No platform administrator has that email.")
        user.can_manage_backups = not revoke
        user.save(update_fields=["can_manage_backups", "updated_at"])
        audit.record("backup.access_revoked" if revoke else "backup.access_granted", resource=user)
        self.stdout.write(f"Backup access {'revoked from' if revoke else 'granted to'} {user.email}.")
