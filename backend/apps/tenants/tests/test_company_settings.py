"""A company's rental rules and logo, the platform default currency and maintenance mode."""
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.core import storage
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.reservations.tests.test_reservations import book, c  # noqa: F401
from apps.tenants.models import PlatformSettings, Tenant, TenantSettings

URL = "/api/v1/company/settings/"


@pytest.fixture
def root(db):
    user = User.objects.create_user("root@platform.test", "Str0ng!Passw0rd#", full_name="Root",
                                    role=Role.PLATFORM_ADMIN)
    return APIClient(), user


def png():
    out = io.BytesIO()
    Image.new("RGBA", (900, 300), (0, 0, 255, 128)).save(out, "PNG")
    return SimpleUploadedFile("logo.png", out.getvalue(), content_type="image/png")


def test_company_admin_changes_only_their_own_rules(c):
    r = client(c["admin"]).patch(URL, {"tax_rate_percent": "15.00", "min_driver_age": 25, "currency": "usd",
                                       "timezone": "Africa/Freetown", "fuel_price_per_litre": "2.50"}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["currency"] == "USD" and r.data["min_driver_age"] == 25
    assert TenantSettings.objects.get(tenant=c["a"]).tax_rate_percent == 15
    assert TenantSettings.objects.filter(tenant=c["b"], min_driver_age=25).count() == 0
    for who in ("mgr1", "cashier1", "cust"):
        assert client(c[who]).patch(URL, {"min_driver_age": 30}, format="json").status_code == 403


@pytest.mark.parametrize("bad", [{"tax_rate_percent": "101"}, {"reservation_hold_minutes": 0}, {"currency": "12"},
                                 {"timezone": "Mars/Base"}, {"booking_payment_percent": 0}, {"min_driver_age": 5},
                                 {"fuel_price_per_litre": "-1"}])
def test_bad_rules_are_refused(c, bad):
    assert client(c["admin"]).patch(URL, bad, format="json").status_code == 400


def test_currency_is_fixed_once_there_is_a_booking(c, outbox):
    assert book(c).status_code == 201
    current = TenantSettings.objects.get(tenant=c["a"]).currency
    other = "USD" if current != "USD" else "SLE"
    assert client(c["admin"]).patch(URL, {"currency": other}, format="json").status_code == 400
    assert client(c["admin"]).patch(URL, {"currency": current, "min_driver_age": 23}, format="json").status_code == 200


def test_logo_upload_and_removal(c, monkeypatch, settings):
    settings.CLOUDINARY_CLOUD_NAME = "demo"
    sent, gone = [], []

    def fake_upload(data, folder, private):
        sent.append((Image.open(io.BytesIO(data)).size, folder, private))
        return {"public_id": f"{folder}/abc"}

    monkeypatch.setattr(storage, "_upload", fake_upload)
    monkeypatch.setattr(storage, "_destroy", lambda pid, private: gone.append(pid))
    r = client(c["admin"]).post("/api/v1/company/logo/", {"file": png()}, format="multipart")
    assert r.status_code == 200, r.data
    assert sent == [((512, 171), f"rental/{c['a'].pk}/logo", False)]
    assert r.data["logo"].startswith("https://res.cloudinary.com/demo/")
    assert APIClient().get(f"/api/v1/public/tenants/{c['a'].slug}/").data["logo"] == r.data["logo"]
    bad = SimpleUploadedFile("x.png", b"<svg></svg>", content_type="image/png")
    assert client(c["admin"]).post("/api/v1/company/logo/", {"file": bad}, format="multipart").status_code == 400
    assert client(c["mgr1"]).post("/api/v1/company/logo/", {"file": png()}, format="multipart").status_code == 403
    assert client(c["admin"]).delete("/api/v1/company/logo/").data == {"logo": ""}
    assert gone == [f"rental/{c['a'].pk}/logo/abc"]


def test_new_company_takes_the_platform_default_currency(root, outbox):
    api, user = root
    api.force_authenticate(user)
    assert api.patch("/api/v1/platform/settings/", {"default_currency": "gbp"}, format="json").status_code == 200
    r = api.post("/api/v1/platform/tenants/", {
        "name": "Delta Cars", "admin_full_name": "D", "admin_email": "d@delta.test", "admin_phone": "+23277000000",
        "country": "SL"}, format="json")
    assert r.status_code == 201, r.data
    assert Tenant.objects.get(slug="delta-cars").settings.currency == "GBP"
    assert api.patch("/api/v1/platform/settings/", {"default_currency": "??"}, format="json").status_code == 400


def test_maintenance_mode_closes_the_service_to_everyone_but_the_platform_admin(c, root):
    api, user = root
    token = APIClient().post("/api/v1/auth/login/", {"email": user.email, "password": "Str0ng!Passw0rd#"},
                             format="json").data["access"]
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert api.patch("/api/v1/platform/settings/", {"maintenance_mode": True}, format="json").status_code == 200

    anonymous = APIClient()
    for path in (f"/api/v1/public/tenants/{c['a'].slug}/", "/api/v1/public/plans/"):
        r = anonymous.get(path)
        assert r.status_code == 503 and r.json()["error"]["code"] == "maintenance"
    assert anonymous.post("/api/v1/auth/register/", {}, format="json").status_code == 503
    assert anonymous.get("/api/v1/public/platform/").json()["maintenance_mode"] is True
    assert anonymous.get("/api/v1/health/").status_code == 200
    assert anonymous.post("/api/v1/payments/webhooks/monime/", {}, format="json").status_code != 503
    assert api.get("/api/v1/platform/dashboard/").status_code == 200

    assert api.patch("/api/v1/platform/settings/", {"maintenance_mode": False}, format="json").status_code == 200
    assert anonymous.get("/api/v1/public/plans/").status_code == 200
    assert PlatformSettings.load().maintenance_mode is False
