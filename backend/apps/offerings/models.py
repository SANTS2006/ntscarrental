import secrets

from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TenantScopedModel


class Service(TenantScopedModel):
    """An additional service a company offers (chauffeur, airport pickup, wedding hire...)."""

    class Unit(models.TextChoices):
        FIXED = "fixed", "Fixed price"
        PER_TRIP = "per_trip", "Per trip"
        PER_DAY = "per_day", "Per day"
        PER_HOUR = "per_hour", "Per hour"
        ON_REQUEST = "on_request", "Price on request"

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=2000, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    price_unit = models.CharField(max_length=12, choices=Unit.choices, default=Unit.ON_REQUEST)
    terms = models.CharField(max_length=2000, blank=True)
    image_public_id = models.CharField(max_length=300, blank=True)
    image_url = models.URLField(max_length=500, blank=True)
    is_available = models.BooleanField(default=True)  # shown but can be marked temporarily unavailable
    is_active = models.BooleanField(default=True)  # inactive services are hidden from the public site

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint("tenant", Lower("name"), name="service_unique_name")]


def new_token() -> str:
    return secrets.token_urlsafe(16)  # 128 bits: not guessable or enumerable


class CatalogueLink(TenantScopedModel):
    """A printable QR code pointing at the company's (or one branch's) vehicle catalogue."""

    token = models.CharField(max_length=32, unique=True, default=new_token, editable=False)
    label = models.CharField(max_length=80)
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    is_active = models.BooleanField(default=True)
    visits = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["label"]


class RentalRequest(TenantScopedModel):
    """An enquiry from the website or a QR catalogue. It NEVER reserves a vehicle or takes payment by itself."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        REVIEWING = "reviewing", "Reviewing"
        QUOTED = "quoted", "Quoted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CONVERTED = "converted", "Converted to reservation"

    class EventType(models.TextChoices):
        BOOKING = "booking", "Vehicle booking enquiry"
        WEDDING = "wedding", "Wedding"
        CONFERENCE = "conference", "Conference"
        CORPORATE = "corporate", "Corporate event"
        TOUR = "tour", "Tour"
        SCHOOL = "school", "School trip"
        AIRPORT = "airport", "Airport transfer"
        PRIVATE = "private", "Private event"
        OTHER = "other", "Other"

    class Source(models.TextChoices):
        WEBSITE = "website", "Website"
        QR = "qr", "QR catalogue"

    reference = models.CharField(max_length=20, unique=True)
    source = models.CharField(max_length=8, choices=Source.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    event_type = models.CharField(max_length=12, choices=EventType.choices)
    event_date = models.DateField()
    event_location = models.CharField(max_length=200, blank=True)
    pickup_location = models.CharField(max_length=200, blank=True)
    destination = models.CharField(max_length=200, blank=True)
    passengers = models.PositiveSmallIntegerField(null=True, blank=True)
    duration = models.CharField(max_length=60, blank=True)
    requirements = models.CharField(max_length=2000, blank=True)
    preferred_category = models.ForeignKey("fleet.VehicleCategory", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="+")
    vehicle = models.ForeignKey("fleet.Vehicle", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    service = models.ForeignKey(Service, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    branch = models.ForeignKey("branches.Branch", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    quoted_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    quote_note = models.CharField(max_length=1000, blank=True)
    staff_note = models.CharField(max_length=1000, blank=True)
    handled_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reservation = models.ForeignKey("reservations.Reservation", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"])]
