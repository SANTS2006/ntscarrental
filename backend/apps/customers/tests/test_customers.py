import io
from datetime import date, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.core import storage
from apps.customers.models import CustomerDocument, CustomerProfile, SavedVehicle
from apps.fleet.models import Vehicle
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401

PW = "Str0ng-Pass-Phrase!"


def png():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buf, "PNG")
    return buf.getvalue()


def img(name="licence.png", data=None):
    return SimpleUploadedFile(name, png() if data is None else data, content_type="image/png")


@pytest.fixture
def cloud(monkeypatch):
    calls = {"up": [], "urls": [], "del": []}

    def fake_upload(data, folder, private):
        calls["up"].append((folder, private))
        return {"public_id": f"{folder}/doc{len(calls['up'])}", "secure_url": "SHOULD-NOT-BE-USED", "format": "png"}

    monkeypatch.setattr(storage, "_upload", fake_upload)
    monkeypatch.setattr(storage, "_destroy", lambda pid, private: calls["del"].append((pid, private)))
    monkeypatch.setattr(storage, "_private_download_url",
                        lambda pid, fmt, exp: calls["urls"].append(pid) or f"https://signed.test/{pid}.{fmt}?exp={exp}")
    return calls


@pytest.fixture
def c(w):
    w["cust"] = User.objects.create_user("cust@a.test", PW, full_name="Cust", role=Role.CUSTOMER, tenant=w["a"],
                                         is_email_verified=True)
    w["cust2"] = User.objects.create_user("cust2@a.test", PW, full_name="Cust Two", role=Role.CUSTOMER,
                                          tenant=w["a"], is_email_verified=True)
    w["custb"] = User.objects.create_user("cust@b.test", PW, full_name="Cust B", role=Role.CUSTOMER, tenant=w["b"],
                                          is_email_verified=True)
    return w


def doc_post(user, **over):
    data = {"file": img(), "doc_type": "licence_front", **over}
    return client(user).post("/api/v1/customers/me/documents/", data, format="multipart")


# ---------------- profile ----------------
def test_customer_updates_driver_details(c):
    r = client(c["cust"]).patch("/api/v1/customers/me/", {"driver": {
        "date_of_birth": "1990-05-01", "licence_number": " ab-123 ", "licence_expiry": "2030-01-01",
        "licence_country": "sl", "licence_class": "B"}}, format="json")
    assert r.status_code == 200, r.data
    p = CustomerProfile.objects.get(user=c["cust"])
    assert (p.licence_number, p.licence_country, p.tenant) == ("AB-123", "SL", c["a"])
    assert client(c["cust"]).get("/api/v1/customers/me/").data["driver"]["licence_number"] == "AB-123"


@pytest.mark.parametrize("driver", [
    {"date_of_birth": "2999-01-01"}, {"date_of_birth": "2015-01-01"}, {"date_of_birth": "1800-01-01"},
    {"licence_country": "SLE"}, {"licence_expiry": "not-a-date"},
])
def test_profile_validation(c, driver):
    assert client(c["cust"]).patch("/api/v1/customers/me/", {"driver": driver}, format="json").status_code == 400


def test_licence_number_unique_per_company_only(c):
    body = {"driver": {"licence_number": "XYZ1"}}
    assert client(c["cust"]).patch("/api/v1/customers/me/", body, format="json").status_code == 200
    assert client(c["cust2"]).patch("/api/v1/customers/me/", body, format="json").status_code == 400
    assert client(c["custb"]).patch("/api/v1/customers/me/", body, format="json").status_code == 200


def test_self_endpoints_only_for_verified_customers(c):
    assert client(c["admin"]).get("/api/v1/customers/me/").status_code == 403
    assert APIClient().get("/api/v1/customers/me/").status_code == 401
    User.objects.filter(pk=c["cust"].pk).update(is_email_verified=False)
    assert client(User.objects.get(pk=c["cust"].pk)).get("/api/v1/customers/me/").status_code == 403


# ---------------- documents ----------------
def test_document_upload_is_private_and_hides_storage_id(c, cloud):
    r = doc_post(c["cust"], expiry_date=(date.today() + timedelta(days=400)).isoformat())
    assert r.status_code == 201, r.data
    assert cloud["up"][0][1] is True  # private/authenticated upload
    assert f"rental/{c['a'].pk}/customers/{c['cust'].pk}" in cloud["up"][0][0]
    assert "public_id" not in r.data and "url" not in r.data
    d = CustomerDocument.objects.get()
    assert d.status == "pending" and d.user == c["cust"] and d.tenant == c["a"] and d.file_format == "png"


@pytest.mark.parametrize("over", [{"doc_type": "selfie"}, {"expiry_date": "2001-01-01"}, {"expiry_date": "soon"}])
def test_document_validation(c, cloud, over):
    assert doc_post(c["cust"], **over).status_code == 400 and not cloud["up"]


def test_document_rejects_non_images_and_missing_file(c, cloud):
    assert doc_post(c["cust"], file=img("x.png", b"%PDF-1.4 not an image")).status_code == 400
    assert client(c["cust"]).post("/api/v1/customers/me/documents/", {"doc_type": "passport"},
                                  format="multipart").status_code == 400


def test_customer_sees_only_own_documents_and_urls(c, cloud):
    mine = doc_post(c["cust"]).data["id"]
    theirs = doc_post(c["cust2"]).data["id"]
    cl = client(c["cust"])
    assert [d["id"] for d in cl.get("/api/v1/customers/me/documents/").data["results"]] == [mine]
    assert cl.get(f"/api/v1/customers/me/documents/{theirs}/url/").status_code == 404
    assert cl.delete(f"/api/v1/customers/me/documents/{theirs}/").status_code == 404
    r = cl.get(f"/api/v1/customers/me/documents/{mine}/url/")
    assert r.status_code == 200 and r.data["expires_in"] == 120 and r.data["url"].startswith("https://signed.test/")


