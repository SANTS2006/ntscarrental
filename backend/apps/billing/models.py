"""What rental companies pay the platform for their plan. Nothing here touches a company's own rental money."""
from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel


class SubscriptionInvoice(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Awaiting payment"
        PAID = "paid", "Paid"
        VOID = "void", "Cancelled"

    class Method(models.TextChoices):
        MONIME = "monime", "Monime (online)"
        BANK = "bank_transfer", "Bank transfer"
        CASH = "cash", "Cash"
        MOBILE = "mobile_money", "Mobile money"
        OTHER = "other", "Other"

    number = models.CharField(max_length=30, unique=True)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+")
    plan = models.ForeignKey("tenants.SubscriptionPlan", on_delete=models.PROTECT, related_name="+")
    plan_name = models.CharField(max_length=80)  # as it was called when billed
    months = models.PositiveSmallIntegerField(default=1)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN, db_index=True)
    due_date = models.DateField()
    # Set when paid: the time actually bought, so paying early or late never loses or invents days.
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    method = models.CharField(max_length=14, choices=Method.choices, blank=True)
    external_reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"])]
        constraints = [
            models.UniqueConstraint(fields=["tenant"], condition=models.Q(status="open"),
                                    name="one_open_subscription_invoice"),
            models.CheckConstraint(condition=models.Q(amount__gt=0, months__gte=1), name="invoice_sane_values"),
        ]


class SubscriptionCheckout(UUIDModel, TimeStampedModel):
    """One Monime checkout for an invoice. Only a re-fetched, matching, completed session pays it."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Not completed"

    invoice = models.ForeignKey(SubscriptionInvoice, on_delete=models.PROTECT, related_name="checkouts")
    reference = models.CharField(max_length=40, unique=True)
    session_id = models.CharField(max_length=100, blank=True, db_index=True)
    redirect_url = models.URLField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)


class StoredFile(UUIDModel, TimeStampedModel):
    """Size of each file a company has stored, so its plan's storage limit can be applied."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="+", db_index=True)
    public_id = models.CharField(max_length=255, unique=True)
    size = models.PositiveBigIntegerField()


class PlatformWithdrawal(UUIDModel, TimeStampedModel):
    """Money the platform takes out of the subscription payments it has received. Separate from every company's own
    money: nothing here reads or changes a company's withdrawals. Rows are never deleted."""

    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        REVERSED = "reversed", "Reversed"

    reference = models.CharField(max_length=30, unique=True)
    currency = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_before = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=14)
    destination = models.CharField(max_length=150)
    external_reference = models.CharField(max_length=100, blank=True)
    purpose = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.COMPLETED, db_index=True)
    made_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reversed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=300, blank=True)
    idempotency_key = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="platform_withdrawal_positive"),
            models.UniqueConstraint(fields=["made_by", "idempotency_key"], condition=~models.Q(idempotency_key=""),
                                    name="platform_withdrawal_idem_unique"),
        ]
