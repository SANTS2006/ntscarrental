import uuid
from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel

hex_color = RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Enter a hex colour such as #1D4ED8.")
slug_validator = RegexValidator(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", "Lowercase letters, digits and hyphens only.")

RESERVED_SLUGS = {"admin", "api", "login", "platform", "rentals", "static", "www", "app"}


class Tenant(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        TRIAL = "trial", "Trial"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        DELETED = "deleted", "Deleted"

    LIVE_STATUSES = (Status.TRIAL, Status.ACTIVE)

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=60, unique=True, validators=[slug_validator])
    logo = models.CharField(max_length=500, blank=True, help_text="Cloudinary public id")
    primary_color = models.CharField(max_length=7, default="#1D4ED8", validators=[hex_color])
    secondary_color = models.CharField(max_length=7, default="#0F172A", validators=[hex_color])
    country = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2")
    address = models.TextField(blank=True)
    registration_number = models.CharField(max_length=80, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.TRIAL, db_index=True)
    plan = models.ForeignKey("SubscriptionPlan", null=True, blank=True, on_delete=models.PROTECT, related_name="tenants")
    status_reason = models.CharField(max_length=300, blank=True)  # why it was suspended or deleted; never shown publicly
    status_changed_at = models.DateTimeField(null=True, blank=True)
    suspension_kind = models.CharField(max_length=12, blank=True)  # "manual" or "subscription" while suspended

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def is_live(self) -> bool:
        return self.status in self.LIVE_STATUSES

    @property
    def billing_only(self) -> bool:
        """Suspended because the plan was not paid: only the company administrator may sign in, to pay."""
        return self.status == self.Status.SUSPENDED and self.suspension_kind == "subscription"

    def may_sign_in(self, user) -> bool:
        return self.is_live or (self.billing_only and user.role == "company_admin")


class TenantSettings(UUIDModel, TimeStampedModel):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="settings")
    currency = models.CharField(max_length=3, default="SLE")
    timezone = models.CharField(max_length=64, default="UTC")
    tax_rate_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    reservation_hold_minutes = models.PositiveIntegerField(default=30, help_text="Unpaid booking expiry")
    min_driver_age = models.PositiveSmallIntegerField(default=21)
    late_grace_minutes = models.PositiveSmallIntegerField(default=60)
    fuel_price_per_litre = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    booking_payment_percent = models.PositiveSmallIntegerField(
        default=100, help_text="Share of (rental + deposit) that must be paid to confirm a booking")
    operating_hours = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name_plural = "tenant settings"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tax_rate_percent__gte=0, tax_rate_percent__lte=100), name="tenant_tax_range"
            )
        ]


class SubscriptionPlan(UUIDModel, TimeStampedModel):
    """Plan definition. Billing, renewals and enforcement of limits arrive with the subscription module."""

    class Period(models.TextChoices):
        TRIAL = "trial", "Free trial"
        MONTHLY = "monthly", "Monthly"
        ANNUAL = "annual", "Annual"
        CUSTOM = "custom", "Custom"

    name = models.CharField(max_length=80)
    code = models.SlugField(max_length=40, unique=True)
    billing_period = models.CharField(max_length=10, choices=Period.choices, default=Period.MONTHLY)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="SLE")
    trial_days = models.PositiveIntegerField(default=0)
    max_vehicles = models.PositiveIntegerField(null=True, blank=True, help_text="Empty = unlimited")
    max_branches = models.PositiveIntegerField(null=True, blank=True)
    max_staff = models.PositiveIntegerField(null=True, blank=True)
    storage_mb = models.PositiveIntegerField(null=True, blank=True)
    features = models.JSONField(default=dict, blank=True)
    description = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    @property
    def lifecycle(self) -> str:
        return "archived" if self.archived_at else "active" if self.is_active else "inactive"

    class Meta:
        ordering = ["price", "name"]
        constraints = [models.CheckConstraint(condition=models.Q(price__gte=0), name="plan_price_non_negative")]

    def __str__(self) -> str:
        return self.name


PLATFORM_SETTINGS_ID = "00000000-0000-0000-0000-000000000001"
phone_validator = RegexValidator(r"^\+?[0-9]{7,15}$", "Digits only with optional leading +, 7-15 digits.")


class PlatformSettings(UUIDModel, TimeStampedModel):
    """Singleton row configured from the platform admin dashboard."""

    platform_name = models.CharField(max_length=80, default="NTS Car Rental System")
    whatsapp_number = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    default_currency = models.CharField(max_length=3, default="SLE")
    maintenance_mode = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "platform settings"

    @classmethod
    def load(cls):
        from django.conf import settings

        # PLATFORM_NAME only seeds the row; afterwards the value saved by the platform admin is the single source.
        obj, _ = cls.objects.get_or_create(pk=PLATFORM_SETTINGS_ID, defaults={"platform_name": settings.PLATFORM_NAME})
        return obj


POLICY_KEYS = ("privacy", "terms", "rental", "cancellation", "insurance", "payment")


class TenantSite(UUIDModel, TimeStampedModel):
    """Editable public-website content for one company. All fields are plain text (rendered escaped)."""

    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="site")
    tagline = models.CharField(max_length=160, blank=True)
    hero_title = models.CharField(max_length=160, blank=True)
    hero_subtitle = models.CharField(max_length=300, blank=True)
    about_text = models.TextField(blank=True, max_length=8000)
    faqs = models.JSONField(default=list, blank=True)  # [{"q": "...", "a": "..."}]
    policies = models.JSONField(default=dict, blank=True)  # {"privacy": "...", ...} legal text set by the company
    whatsapp_number = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=160, blank=True)


class ContactMessage(UUIDModel, TimeStampedModel):
    """A website contact-form message. No tenant means it was sent from the main platform website."""

    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    subject = models.CharField(max_length=150)
    message = models.TextField(max_length=3000)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "read_at", "-created_at"])]


class PlanPriceHistory(UUIDModel):
    """Every change to what a plan costs. Rows are never edited or deleted, and invoices keep their own amounts."""

    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="price_history")
    previous_price = models.DecimalField(max_digits=12, decimal_places=2)
    new_price = models.DecimalField(max_digits=12, decimal_places=2)
    previous_currency = models.CharField(max_length=3)
    new_currency = models.CharField(max_length=3)
    previous_period = models.CharField(max_length=10)
    new_period = models.CharField(max_length=10)
    effective_date = models.DateField()
    reason = models.CharField(max_length=300)
    changed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    subscribers_at_change = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class CompanyStatusHistory(UUIDModel):
    """Suspensions, activations, deletions and restorations of a company, with who did it and why."""

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="status_history")
    previous_status = models.CharField(max_length=12)
    new_status = models.CharField(max_length=12)
    reason = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class DeletedRecord(models.Model):
    """A copy of a row a platform administrator deleted from a company, so it can be restored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="deleted_records")
    resource = models.CharField(max_length=30)
    record_id = models.CharField(max_length=40)
    label = models.CharField(max_length=200)
    snapshot = models.TextField()
    reason = models.CharField(max_length=500)
    deleted_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    deleted_at = models.DateTimeField(auto_now_add=True)
    restored_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-deleted_at"]