def test_pending_document_deletable_verified_not(c, cloud):
    d1 = doc_post(c["cust"]).data["id"]
    assert client(c["cust"]).delete(f"/api/v1/customers/me/documents/{d1}/").status_code == 204
    assert cloud["del"] and cloud["del"][0][1] is True
    d2 = doc_post(c["cust"]).data["id"]
    CustomerDocument.objects.filter(pk=d2).update(status="verified")
    assert client(c["cust"]).delete(f"/api/v1/customers/me/documents/{d2}/").status_code == 400


# ---------------- staff access ----------------
def test_staff_list_scoped_to_company_with_search(c):
    got = {r["email"] for r in client(c["cashier1"]).get("/api/v1/customers/").data["results"]}
    assert {"cust@a.test", "cust2@a.test", "c@a.test"} <= got and "cust@b.test" not in got
    assert not any(e.startswith(("admin", "mgr")) for e in got)  # staff are not customers
    one = client(c["admin"]).get("/api/v1/customers/", {"q": "two"}).data["results"]
    assert [r["email"] for r in one] == ["cust2@a.test"]


def test_staff_permissions(c):
    assert client(c["mech1"]).get("/api/v1/customers/").status_code == 403  # mechanics have no customer access
    assert client(c["customer"]).get("/api/v1/customers/").status_code == 403
    assert APIClient().get("/api/v1/customers/").status_code == 401
    root = User.objects.create_user("r@p.test", PW, full_name="R", role=Role.PLATFORM_ADMIN)
    assert client(root).get("/api/v1/customers/").status_code in (403, 404)


def test_cross_company_customer_is_404(c, cloud):
    doc = doc_post(c["custb"]).data["id"]
    cl = client(c["admin"])
    assert cl.get(f"/api/v1/customers/{c['custb'].id}/").status_code == 404
    assert cl.get(f"/api/v1/customers/{c['custb'].id}/documents/").status_code == 404
    assert cl.get(f"/api/v1/customers/{c['custb'].id}/documents/{doc}/url/").status_code == 404
    assert cl.post(f"/api/v1/customers/{c['custb'].id}/documents/{doc}/review/", {"status": "verified"},
                   format="json").status_code == 404


def test_staff_view_signed_url_is_audited_and_review_flow(c, cloud):
    doc = doc_post(c["cust"]).data["id"]
    base = f"/api/v1/customers/{c['cust'].id}/documents/{doc}/"
    cl = client(c["cashier1"])
    assert cl.get(base + "url/").status_code == 200
    log = AuditLog.objects.get(action="customer.document_viewed")
    assert log.user == c["cashier1"] and log.resource_id == doc and "signed.test" not in str(log.metadata)
    assert cl.post(base + "review/", {"status": "rejected"}, format="json").status_code == 400  # needs a reason
    assert cl.post(base + "review/", {"status": "approved"}, format="json").status_code == 400
    r = cl.post(base + "review/", {"status": "verified"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "verified"
    d = CustomerDocument.objects.get(pk=doc)
    assert d.reviewed_by == c["cashier1"] and d.reviewed_at
    assert AuditLog.objects.filter(action="customer.document_reviewed").exists()


def test_staff_registers_walk_in_customer(c, outbox):
    body = {"full_name": "Walk In", "email": "walk@x.test", "phone": "+23277000111", "country": "sl"}
    r = client(c["cashier1"]).post("/api/v1/customers/", body, format="json")
    assert r.status_code == 201, r.data
    u = User.objects.get(email="walk@x.test")
    assert u.role == Role.CUSTOMER and u.tenant == c["a"] and not u.has_usable_password() and not u.consents.exists()
    code = outbox.last_code("walk@x.test")
    reset = APIClient().post("/api/v1/auth/password-reset/confirm/", {
        "email": "walk@x.test", "code": code, "new_password": "Brand-New-Passw0rd!"}, format="json")
    assert reset.status_code == 200 and User.objects.get(pk=u.pk).is_email_verified
    assert client(c["cashier1"]).post("/api/v1/customers/", body, format="json").status_code == 400  # duplicate
    assert client(c["mech1"]).post("/api/v1/customers/", {**body, "email": "z@x.test"}, format="json").status_code == 403


# ---------------- saved vehicles ----------------
def test_saved_vehicles_flow_and_isolation(c):
    cl = client(c["cust"])
    r = cl.post("/api/v1/customers/me/saved-vehicles/", {"vehicle": str(c["v1"].id)}, format="json")
    assert r.status_code == 201 and r.data["vehicle"]["name"] == "Corolla"
    cl.post("/api/v1/customers/me/saved-vehicles/", {"vehicle": str(c["v1"].id)}, format="json")  # idempotent
    assert SavedVehicle.objects.count() == 1
    assert cl.post("/api/v1/customers/me/saved-vehicles/", {"vehicle": str(c["vb"].id)}, format="json").status_code == 404
    Vehicle.objects.filter(pk=c["v2"].pk).update(status="inactive")
    assert cl.post("/api/v1/customers/me/saved-vehicles/", {"vehicle": str(c["v2"].id)}, format="json").status_code == 404
    assert len(cl.get("/api/v1/customers/me/saved-vehicles/").data["results"]) == 1
    assert client(c["cust2"]).get("/api/v1/customers/me/saved-vehicles/").data["results"] == []
    sid = r.data["id"]
    assert client(c["cust2"]).delete(f"/api/v1/customers/me/saved-vehicles/{sid}/").status_code == 404
    assert cl.delete(f"/api/v1/customers/me/saved-vehicles/{sid}/").status_code == 204
