from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils.text import slugify
from rest_framework import serializers

from apps.accounts.models import Role, User
from apps.core import storage

from .models import (POLICY_KEYS, RESERVED_SLUGS, PlatformSettings, SubscriptionPlan, Tenant, TenantSettings,
                     TenantSite, hex_color, phone_validator)


def currency_code(value: str) -> str:
    value = value.strip().upper()
    if len(value) != 3 or not value.isascii() or not value.isalpha():
        raise serializers.ValidationError("Use a 3-letter currency code such as SLE or USD.")
    return value


class TenantSettingsSerializer(serializers.ModelSerializer):
    """A company's own rental rules."""

    class Meta:
        model = TenantSettings
        fields = ["currency", "timezone", "tax_rate_percent", "reservation_hold_minutes", "min_driver_age",
                  "late_grace_minutes", "fuel_price_per_litre", "booking_payment_percent"]
        extra_kwargs = {
            "tax_rate_percent": {"min_value": 0, "max_value": 100},
            "reservation_hold_minutes": {"min_value": 5, "max_value": 10080},
            "min_driver_age": {"min_value": 16, "max_value": 99},
            "late_grace_minutes": {"min_value": 0, "max_value": 1440},
            "fuel_price_per_litre": {"min_value": 0},
            "booking_payment_percent": {"min_value": 1, "max_value": 100},
        }

    def validate_currency(self, value):
        value = currency_code(value)
        if self.instance and value != self.instance.currency and has_money_records(self.instance.tenant):
            raise serializers.ValidationError(
                "The currency cannot change after the first booking, expense or salary has been recorded.")
        return value

    def validate_timezone(self, value):
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError):
            raise serializers.ValidationError("Use a time zone name such as Africa/Freetown.")
        return value


def has_money_records(tenant) -> bool:
    from apps.maintenance.models import Expense
    from apps.payroll.models import PayrollItem
    from apps.reservations.models import Reservation

    return any(m.objects.filter(tenant=tenant).exists() for m in (Reservation, Expense, PayrollItem))


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = ["id", "name", "code", "billing_period", "price", "currency", "trial_days", "max_vehicles",
                  "max_branches", "max_staff", "storage_mb", "features", "description", "is_active",
                  "lifecycle", "archived_at"]
        read_only_fields = ["id", "lifecycle", "archived_at"]
        extra_kwargs = {"price": {"min_value": 0}}


class PlatformSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlatformSettings
        fields = ["platform_name", "whatsapp_number", "contact_email", "contact_phone", "default_currency",
                  "maintenance_mode"]

    def validate_default_currency(self, value):
        return currency_code(value)


class PublicPlatformSerializer(serializers.ModelSerializer):
    """Only what the public website may see."""
    google_client_id = serializers.SerializerMethodField()  # public by design: the sign-in button needs it

    def get_google_client_id(self, obj):
        return settings.GOOGLE_OAUTH_CLIENT_ID

    class Meta:
        model = PlatformSettings
        fields = ["platform_name", "whatsapp_number", "contact_email", "contact_phone", "maintenance_mode",
                  "google_client_id"]


class TenantSiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantSite
        fields = ["tagline", "hero_title", "hero_subtitle", "about_text", "faqs", "policies", "whatsapp_number",
                  "seo_title", "seo_description"]

    def validate_faqs(self, value):
        if not isinstance(value, list) or len(value) > 50:
            raise serializers.ValidationError("Provide a list of at most 50 questions.")
        clean = []
        for item in value:
            if (not isinstance(item, dict) or set(item) != {"q", "a"}
                    or not all(isinstance(v, str) for v in item.values())):
                raise serializers.ValidationError('Each FAQ must be {"q": text, "a": text}.')
            if not item["q"].strip() or not item["a"].strip() or len(item["q"]) > 300 or len(item["a"]) > 3000:
                raise serializers.ValidationError("FAQ text is empty or too long.")
            clean.append({"q": item["q"].strip(), "a": item["a"].strip()})
        return clean

    def validate_policies(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Policies must be an object.")
        unknown = set(value) - set(POLICY_KEYS)
        if unknown:
            raise serializers.ValidationError(f"Unknown policies: {sorted(unknown)}")
        if any(not isinstance(v, str) or len(v) > 20000 for v in value.values()):
            raise serializers.ValidationError("Each policy must be text of at most 20,000 characters.")
        return value


class PublicTenantSerializer(serializers.ModelSerializer):
    site = serializers.SerializerMethodField()
    logo = serializers.SerializerMethodField()
    icon = serializers.SerializerMethodField()

    def get_logo(self, obj):
        return storage.public_url(obj.logo)

    def get_icon(self, obj):
        # The home-screen icon: the company's logo, or its first letter on its colour. Never the platform's.
        return storage.icon_url(obj.logo, 180) or f"/api/v1/public/tenants/{obj.slug}/icon-180.png"

    class Meta:
        model = Tenant
        fields = ["name", "slug", "logo", "icon", "primary_color", "secondary_color", "country", "address",
                  "contact_email", "contact_phone", "site"]

    def get_site(self, obj):
        site, _ = TenantSite.objects.get_or_create(tenant=obj)
        return TenantSiteSerializer(site).data


class CompanyBrandingSerializer(serializers.ModelSerializer):
    """Fields a company administrator may change about their own company."""
    logo = serializers.SerializerMethodField()  # changed only through the logo upload

    class Meta:
        model = Tenant
        fields = ["name", "primary_color", "secondary_color", "country", "address", "contact_email", "contact_phone",
                  "logo"]

    def get_logo(self, obj):
        return storage.public_url(obj.logo)

    def validate_country(self, value):
        if len(value) != 2 or not value.isalpha():
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()


class PublicPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = ["name", "code", "billing_period", "price", "currency", "trial_days", "max_vehicles",
                  "max_branches", "max_staff", "features"]


class TenantSerializer(serializers.ModelSerializer):
    admin_email = serializers.SerializerMethodField()
    admin_full_name = serializers.SerializerMethodField()
    plan_name = serializers.CharField(source="plan.name", read_only=True, default=None)
    logo = serializers.SerializerMethodField()

    def get_logo(self, obj):
        return storage.public_url(obj.logo)

    class Meta:
        model = Tenant
        fields = ["id", "name", "slug", "logo", "primary_color", "secondary_color", "country", "address",
                  "registration_number", "contact_email", "contact_phone", "status", "plan", "plan_name",
                  "admin_email", "admin_full_name", "created_at"]
        read_only_fields = ["id", "slug", "status", "created_at"]  # slug fixed; status via actions

    def _admin(self, obj):
        admins = getattr(obj, "admins", None)
        return admins[0] if admins else None

    def get_admin_email(self, obj):
        a = self._admin(obj)
        return a.email if a else None

    def get_admin_full_name(self, obj):
        a = self._admin(obj)
        return a.full_name if a else None

    def validate_country(self, value):
        if len(value) != 2 or not value.isalpha():
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()


class TenantRegistrationSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    slug = serializers.CharField(max_length=60, required=False, allow_blank=True)
    admin_full_name = serializers.CharField(max_length=150)
    admin_email = serializers.EmailField()
    admin_phone = serializers.CharField(max_length=30)
    country = serializers.CharField(min_length=2, max_length=2)
    address = serializers.CharField(required=False, allow_blank=True, default="")
    registration_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    primary_color = serializers.CharField(max_length=7, default="#1D4ED8", validators=[hex_color])
    secondary_color = serializers.CharField(max_length=7, default="#0F172A", validators=[hex_color])
    plan = serializers.PrimaryKeyRelatedField(queryset=SubscriptionPlan.objects.filter(is_active=True),
                                              required=False, allow_null=True)
    status = serializers.ChoiceField(choices=[Tenant.Status.TRIAL, Tenant.Status.ACTIVE], default=Tenant.Status.TRIAL)

    def validate_country(self, value):
        if not value.isalpha():
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()

    def validate_admin_email(self, value):
        return value.lower()

    def validate(self, attrs):
        slug = slugify(attrs.get("slug") or attrs["name"])
        if not slug or slug in RESERVED_SLUGS:
            raise serializers.ValidationError({"slug": "This URL name is not available."})
        if Tenant.objects.filter(slug=slug).exists():
            raise serializers.ValidationError({"slug": "This URL name is already taken."})
        attrs["slug"] = slug
        return attrs
