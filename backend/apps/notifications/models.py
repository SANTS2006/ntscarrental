from django.db import models

from apps.core.models import TenantScopedModel

CATEGORIES = [
    ("reservations", "Reservations"), ("requests", "Booking requests"), ("payments", "Payments and refunds"),
    ("rentals", "Handovers and returns"), ("maintenance", "Maintenance"), ("fleet", "Fleet"),
    ("staff", "Staff"), ("customers", "Customers"), ("reminders", "Reminders"),
]


class Notification(TenantScopedModel):
    """Always addressed to exactly one person; audiences are expanded when the event happens."""

    recipient = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=14, choices=CATEGORIES)
    title = models.CharField(max_length=140)
    body = models.CharField(max_length=400, blank=True)
    link = models.CharField(max_length=200, blank=True)  # path inside the web app
    dedupe_key = models.CharField(max_length=100, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "read_at", "-created_at"])]
        constraints = [models.UniqueConstraint(fields=["recipient", "dedupe_key"], condition=~models.Q(dedupe_key=""),
                                               name="notification_dedupe_per_recipient")]


class NotificationPreference(TenantScopedModel):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notification_preferences")
    category = models.CharField(max_length=14, choices=CATEGORIES)
    in_app = models.BooleanField(default=True)
    email = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "category"], name="preference_once_per_category")]
