"""Backup, verification, retention and restore.

A backup is "verified" only after: dump -> encrypt -> upload -> download again -> checksum matches ->
decrypts -> checksum of the dump matches -> the database tool can read it. Anything else is "failed".
"""
import logging
import tempfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.core.email import send_templated

from . import adapters, crypto
from .adapters import BackupError
from .models import Backup, Restore

logger = logging.getLogger(__name__)
STALE_AFTER = timedelta(hours=6)


def readiness() -> list[str]:
    """What is missing before backups can run (empty = ready)."""
    problems = []
    if not adapters.storage_configured():
        problems.append("Cloudflare R2 credentials are not set.")
    if len(settings.BACKUP_ENCRYPTION_KEY or "") < crypto.MIN_SECRET:
        problems.append(f"BACKUP_ENCRYPTION_KEY must be at least {crypto.MIN_SECRET} characters.")
    return problems


def start(*, kind: str, user=None) -> Backup:
    """Claim the single running slot. A run that has been silent for hours is marked failed first."""
    Backup.objects.filter(status=Backup.Status.RUNNING, created_at__lt=timezone.now() - STALE_AFTER).update(
        status=Backup.Status.FAILED, error="Did not finish.", finished_at=timezone.now())
    try:
        with transaction.atomic():
            return Backup.objects.create(kind=kind, created_by=user, database_engine=adapters.engine())
    except IntegrityError:
        raise BackupError("Another backup is already running.")


def execute(backup: Backup) -> Backup:
    """Run a claimed backup to verified or failed. Never raises for an operational failure."""
    try:
        if problems := readiness():
            raise BackupError(" ".join(problems))
        storage = adapters.get_storage()
        with tempfile.TemporaryDirectory() as work:  # plaintext dumps never outlive this block
            dump, sealed = Path(work) / "dump", Path(work) / "dump.enc"
            adapters.dump(dump)
            backup.plain_sha256 = crypto.sha256_file(dump)
            crypto.encrypt_file(dump, sealed, settings.BACKUP_ENCRYPTION_KEY)
            backup.sha256, backup.size_bytes = crypto.sha256_file(sealed), sealed.stat().st_size
            backup.key_fingerprint = crypto.fingerprint(settings.BACKUP_ENCRYPTION_KEY)
            backup.storage_key = f"backups/{timezone.now():%Y/%m}/{timezone.now():%Y%m%dT%H%M%SZ}-{backup.pk}.enc"
            storage.put(sealed, backup.storage_key)
            dump.unlink()
            sealed.unlink()
            _fetch_and_check(backup, Path(work), storage)
        backup.status, backup.verified_at = Backup.Status.VERIFIED, timezone.now()
    except Exception as exc:  # recorded and reported, whatever went wrong
        logger.exception("Backup %s failed", backup.pk)
        backup.status = Backup.Status.FAILED
        backup.error = (str(exc) if isinstance(exc, (BackupError, crypto.CryptoError)) else
                        f"Unexpected error: {exc.__class__.__name__}")[:500]
    backup.finished_at = timezone.now()
    backup.save()
    audit.record(f"backup.{backup.status}", user=backup.created_by, resource=backup,
                 metadata={"kind": backup.kind, "error": backup.error})
    if backup.status == Backup.Status.FAILED:
        notify_failure(f"A {backup.get_kind_display().lower()} backup failed", backup.error, f"backup-failed:{backup.pk}")
    return backup


def _fetch_and_check(backup: Backup, work: Path, storage) -> Path:
    """Download from storage and prove integrity end to end. Returns the decrypted dump path."""
    sealed, dump = work / "check.enc", work / "check.dump"
    storage.get(backup.storage_key, sealed)
    if crypto.sha256_file(sealed) != backup.sha256:
        raise BackupError("The stored file does not match what was uploaded.")
    crypto.decrypt_file(sealed, dump, settings.BACKUP_ENCRYPTION_KEY)
    if crypto.sha256_file(dump) != backup.plain_sha256:
        raise BackupError("The decrypted dump does not match the original.")
    adapters.check_dump(dump, backup.database_engine)
    return dump


