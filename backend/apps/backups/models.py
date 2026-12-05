from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel


class Backup(UUIDModel, TimeStampedModel):
    """Platform-wide (not tenant data). "verified" is the only status that means the backup can be relied on."""

    class Kind(models.TextChoices):
        MANUAL = "manual", "Manual"
        SCHEDULED = "scheduled", "Scheduled"
        PRE_RESTORE = "pre_restore", "Taken before a restore"

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        VERIFIED = "verified", "Verified"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Removed by retention"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING, db_index=True)
    database_engine = models.CharField(max_length=20)
    storage_key = models.CharField(max_length=200, blank=True)
    size_bytes = models.BigIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)  # of the encrypted file
    plain_sha256 = models.CharField(max_length=64, blank=True)  # of the dump before encryption
    key_fingerprint = models.CharField(max_length=12, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["status"], condition=models.Q(status="running"),
                                               name="only_one_backup_running")]


class Restore(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    backup = models.ForeignKey(Backup, on_delete=models.PROTECT, related_name="restores")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    target_label = models.CharField(max_length=200)  # host/database, never credentials
    safety_backup = models.ForeignKey(Backup, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
