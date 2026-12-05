from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TenantScopedModel

DEFAULT_TYPES = ["Routine maintenance", "Oil change", "Tyre replacement", "Brake servicing", "Engine repair",
                 "Accident repair", "Electrical repair", "General inspection", "Vehicle cleaning", "Other"]


class MaintenanceType(TenantScopedModel):
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint("tenant", Lower("name"), name="maintenance_type_unique_name")]


class MaintenanceRecord(TenantScopedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    vehicle = models.ForeignKey("fleet.Vehicle", on_delete=models.PROTECT, related_name="maintenance_records")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="+")
    maintenance_type = models.ForeignKey(MaintenanceType, on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=1000)
    service_provider = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()  # planned end; the vehicle is blocked for this window
    completed_at = models.DateTimeField(null=True, blank=True)
    mileage_km = models.PositiveIntegerField(null=True, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    next_service_date = models.DateField(null=True, blank=True)
    next_service_mileage = models.PositiveIntegerField(null=True, blank=True)
    assigned_to = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    damage = models.ForeignKey("rentals.DamageRecord", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")
    block = models.ForeignKey("fleet.VehicleBlock", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notes = models.TextField(blank=True, max_length=2000)

    class Meta:
        ordering = ["-start_at"]


class Expense(TenantScopedModel):
    """Money spent. Never deleted or rewritten: mistakes are voided and re-entered."""

    class Category(models.TextChoices):
        FUEL = "fuel", "Fuel"
        MAINTENANCE = "maintenance", "Maintenance"
        REPAIRS = "repairs", "Repairs"
        SPARE_PARTS = "spare_parts", "Spare parts"
        INSURANCE = "insurance", "Insurance"
        REGISTRATION = "registration", "Registration and licensing"
        OPERATING = "operating", "Other operating cost"

    vehicle = models.ForeignKey("fleet.Vehicle", null=True, blank=True, on_delete=models.PROTECT, related_name="expenses")
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    category = models.CharField(max_length=14, choices=Category.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    expense_date = models.DateField()
    description = models.CharField(max_length=300)
    vendor = models.CharField(max_length=120, blank=True)
    maintenance = models.OneToOneField(MaintenanceRecord, null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="expense")
    recorded_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-expense_date", "-created_at"]
        indexes = [models.Index(fields=["tenant", "expense_date"]), models.Index(fields=["vehicle", "expense_date"])]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="expense_amount_positive")]


class FleetDocument(TenantScopedModel):
    """Insurance, roadworthiness, registration, invoices... stored privately."""

    class Type(models.TextChoices):
        INSURANCE = "insurance", "Insurance"
        ROADWORTHINESS = "roadworthiness", "Roadworthiness certificate"
        REGISTRATION = "registration", "Registration"
        INSPECTION = "inspection_certificate", "Inspection certificate"
        INVOICE = "service_invoice", "Service invoice"
        OTHER = "other", "Other"

    vehicle = models.ForeignKey("fleet.Vehicle", on_delete=models.PROTECT, related_name="documents")
    maintenance = models.ForeignKey(MaintenanceRecord, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="documents")
    doc_type = models.CharField(max_length=24, choices=Type.choices)
    public_id = models.CharField(max_length=300, unique=True)
    file_format = models.CharField(max_length=8)
    expiry_date = models.DateField(null=True, blank=True)
    uploaded_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]