def reverify(backup: Backup, *, user=None) -> Backup:
    """Recovery drill: check that an existing backup can still be fetched, decrypted and read."""
    if backup.status not in (Backup.Status.VERIFIED, Backup.Status.FAILED) or not backup.storage_key:
        raise BackupError("There is no stored file to verify.")
    try:
        with tempfile.TemporaryDirectory() as work:
            _fetch_and_check(backup, Path(work), adapters.get_storage())
        backup.status, backup.verified_at, backup.error = Backup.Status.VERIFIED, timezone.now(), ""
    except Exception as exc:
        backup.status = Backup.Status.FAILED
        backup.error = str(exc)[:500] if isinstance(exc, (BackupError, crypto.CryptoError)) else "Verification error."
        notify_failure("A stored backup failed verification", backup.error, f"backup-verify:{backup.pk}")
    backup.save()
    audit.record("backup.reverified", user=user, resource=backup, metadata={"result": backup.status})
    return backup


def apply_retention(now=None) -> int:
    """Remove files older than the retention period, but never the newest verified backup."""
    now = now or timezone.now()
    newest = Backup.objects.filter(status=Backup.Status.VERIFIED).order_by("-created_at").first()
    old = Backup.objects.filter(created_at__lt=now - timedelta(days=settings.BACKUP_RETENTION_DAYS),
                                status__in=[Backup.Status.VERIFIED, Backup.Status.FAILED]).exclude(storage_key="")
    if newest:
        old = old.exclude(pk=newest.pk)
    removed = 0
    for backup in old:
        try:
            adapters.get_storage().delete(backup.storage_key)
        except Exception:
            logger.warning("Retention could not delete %s", backup.storage_key)
            continue
        backup.status, backup.storage_key = Backup.Status.EXPIRED, ""
        backup.save(update_fields=["status", "storage_key", "updated_at"])
        audit.record("backup.expired", resource=backup)
        removed += 1
    return removed


def scheduled_run() -> str:
    try:
        backup = execute(start(kind=Backup.Kind.SCHEDULED))
    except BackupError as exc:
        notify_failure("The scheduled backup did not start", str(exc), f"backup-skip:{timezone.now():%Y%m%d%H}")
        return "skipped"
    if backup.status == Backup.Status.VERIFIED:
        apply_retention()  # only ever prune after a fresh good backup exists
    return backup.status


def target_label(target: str, kind: str) -> str:
    if kind == "postgresql":
        parts = urlsplit(target)
        return f"{parts.hostname}/{parts.path.strip('/')}"[:200]
    return Path(target).name[:200]


def restore(backup: Backup, *, target: str, user=None, take_safety_backup: bool = True) -> Restore:
    """Restore into `target`, which must NOT be the live database."""
    if backup.status != Backup.Status.VERIFIED:
        raise BackupError("Only a verified backup can be restored.")
    if not target:
        raise BackupError("No restore target is configured (RESTORE_DATABASE_URL).")
    if adapters.target_is_live(target, backup.database_engine):
        raise BackupError("Refusing to restore over the live database. Restore into a separate database, check it, "
                          "then point the application at it.")
    if Restore.objects.filter(status=Restore.Status.RUNNING, created_at__gt=timezone.now() - STALE_AFTER).exists():
        raise BackupError("A restore is already running.")
    safety = None
    if take_safety_backup:  # preserve the current state before anyone switches databases
        safety = execute(start(kind=Backup.Kind.PRE_RESTORE, user=user))
        if safety.status != Backup.Status.VERIFIED:
            raise BackupError(f"The safety backup failed, so nothing was restored: {safety.error}")
    record = Restore.objects.create(backup=backup, requested_by=user, safety_backup=safety,
                                    target_label=target_label(target, backup.database_engine))
    audit.record("restore.started", user=user, resource=record, metadata={"backup": str(backup.pk),
                                                                         "target": record.target_label})
    try:
        with tempfile.TemporaryDirectory() as work:
            dump = _fetch_and_check(backup, Path(work), adapters.get_storage())  # verify again right before use
            adapters.restore(dump, target, backup.database_engine)
        record.status = Restore.Status.SUCCEEDED
    except Exception as exc:
        logger.exception("Restore %s failed", record.pk)
        record.status = Restore.Status.FAILED
        record.error = (str(exc) if isinstance(exc, (BackupError, crypto.CryptoError)) else
                        f"Unexpected error: {exc.__class__.__name__}")[:500]
        notify_failure("A restore failed", record.error, f"restore:{record.pk}")
    record.finished_at = timezone.now()
    record.save()
    audit.record(f"restore.{record.status}", user=user, resource=record, metadata={"error": record.error})
    return record


def notify_failure(subject: str, detail: str, dedupe_key: str) -> None:
    for admin in User.objects.filter(role=Role.PLATFORM_ADMIN, is_active=True, can_manage_backups=True):
        send_templated(to=admin.email, subject=subject, heading=subject, paragraphs=[detail or "See the backup history."],
                       dedupe_key=f"{dedupe_key}:{admin.pk}")
