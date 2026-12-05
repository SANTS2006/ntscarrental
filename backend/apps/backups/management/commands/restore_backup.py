from django.core.management.base import BaseCommand, CommandError

from apps.backups import services
from apps.backups.adapters import BackupError
from apps.backups.models import Backup, Restore


class Command(BaseCommand):
    help = "Restore a verified backup into a SEPARATE database. The live database is always refused."

    def add_arguments(self, parser):
        parser.add_argument("backup_id")
        parser.add_argument("--target-env", default="RESTORE_DATABASE_URL",
                            help="Name of the environment variable holding the target (keeps passwords off the command line)")
        parser.add_argument("--skip-safety-backup", action="store_true", help="Only if the live database is unreadable")
        parser.add_argument("--confirm", required=True, help="Type: RESTORE <first 8 characters of the backup id>")

    def handle(self, backup_id, target_env, skip_safety_backup, confirm, **options):
        import os

        from django.conf import settings

        backup = Backup.objects.filter(pk=backup_id).first()
        if backup is None:
            raise CommandError("No such backup.")
        if confirm != f"RESTORE {str(backup.pk)[:8]}":
            raise CommandError(f"Confirmation must be exactly: RESTORE {str(backup.pk)[:8]}")
        target = os.environ.get(target_env) or (settings.RESTORE_DATABASE_URL if target_env == "RESTORE_DATABASE_URL" else "")
        try:
            record = services.restore(backup, target=target, take_safety_backup=not skip_safety_backup)
        except BackupError as exc:
            raise CommandError(str(exc))
        if record.status != Restore.Status.SUCCEEDED:
            raise CommandError(f"Restore failed: {record.error}")
        self.stdout.write(f"Restored into {record.target_label}. Check it before pointing the application at it.")
