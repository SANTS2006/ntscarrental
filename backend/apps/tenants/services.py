"""Tenant onboarding and lifecycle.

Default temporary password algorithm (deterministic, documented):
  1. Take the company name, ASCII-fold it, split into alphanumeric words.
  2. Drop connector words (and, of, the, for).
  3. Take the first letter of each remaining word, upper-cased, up to 6 letters.
  4. If that yields fewer than 2 letters, use the first 3 characters of the name instead.
  5. Result = LETTERS + "@" + current year        e.g. "Newton Car Rentals" -> "NCR@2026"

This value is a short-lived, single-use bootstrap credential: only its hash is stored, it is never logged,
it expires after TEMP_PASSWORD_TTL_HOURS and the admin must change it before any API access.
"""
import re
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.core.email import platform_name, send_templated

from .models import PlatformSettings, Tenant, TenantSettings, TenantSite

CONNECTORS = {"and", "of", "the", "for"}


def company_abbreviation(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = [w for w in re.findall(r"[A-Za-z0-9]+", ascii_name) if w.lower() not in CONNECTORS]
    letters = "".join(w[0] for w in words).upper()[:6]
    if len(letters) < 2:
        letters = re.sub(r"[^A-Za-z0-9]", "", ascii_name)[:3].upper() or "CO"
    return letters


def default_password(name: str, now=None) -> str:
    return f"{company_abbreviation(name)}@{(now or timezone.now()).year}"


def login_url(tenant: Tenant) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/rentals/{tenant.slug}/login"


@transaction.atomic
def create_tenant_with_admin(*, request, data: dict) -> tuple[Tenant, User, str]:
    """Create tenant + settings + company admin. Returns (tenant, admin, temp_password)."""
    tenant = Tenant.objects.create(
        name=data["name"], slug=data["slug"], country=data["country"].upper(), address=data.get("address", ""),
        registration_number=data.get("registration_number", ""), primary_color=data["primary_color"],
        secondary_color=data["secondary_color"], plan=data.get("plan"), status=data["status"],
        contact_email=data["admin_email"], contact_phone=data["admin_phone"],
    )
    TenantSettings.objects.create(tenant=tenant, currency=PlatformSettings.load().default_currency)
    TenantSite.objects.create(tenant=tenant)
    from apps.fleet.services import seed_default_categories  # local import: avoids an app-load cycle
    seed_default_categories(tenant)
    temp_password = default_password(tenant.name)
    admin = User.objects.create_user(
        data["admin_email"], temp_password, full_name=data["admin_full_name"], phone=data["admin_phone"],
        role=Role.COMPANY_ADMIN, tenant=tenant, is_email_verified=True, must_change_password=True,
        temp_password_expires_at=timezone.now() + timedelta(hours=settings.TEMP_PASSWORD_TTL_HOURS),
    )
    audit.record("tenant.created", request=request, tenant=tenant, resource=tenant,
                 metadata={"slug": tenant.slug, "admin_id": str(admin.pk)})
    return tenant, admin, temp_password


def send_onboarding_email(tenant: Tenant, admin: User, temp_password: str) -> None:
    """Branded onboarding email. The body is never logged."""
    send_templated(
        to=admin.email, subject=f"Welcome to {platform_name()}: your {tenant.name} account is ready",
        heading=f"Welcome, {admin.full_name}",
        paragraphs=[
            f"Your company workspace for {tenant.name} has been created on {platform_name()}.",
            f"Sign in here: {login_url(tenant)}",
            f"Email: {admin.email}",
            f"Temporary password: {temp_password}",
            f"This password works once, expires in {settings.TEMP_PASSWORD_TTL_HOURS} hours and you will be "
            "asked to choose a new password immediately after signing in.",
        ],
        dedupe_key=f"onboarding:{admin.pk}",
        link=f"/rentals/{tenant.slug}/login", link_label="Sign in",
    )


def set_status(*, request, tenant: Tenant, status: str) -> Tenant:
    before = tenant.status
    tenant.status = status
    tenant.save(update_fields=["status", "updated_at"])
    audit.record(f"tenant.{status}", request=request, tenant=tenant, resource=tenant,
                 before={"status": before}, after={"status": status})
    return tenant
