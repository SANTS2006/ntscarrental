from datetime import datetime, timezone as dt_timezone

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.tenants.models import PlatformSettings, SubscriptionPlan, Tenant
from apps.tenants.services import company_abbreviation, default_password

PW = "Str0ng-Pass-Phrase!"
NEW = {"name": "Newton Car Rentals", "admin_full_name": "Newton T", "admin_email": "newton@nts.test",
       "admin_phone": "+23277000001", "country": "sl", "address": "1 Main St", "registration_number": "RC-1"}


@pytest.fixture
def platform_client(db):
    u = User.objects.create_user("root@platform.test", PW, full_name="Root", role=Role.PLATFORM_ADMIN)
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.mark.parametrize("name,expected", [
    ("Newton Car Rentals", "NCR"), ("Bank of the Sea", "BS"), ("  alpha  ", "ALP"), ("Zé Car & Van Hire", "ZCVH"),
    ("Very Long Company Name Group Limited Inc", "VLCNGL"), ("Acme", "ACM"),
])
def test_abbreviation_algorithm(name, expected):
    assert company_abbreviation(name) == expected


def test_default_password_matches_spec_example():
    assert default_password("Newton Car Rentals", datetime(2026, 3, 1, tzinfo=dt_timezone.utc)) == "NCR@2026"


def test_register_tenant_full_flow(platform_client, outbox):
    r = platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    assert r.status_code == 201, r.data
    t = Tenant.objects.get(slug="newton-car-rentals")
    assert t.settings and r.data["admin_email"] == "newton@nts.test" and t.country == "SL"
    admin = User.objects.get(email="newton@nts.test")
    assert admin.role == Role.COMPANY_ADMIN and admin.tenant == t
    assert admin.must_change_password and admin.temp_password_expires_at
    assert admin.password.startswith("argon2") and "NCR@" not in admin.password  # only a hash is stored
    assert admin.check_password(f"NCR@{timezone.now().year}")
    html = outbox.to("newton@nts.test")[0]["htmlContent"]
    assert f"NCR@{timezone.now().year}" in html and "/rentals/newton-car-rentals/login" in html
    assert "newton@nts.test" in html and "Newton Car Rentals" in html
    assert AuditLog.objects.filter(action="tenant.created", tenant=t).exists()


