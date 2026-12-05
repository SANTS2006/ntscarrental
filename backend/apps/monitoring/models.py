"""The system's own error list and request counts. No user data is kept: no messages, bodies, query strings,
headers or addresses."""
from django.db import models


class ErrorEvent(models.Model):
    """One kind of failure, counted. Kept by type and code location."""

    fingerprint = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=120)
    source = models.CharField(max_length=120)  # logger name
    location = models.CharField(max_length=300, blank=True)
    method = models.CharField(max_length=8, blank=True)
    path = models.CharField(max_length=200, blank=True)  # ids and tokens replaced
    trace = models.TextField(blank=True)  # file, line and function names only
    count = models.PositiveIntegerField(default=1)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()
    resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["resolved", "-last_seen"]


class RequestStat(models.Model):
    """API requests in one hour, by status class (2 = success, 4 = refused, 5 = failed)."""

    hour = models.DateTimeField()
    status_class = models.PositiveSmallIntegerField()
    count = models.PositiveIntegerField(default=0)
    total_ms = models.PositiveBigIntegerField(default=0)
    slowest_ms = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["hour", "status_class"], name="one_stat_per_hour_and_class")]
