from django.db import models

from apps.core.models import TenantScopedModel


class Payment(TenantScopedModel):
    """One attempt/record of money received for a reservation. Rows are never deleted."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    class Method(models.TextChoices):
        MONIME = "monime", "Monime (mobile money / card)"
        CASH = "cash", "Cash"
        MOBILE_MONEY_OFFLINE = "mobile_money_office", "Mobile money at the office"
        OTHER = "other", "Other (configured offline method)"

    reference = models.CharField(max_length=30, unique=True)
    reservation = models.ForeignKey("reservations.Reservation", on_delete=models.PROTECT, related_name="payments")
    customer = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=24, choices=Method.choices)
    is_gateway = models.BooleanField(default=False)  # gateway-verified vs recorded by staff
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    currency = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    rental_part = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    deposit_part = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gateway_session_id = models.CharField(max_length=100, blank=True)
    redirect_url = models.URLField(max_length=1000, blank=True)
    external_reference = models.CharField(max_length=100, blank=True)  # cashier's receipt/transaction number
    idempotency_key = models.CharField(max_length=64, blank=True)
    recorded_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notes = models.CharField(max_length=300, blank=True)
    failure_reason = models.CharField(max_length=200, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    shift = models.ForeignKey("payments.CashierShift", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="payments")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"]), models.Index(fields=["reservation", "status"]),
                   models.Index(fields=["tenant", "paid_at"]), models.Index(fields=["recorded_by", "created_at"])]
        constraints = [
            models.UniqueConstraint(fields=["gateway_session_id"], condition=~models.Q(gateway_session_id=""),
                                    name="payment_gateway_session_unique"),
            models.UniqueConstraint(fields=["tenant", "recorded_by", "idempotency_key"],
                                    condition=~models.Q(idempotency_key=""), name="payment_staff_idem_unique"),
            models.CheckConstraint(condition=models.Q(amount__gt=0, refunded_amount__gte=0), name="payment_amounts_valid"),
        ]


class PaymentWebhook(models.Model):  # gateway-level, not tenant-bound
    """Every verified gateway event, stored once. The unique event id gives replay protection."""

    id = models.BigAutoField(primary_key=True)
    event_id = models.CharField(max_length=100, unique=True)
    event_name = models.CharField(max_length=60)
    object_id = models.CharField(max_length=100, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    outcome = models.CharField(max_length=200, blank=True)


class Receipt(TenantScopedModel):
    """Immutable proof of a successful payment; content is a snapshot taken at payment time."""

    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="receipt")
    number = models.CharField(max_length=30)
    content = models.JSONField()
    emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "number"], name="receipt_number_unique_per_tenant")]
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            update = kwargs.get("update_fields")
            if update is None or set(update) - {"emailed_at", "updated_at"}:
                raise ValueError("Receipts are immutable.")
        super().save(*args, **kwargs)


class Counter(models.Model):
    """Gap-free per-company sequence (receipt numbers)."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=30)
    value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "name"], name="counter_unique")]


class Refund(TenantScopedModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        PROCESSED = "processed", "Processed"

    class Kind(models.TextChoices):
        PAYMENT = "payment", "Payment refund"
        DEPOSIT = "deposit", "Security deposit refund"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.PAYMENT)
    # set when processed: the part that was rental money (only this reduces revenue)
    rental_portion = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    requested_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    decided_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    processed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    external_reference = models.CharField(max_length=100, blank=True)  # how/where the money was returned
    idempotency_key = models.CharField(max_length=64, blank=True)
    system_generated = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status", "updated_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="refund_amount_positive"),
            models.UniqueConstraint(fields=["tenant", "requested_by", "idempotency_key"],
                                    condition=~models.Q(idempotency_key=""), name="refund_idem_unique"),
        ]


class CashierShift(TenantScopedModel):
    cashier = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="shifts")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    opened_at = models.DateTimeField()
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2)
    closed_at = models.DateTimeField(null=True, blank=True)
    expected_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    actual_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    variance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["cashier"], condition=models.Q(closed_at__isnull=True),
                                    name="one_open_shift_per_cashier"),
            models.CheckConstraint(condition=models.Q(opening_balance__gte=0), name="shift_opening_non_negative"),
        ]


class ShiftEntry(TenantScopedModel):
    """Authorised cash movement other than a customer payment."""

    class Type(models.TextChoices):
        ADD = "adjustment_in", "Cash added"
        REMOVE = "adjustment_out", "Cash removed"
        REFUND = "cash_refund", "Cash refund paid out"

    shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, related_name="entries")
    entry_type = models.CharField(max_length=16, choices=Type.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=300)
    authorised_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    refund = models.OneToOneField(Refund, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="shift_entry_positive")]


class Withdrawal(TenantScopedModel):
    """Money the company takes out of what customers paid to the system. A record of a payout made outside the
    system (bank, mobile money or cash); the system never moves money itself. Rows are never deleted."""

    class Method(models.TextChoices):
        BANK = "bank", "Bank transfer"
        MOBILE_MONEY = "mobile_money", "Mobile money"
        CASH = "cash", "Cash"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        REVERSED = "reversed", "Reversed"

    reference = models.CharField(max_length=30, unique=True)
    currency = models.CharField(max_length=3)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_before = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=14, choices=Method.choices)
    destination = models.CharField(max_length=150)  # account / phone number / who received the cash
    external_reference = models.CharField(max_length=100, blank=True)  # bank or mobile money transaction id
    purpose = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.COMPLETED, db_index=True)
    made_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reversed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=300, blank=True)
    idempotency_key = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status", "created_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="withdrawal_amount_positive"),
            models.UniqueConstraint(fields=["tenant", "made_by", "idempotency_key"],
                                    condition=~models.Q(idempotency_key=""), name="withdrawal_idem_unique"),
        ]


class TenantMonimeConfig(models.Model):
    """A company's own Monime space. Secrets are stored encrypted and are never returned by any endpoint."""

    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE, related_name="monime")
    space_id = models.CharField(max_length=100)
    access_token_enc = models.TextField()
    webhook_secret_enc = models.TextField(blank=True)
    amount_unit = models.CharField(max_length=5, default="minor")
    updated_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    rotated_at = models.DateTimeField(null=True, blank=True)
