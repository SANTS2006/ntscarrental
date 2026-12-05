from django.db import models

from apps.core.models import TenantScopedModel


class ReportSchedule(TenantScopedModel):
    """"Email me this report": always sent to the owner's own account address, never to a typed-in one."""

    class Frequency(models.TextChoices):
        DAILY = "daily", "Daily (yesterday)"
        WEEKLY = "weekly", "Weekly (last Monday to Sunday)"
        MONTHLY = "monthly", "Monthly (last month)"

    class Format(models.TextChoices):
        PDF = "pdf", "PDF"
        CSV = "csv", "CSV"

    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="report_schedules")
    report = models.CharField(max_length=40)
    frequency = models.CharField(max_length=7, choices=Frequency.choices)
    format = models.CharField(max_length=3, choices=Format.choices, default=Format.PDF)
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    last_period_end = models.DateField()  # the newest period already handled
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["created_at"]
