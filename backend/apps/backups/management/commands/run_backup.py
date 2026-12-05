from django.core.management.base import BaseCommand, CommandError

from apps.backups import services
from apps.backups.adapters import BackupError
from apps.backups.models import Backup


class Command(BaseCommand):
    help = "Take and verify a backup now (use from cron when Celery beat is not running)."

    def handle(self, **options):
        try:
            backup = services.execute(services.start(kind=Backup.Kind.MANUAL))
        except BackupError as exc:
            raise CommandError(str(exc))
        if backup.status != Backup.Status.VERIFIED:
            raise CommandError(f"Backup failed: {backup.error}")
        services.apply_retention()
        self.stdout.write(f"Verified backup {backup.pk} ({backup.size_bytes} bytes).")
