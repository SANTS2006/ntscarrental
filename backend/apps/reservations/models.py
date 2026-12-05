from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TenantScopedModel


class RentalExtra(TenantScopedModel):
    """Optional add-ons: equipment, additional driver, chauffeur, delivery/pickup, insurance cover..."""

    class Kind(models.TextChoices):
        EQUIPMENT = "equipment", "Equipment"
        DRIVER = "driver", "Additional driver / chauffeur"
        SERVICE = "service", "Service (delivery, pickup, fuel...)"
        INSURANCE = "insurance", "Insurance option"

    class Per(models.TextChoices):
        DAY = "per_day", "Per day"
        RENTAL = "per_rental", "Per rental"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.EQUIPMENT)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    charged = models.CharField(max_length=12, choices=Per.choices, default=Per.DAY)
    max_quantity = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint("tenant", Lower("name"), name="extra_unique_name_per_tenant"),
            models.CheckConstraint(condition=models.Q(price__gte=0, max_quantity__gte=1), name="extra_sane_values"),
        ]


class PricingRule(TenantScopedModel):
    """Percentage adjustments to the base rental price. Positive = surcharge, negative = discount."""

    class Kind(models.TextChoices):
        SEASONAL = "seasonal", "Seasonal (date range)"
        HOLIDAY = "holiday", "Holiday (date range)"
        WEEKEND = "weekend", "Weekend (Sat/Sun)"
        PROMO = "promo", "Promotion (date range)"
        LONG_TERM = "long_term", "Long-term discount (min days)"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    adjustment_percent = models.DecimalField(max_digits=6, decimal_places=2)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    min_days = models.PositiveSmallIntegerField(null=True, blank=True)
    category = models.ForeignKey("fleet.VehicleCategory", null=True, blank=True, on_delete=models.CASCADE,
                                 related_name="+")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [models.CheckConstraint(condition=models.Q(adjustment_percent__gte=-90,
                                                                 adjustment_percent__lte=300),
                                              name="pricingrule_percent_range")]


class Reservation(TenantScopedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        PAYMENT_PROCESSING = "payment_processing", "Payment processing"
        PAYMENT_CONFIRMED = "payment_confirmed", "Payment confirmed"
        CONFIRMED = "confirmed", "Reservation confirmed"
        AWAITING_COLLECTION = "awaiting_collection", "Awaiting vehicle collection"
        COLLECTED = "collected", "Vehicle collected"
        ACTIVE = "active", "Rental active"
        RETURN_PENDING = "return_pending", "Return pending"
        RETURNED = "returned", "Vehicle returned"
        INSPECTION_COMPLETED = "inspection_completed", "Inspection completed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"

    class Source(models.TextChoices):
        ONLINE = "online", "Online"
        WALK_IN = "walk_in", "Walk-in"
        QR = "qr", "QR catalogue"

    reference = models.CharField(max_length=24, unique=True)
    customer = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="reservations")
    vehicle = models.ForeignKey("fleet.Vehicle", on_delete=models.PROTECT, related_name="reservations")
    pickup_branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    return_branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.AWAITING_PAYMENT,
                              db_index=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.ONLINE)
    currency = models.CharField(max_length=3)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    deposit_amount = models.DecimalField(max_digits=12, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    deposit_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    extra_charges = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # added at return
    pricing_snapshot = models.JSONField()  # exact rules/amounts at booking time; never recalculated afterwards
    hold_expires_at = models.DateTimeField(null=True, blank=True)
    terms_version = models.CharField(max_length=20)
    terms_accepted_at = models.DateTimeField()
    driver_snapshot = models.JSONField(default=dict)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    idempotency_key = models.CharField(max_length=64, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"]), models.Index(fields=["tenant", "pickup_branch"]),
                   models.Index(fields=["customer", "-created_at"]), models.Index(fields=["status", "hold_expires_at"]),
                   models.Index(fields=["tenant", "created_at"]), models.Index(fields=["tenant", "start_at"])]
        constraints = [
            models.UniqueConstraint(fields=["customer", "idempotency_key"], condition=~models.Q(idempotency_key=""),
                                    name="reservation_idempotency_unique"),
            models.CheckConstraint(condition=models.Q(end_at__gt=models.F("start_at")),
                                   name="reservation_end_after_start"),
            models.CheckConstraint(condition=models.Q(total_amount__gte=0, deposit_amount__gte=0, amount_paid__gte=0),
                                   name="reservation_amounts_non_negative"),
        ]


class ReservationStatusHistory(TenantScopedModel):
    """Append-only trail of every status change."""

    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField(max_length=24, blank=True)
    to_status = models.CharField(max_length=24)
    changed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["created_at"]