def test_temp_password_not_written_to_audit_log(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    assert "NCR@" not in str(list(AuditLog.objects.values_list("metadata", "before", "after")))


def test_new_admin_must_change_password_before_using_api(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    c = APIClient()
    tok = c.post("/api/v1/auth/login/", {"email": "newton@nts.test", "password": f"NCR@{timezone.now().year}"},
                 format="json")
    assert tok.status_code == 200 and tok.data["user"]["must_change_password"] is True
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok.data['access']}")
    assert c.get("/api/v1/branches/").status_code == 403


@pytest.mark.parametrize("override", [
    {"slug": "admin"}, {"primary_color": "red"}, {"country": "SLE"},
    {"admin_email": "not-an-email"},
])
def test_registration_validation(platform_client, override):
    assert platform_client.post("/api/v1/platform/tenants/", {**NEW, **override}, format="json").status_code == 400
    assert Tenant.objects.count() == 0


def test_duplicate_slug_rejected(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    r = platform_client.post("/api/v1/platform/tenants/", {**NEW, "admin_email": "other@nts.test"}, format="json")
    assert r.status_code == 400 and "slug" in r.data["error"]["details"]


def test_failed_validation_creates_nothing(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", {**NEW, "admin_email": "not-an-email"}, format="json")
    assert not Tenant.objects.exists() and outbox.messages == []


def test_non_platform_users_forbidden(db):
    t = Tenant.objects.create(name="A", slug="a", country="SL")
    admin = User.objects.create_user("a@a.test", PW, full_name="A", role=Role.COMPANY_ADMIN, tenant=t)
    c = APIClient()
    c.force_authenticate(admin)
    for path in ("tenants/", "plans/", "settings/", "dashboard/"):
        assert c.get(f"/api/v1/platform/{path}").status_code == 403
    assert c.post("/api/v1/platform/tenants/", NEW, format="json").status_code == 403
    assert APIClient().get("/api/v1/platform/tenants/").status_code == 401


def test_suspend_blocks_existing_tokens_and_login_then_reactivate(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", {**NEW, "status": "active"}, format="json")
    t = Tenant.objects.get(slug="newton-car-rentals")
    User.objects.filter(email="newton@nts.test").update(must_change_password=False, temp_password_expires_at=None)
    c = APIClient()
    tok = c.post("/api/v1/auth/login/", {"email": "newton@nts.test", "password": f"NCR@{timezone.now().year}"},
                 format="json").data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
    assert c.get("/api/v1/branches/").status_code == 200
    assert platform_client.post(f"/api/v1/platform/tenants/{t.id}/suspend/", {"reason": "Test"}, format="json").status_code == 200
    assert c.get("/api/v1/branches/").status_code == 401  # immediate effect on live token
    assert APIClient().post("/api/v1/auth/login/", {"email": "newton@nts.test", "password": f"NCR@{timezone.now().year}"},
                            format="json").status_code == 401
    assert APIClient().get("/api/v1/public/tenants/newton-car-rentals/").status_code == 403
    platform_client.post(f"/api/v1/platform/tenants/{t.id}/reactivate/")
    assert c.get("/api/v1/branches/").status_code == 200
    assert AuditLog.objects.filter(action__in=["tenant.suspended", "tenant.active"], tenant=t).count() == 2


def test_slug_is_immutable_on_edit_and_status_not_editable(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    t = Tenant.objects.get()
    r = platform_client.patch(f"/api/v1/platform/tenants/{t.id}/",
                              {"name": "Renamed", "slug": "hijack", "status": "active", "primary_color": "#112233"},
                              format="json")
    assert r.status_code == 200
    t.refresh_from_db()
    assert (t.name, t.slug, t.status, t.primary_color) == ("Renamed", "newton-car-rentals", "trial", "#112233")


def test_credentials_of_one_company_rejected_on_another_company_login(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", {**NEW, "status": "active"}, format="json")
    Tenant.objects.create(name="Other", slug="other", country="SL", status="active")
    c = APIClient()
    body = {"email": "newton@nts.test", "password": f"NCR@{timezone.now().year}"}
    assert c.post("/api/v1/auth/login/", body, format="json", HTTP_X_TENANT_SLUG="other").status_code == 401
    assert c.post("/api/v1/auth/login/", body, format="json", HTTP_X_TENANT_SLUG="newton-car-rentals").status_code == 200


def test_plans_and_registration_with_plan(platform_client, outbox):
    r = platform_client.post("/api/v1/platform/plans/", {"name": "Starter", "code": "starter", "price": "29.00",
                                                          "max_vehicles": 10}, format="json")
    assert r.status_code == 201
    r2 = platform_client.post("/api/v1/platform/tenants/", {**NEW, "plan": r.data["id"]}, format="json")
    assert r2.status_code == 201 and r2.data["plan_name"] == "Starter"
    assert platform_client.post("/api/v1/platform/plans/", {"name": "Bad", "code": "bad", "price": "-1"},
                                format="json").status_code == 400
    SubscriptionPlan.objects.filter(code="starter").update(is_active=False)
    assert platform_client.post("/api/v1/platform/tenants/", {**NEW, "name": "Two", "admin_email": "t@nts.test",
                                                              "plan": r.data["id"]}, format="json").status_code == 400


def test_whatsapp_setting_is_validated_and_public(platform_client):
    assert platform_client.patch("/api/v1/platform/settings/", {"whatsapp_number": "abc"}, format="json").status_code == 400
    assert platform_client.patch("/api/v1/platform/settings/", {"whatsapp_number": "+23277123456"},
                                 format="json").status_code == 200
    pub = APIClient().get("/api/v1/public/platform/")
    assert pub.status_code == 200 and pub.data["whatsapp_number"] == "+23277123456"
    assert "default_currency" not in pub.data  # internal fields are not public
    assert AuditLog.objects.filter(action="platform.settings_changed").exists()


def test_public_tenant_branding_exposes_no_private_fields(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    r = APIClient().get("/api/v1/public/tenants/newton-car-rentals/")
    assert r.status_code == 200
    assert set(r.data) == {"name", "slug", "logo", "icon", "primary_color", "secondary_color", "country", "address",
                           "contact_email", "contact_phone", "site"}
    assert "plan" not in r.data and "status" not in r.data


def test_dashboard_counts(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    platform_client.post("/api/v1/platform/tenants/", {**NEW, "name": "Beta Hire", "admin_email": "b@nts.test",
                                                      "status": "active"}, format="json")
    t = Tenant.objects.get(slug="beta-hire")
    platform_client.post(f"/api/v1/platform/tenants/{t.id}/suspend/", {"reason": "Test"}, format="json")
    d = platform_client.get("/api/v1/platform/dashboard/").data
    assert d["companies"] == {"total": 2, "active": 0, "suspended": 1, "trial": 1}
    assert len(d["recent_registrations"]) == 2 and d["registration_trend"][0]["count"] == 2


def test_platform_settings_singleton(db):
    assert str(PlatformSettings.load().pk) == str(PlatformSettings.load().pk)
    assert PlatformSettings.objects.count() == 1


def test_companies_can_be_searched_by_name_or_admin_email_only(platform_client, outbox):
    platform_client.post("/api/v1/platform/tenants/", NEW, format="json")
    tenant = Tenant.objects.get()
    admin = User.objects.get(tenant=tenant, role=Role.COMPANY_ADMIN)
    User.objects.create_user("someone@customer.test", PW, full_name="C", role=Role.CUSTOMER, tenant=tenant)
    count = lambda term: platform_client.get("/api/v1/platform/tenants/", {"search": term}).data["count"]
    assert count(tenant.name[:4]) == 1 and count(admin.email) == 1
    assert count("someone@customer.test") == 0 and count("zzz") == 0
