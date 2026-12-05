from django.db import models

from apps.core.models import TenantScopedModel


class ImmutableRecord(TenantScopedModel):
    """Records that are evidence: once written they cannot be edited (except explicitly listed fields)."""

    MUTABLE: tuple = ()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            fields = kwargs.get("update_fields")
            if fields is None or set(fields) - set(self.MUTABLE) - {"updated_at"}:
                raise ValueError(f"{self.__class__.__name__} records cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError(f"{self.__class__.__name__} records cannot be deleted.")


class RentalAgreement(ImmutableRecord):
    class Status(models.TextChoices):
        ISSUED = "issued", "Issued"
        SIGNED = "signed", "Signed by customer"
        VOID = "void", "Void"

    MUTABLE = ("status",)

    reservation = models.OneToOneField("reservations.Reservation", on_delete=models.PROTECT, related_name="agreement")
    number = models.CharField(max_length=30)
    content = models.JSONField()
    content_hash = models.CharField(max_length=64)  # SHA-256 of the canonical content
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ISSUED)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "number"], name="agreement_number_unique")]


class AgreementSignature(ImmutableRecord):
    agreement = models.ForeignKey(RentalAgreement, on_delete=models.PROTECT, related_name="signatures")
    signer = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=10)  # "customer" | "company"
    typed_name = models.CharField(max_length=150)
    content_hash = models.CharField(max_length=64)  # what exactly was signed
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["agreement", "role"], name="one_signature_per_role")]


class VehicleHandover(ImmutableRecord):
    reservation = models.OneToOneField("reservations.Reservation", on_delete=models.PROTECT, related_name="handover")
    performed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    identity_verified = models.BooleanField()
    licence_verified = models.BooleanField()
    mileage_km = models.PositiveIntegerField()
    fuel_level = models.PositiveSmallIntegerField(help_text="Eighths of a tank, 0-8")
    existing_damage = models.JSONField(default=list)  # [{"area": "...", "description": "..."}]
    accessories = models.JSONField(default=list)
    notes = models.TextField(blank=True, max_length=2000)
    customer_ack_name = models.CharField(max_length=150)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(fuel_level__lte=8), name="handover_fuel_range")]


class VehicleReturn(ImmutableRecord):
    reservation = models.OneToOneField("reservations.Reservation", on_delete=models.PROTECT, related_name="vehicle_return")
    performed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    returned_at = models.DateTimeField()
    mileage_km = models.PositiveIntegerField()
    fuel_level = models.PositiveSmallIntegerField()
    exterior_notes = models.TextField(blank=True, max_length=2000)
    interior_notes = models.TextField(blank=True, max_length=2000)
    new_damage = models.JSONField(default=list)
    charges = models.JSONField(default=list)  # [{"type","label","amount"}]
    total_charges = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(fuel_level__lte=8), name="return_fuel_range")]


class ReturnInspection(ImmutableRecord):
    """Sign-off after return; a failed inspection keeps the vehicle out of service (details expand in Phase 11)."""

    reservation = models.OneToOneField("reservations.Reservation", on_delete=models.PROTECT, related_name="inspection")
    performed_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    passed = models.BooleanField()
    notes = models.TextField(blank=True, max_length=2000)


class InspectionPhoto(ImmutableRecord):
    """Condition evidence. Stored privately; viewed only through short-lived signed links."""

    class Stage(models.TextChoices):
        HANDOVER = "handover", "At handover"
        RETURN = "return", "At return"

    MAX_PER_STAGE = 20

    reservation = models.ForeignKey("reservations.Reservation", on_delete=models.PROTECT, related_name="photos")
    stage = models.CharField(max_length=10, choices=Stage.choices)
    public_id = models.CharField(max_length=300, unique=True)
    file_format = models.CharField(max_length=8)
    caption = models.CharField(max_length=200, blank=True)
    uploaded_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]


class DamageRecord(TenantScopedModel):
    class Severity(models.TextChoices):
        MINOR = "minor", "Minor"
        MODERATE = "moderate", "Moderate"
        SEVERE = "severe", "Severe"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        REPAIRED = "repaired", "Repaired"
        WAIVED = "waived", "Waived"

    vehicle = models.ForeignKey("fleet.Vehicle", on_delete=models.PROTECT, related_name="damages")
    reservation = models.ForeignKey("reservations.Reservation", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="damages")
    found_at = models.CharField(max_length=10)  # "handover" = pre-existing, "return" = new on this rental
    area = models.CharField(max_length=80)
    description = models.CharField(max_length=300)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.MINOR)
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    repair_notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class DepositEntry(ImmutableRecord):
    """One line of a rental's security-deposit ledger. Deposits are a liability, never ordinary income."""

    class Type(models.TextChoices):
        COLLECTED = "collected", "Collected"
        DEDUCTION = "deduction", "Deduction"
        REFUND = "refund", "Refunded to customer"
        REVERSAL = "reversal", "Deduction reversed"

    reservation = models.ForeignKey("reservations.Reservation", on_delete=models.PROTECT, related_name="deposit_entries")
    entry_type = models.CharField(max_length=10, choices=Type.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=300)
    applied_to_charges = models.BooleanField(default=False)  # deduction used to settle return charges
    damage = models.ForeignKey(DamageRecord, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    evidence = models.JSONField(default=list)  # inspection photo ids
    payment = models.ForeignKey("payments.Payment", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by")
    recorded_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["tenant", "created_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="deposit_entry_positive")]


class DepositDispute(TenantScopedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        UPHELD = "upheld", "Upheld (deduction reversed)"
        REJECTED = "rejected", "Rejected"

    entry = models.ForeignKey(DepositEntry, on_delete=models.PROTECT, related_name="disputes")
    customer = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    message = models.CharField(max_length=1000)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    resolution = models.CharField(max_length=1000, blank=True)
    resolved_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["entry"], condition=models.Q(status="open"),
                                               name="one_open_dispute_per_entry")]
