"""What customers tell a rental company: reviews of completed rentals, and support tickets."""
from django.db import models

from apps.core.models import TenantScopedModel, TimeStampedModel, UUIDModel


class Review(TenantScopedModel):
    reservation = models.OneToOneField("reservations.Reservation", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(blank=True, max_length=2000)
    is_published = models.BooleanField(default=True)
    reply = models.TextField(blank=True, max_length=2000)
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "is_published", "-created_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5),
                                              name="review_rating_range")]


class SupportTicket(TenantScopedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Waiting for the company"
        ANSWERED = "answered", "Answered"
        CLOSED = "closed", "Closed"

    reference = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    reservation = models.ForeignKey("reservations.Reservation", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    subject = models.CharField(max_length=150)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN, db_index=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["tenant", "status", "-updated_at"])]


class TicketMessage(TenantScopedModel):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    from_staff = models.BooleanField(default=False)
    body = models.TextField(max_length=3000)

    class Meta:
        ordering = ["created_at"]


class SiteFeedback(UUIDModel, TimeStampedModel):
    """What a visitor tells us about a website. No tenant means the main platform website.

    Feedback about a company's website is seen by that company's administrators and by the platform administrator.
    """

    tenant = models.ForeignKey("tenants.Tenant", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    rating = models.PositiveSmallIntegerField()
    message = models.TextField(max_length=2000)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "read_at", "-created_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5),
                                              name="site_feedback_rating_range")]
