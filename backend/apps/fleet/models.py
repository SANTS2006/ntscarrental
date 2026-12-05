from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TenantScopedModel

DEFAULT_CATEGORIES = ["Economy", "Compact", "Sedan", "SUV", "Luxury", "Executive", "Pickup", "Van", "Minibus",
                      "Bus", "4x4", "Electric"]


class VehicleCategory(TenantScopedModel):
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "vehicle categories"
        constraints = [models.UniqueConstraint("tenant", Lower("name"), name="vehicle_category_unique_name")]

    def __str__(self) -> str:
        return self.name


class Vehicle(TenantScopedModel):
    class Transmission(models.TextChoices):
        MANUAL = "manual", "Manual"
        AUTOMATIC = "automatic", "Automatic"

    class FuelType(models.TextChoices):
        PETROL = "petrol", "Petrol"
        DIESEL = "diesel", "Diesel"
        HYBRID = "hybrid", "Hybrid"
        ELECTRIC = "electric", "Electric"
        LPG = "lpg", "LPG"

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        PENDING_CONFIRMATION = "pending_confirmation", "Pending confirmation"
        RENTED = "rented", "Currently rented"
        MAINTENANCE = "maintenance", "Under maintenance"
        DAMAGED = "damaged", "Damaged"
        INACTIVE = "inactive", "Inactive"
        AWAITING_INSPECTION = "awaiting_inspection", "Awaiting inspection"

    # Never offered for new bookings, whatever the dates. The other statuses are date-driven by blocks.
    UNBOOKABLE = (Status.MAINTENANCE, Status.DAMAGED, Status.INACTIVE, Status.AWAITING_INSPECTION)
    # Statuses a person may set by hand; the rest are driven by the reservation/rental workflow.
    MANUAL_STATUSES = (Status.AVAILABLE, Status.MAINTENANCE, Status.DAMAGED, Status.INACTIVE,
                       Status.AWAITING_INSPECTION)

    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="vehicles")
    category = models.ForeignKey(VehicleCategory, on_delete=models.PROTECT, related_name="vehicles")
    name = models.CharField(max_length=120)
    manufacturer = models.CharField(max_length=60)
    model = models.CharField(max_length=60)
    year = models.PositiveSmallIntegerField()
    registration_number = models.CharField(max_length=20)
    vin = models.CharField("VIN / chassis number", max_length=30, blank=True)
    description = models.TextField(blank=True, max_length=4000)
    color = models.CharField(max_length=30, blank=True)
    seats = models.PositiveSmallIntegerField()
    doors = models.PositiveSmallIntegerField(default=4)
    transmission = models.CharField(max_length=10, choices=Transmission.choices)
    fuel_type = models.CharField(max_length=10, choices=FuelType.choices)
    engine_capacity_cc = models.PositiveIntegerField(null=True, blank=True)
    has_air_conditioning = models.BooleanField(default=True)
    mileage_km = models.PositiveIntegerField(default=0)
    included_km_per_day = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    fuel_tank_litres = models.PositiveSmallIntegerField(null=True, blank=True)

    daily_rate = models.DecimalField(max_digits=12, decimal_places=2)
    weekly_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    monthly_rate = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    security_deposit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    extra_mileage_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    late_return_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    status = models.CharField(max_length=24, choices=Status.choices, default=Status.AVAILABLE, db_index=True)

    insurer = models.CharField(max_length=80, blank=True)
    insurance_policy_number = models.CharField(max_length=60, blank=True)
    insurance_expiry = models.DateField(null=True, blank=True)
    roadworthiness_expiry = models.DateField(null=True, blank=True)
    registration_expiry = models.DateField(null=True, blank=True)
    next_service_date = models.DateField(null=True, blank=True)
    next_service_mileage = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["tenant", "status"]), models.Index(fields=["tenant", "branch"]),
                   models.Index(fields=["tenant", "category"])]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "registration_number"], name="vehicle_reg_unique_per_tenant"),
            models.UniqueConstraint(fields=["tenant", "vin"], condition=~models.Q(vin=""),
                                    name="vehicle_vin_unique_per_tenant"),
            models.CheckConstraint(condition=models.Q(daily_rate__gt=0), name="vehicle_daily_rate_positive"),
            models.CheckConstraint(condition=models.Q(security_deposit__gte=0, extra_mileage_charge__gte=0,
                                                      late_return_charge__gte=0), name="vehicle_charges_non_negative"),
            models.CheckConstraint(condition=models.Q(seats__gte=1, doors__gte=1, year__gte=1980),
                                   name="vehicle_basic_sanity"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.registration_number})"


class VehicleTransfer(TenantScopedModel):
    """Immutable record of a vehicle moving between branches."""

    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="transfers")
    from_branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    to_branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    transferred_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]


class VehicleBlock(TenantScopedModel):
    """A period in which a vehicle cannot be rented: reservation, rental, hold, maintenance...

    Overlap protection is layered: the service takes a row lock on the vehicle and checks for overlaps, and
    on PostgreSQL an exclusion constraint (migration 0002) rejects overlapping active blocks outright.
    """

    class Kind(models.TextChoices):
        RESERVATION = "reservation", "Reservation"
        RENTAL = "rental", "Active rental"
        HOLD = "hold", "Unpaid checkout hold"
        MAINTENANCE = "maintenance", "Maintenance"
        OTHER = "other", "Other restriction"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="blocks")
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    kind = models.CharField(max_length=12, choices=Kind.choices)
    reference_id = models.UUIDField(null=True, blank=True, help_text="Reservation/maintenance record id")
    note = models.CharField(max_length=300, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Holds only: when the hold lapses")
    released_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["start_at"]
        indexes = [models.Index(fields=["vehicle", "start_at", "end_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(end_at__gt=models.F("start_at")),
                                              name="vehicleblock_end_after_start")]


class VehicleImage(TenantScopedModel):
    class Kind(models.TextChoices):
        EXTERIOR = "exterior", "Exterior"
        INTERIOR = "interior", "Interior"
        OTHER = "other", "Other"

    MAX_PER_VEHICLE = 12

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="images")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.EXTERIOR)
    public_id = models.CharField(max_length=300, unique=True)  # Cloudinary asset id
    url = models.URLField(max_length=500)
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-is_primary", "sort_order", "created_at"]
        constraints = [models.UniqueConstraint(fields=["vehicle"], condition=models.Q(is_primary=True),
                                               name="vehicle_single_primary_image")]
