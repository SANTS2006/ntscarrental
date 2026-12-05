import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.core import storage
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle, VehicleBlock
from apps.fleet.tests.test_fleet import client, in_days, mk_user, w  # noqa: F401
from apps.maintenance import services
from apps.maintenance.models import Expense, FleetDocument, MaintenanceRecord, MaintenanceType
from apps.rentals.models import DamageRecord


@pytest.fixture
def m(w):
    services.seed_default_types(w["a"])
    services.seed_default_types(w["b"])
    w["oil"] = MaintenanceType.objects.get(tenant=w["a"], name="Oil change")
    w["repair"] = MaintenanceType.objects.get(tenant=w["a"], name="Accident repair")
    w["acct"] = mk_user("acct@a.test", Role.ACCOUNTANT, w["a"])
    return w


def job(m, who="fleet1", v="v1", start=3, end=4, mtype="oil", **kw):
    body = {"vehicle": str(m[v].id), "maintenance_type": str(m[mtype].id), "description": "Service",
            "start_at": in_days(start).isoformat(), "end_at": in_days(end).isoformat(), **kw}
    return client(m[who]).post("/api/v1/maintenance/", body, format="json")


def act(m, jid, verb, who="fleet1", **body):
    return client(m[who]).post(f"/api/v1/maintenance/{jid}/{verb}/", body, format="json")


def test_default_types_seeded_and_custom_types_unique(m):
    assert MaintenanceType.objects.filter(tenant=m["a"]).count() == 10
    c = client(m["admin"])
    assert c.post("/api/v1/maintenance-types/", {"name": "Detailing"}, format="json").status_code == 201
    assert c.post("/api/v1/maintenance-types/", {"name": "detailing"}, format="json").status_code == 400
    assert client(m["fleet1"]).post("/api/v1/maintenance-types/", {"name": "X"}, format="json").status_code == 403


def test_scheduled_job_blocks_availability(m):
    r = job(m)
    assert r.status_code == 201, r.data
    assert VehicleBlock.objects.get().kind == "maintenance"
    assert m["v1"] not in fleet.search_available(m["a"], in_days(3), in_days(4))
    assert m["v1"] in fleet.search_available(m["a"], in_days(10), in_days(11))
    assert job(m).status_code == 409  # overlapping job


def test_job_cannot_overlap_a_reservation(m):
    fleet.create_block(tenant=m["a"], vehicle_id=m["v1"].id, start=in_days(3), end=in_days(5), kind="reservation")
    assert job(m).status_code == 409 and not MaintenanceRecord.objects.exists()


def test_start_complete_flow_updates_vehicle_and_creates_one_expense(m):
    jid = job(m, service_provider="Joe's Garage").data["id"]
    assert act(m, jid, "start").status_code == 200
    assert Vehicle.objects.get(pk=m["v1"].pk).status == "maintenance"
    assert act(m, jid, "start").status_code == 400
    r = act(m, jid, "complete", cost="120.50", mileage_km=5000, next_service_date="2030-01-01",
            next_service_mileage=10000)
    assert r.status_code == 200, r.data
    v = Vehicle.objects.get(pk=m["v1"].pk)
    assert (v.status, v.mileage_km, v.next_service_mileage) == ("available", 5000, 10000)
    assert v.next_service_date == date(2030, 1, 1)
    assert v in fleet.search_available(m["a"], in_days(3), in_days(4))
    e = Expense.objects.get()
    assert (e.amount, e.category, e.vendor, e.vehicle_id) == (Decimal("120.50"), "maintenance", "Joe's Garage", v.pk)
    assert act(m, jid, "complete", cost="1").status_code == 400 and Expense.objects.count() == 1
    assert AuditLog.objects.filter(action="maintenance.completed").exists()


def test_complete_validation_and_cancel(m):
    Vehicle.objects.filter(pk=m["v1"].pk).update(mileage_km=900)
    jid = job(m).data["id"]
    assert act(m, jid, "complete", cost="-1").status_code == 400
    assert act(m, jid, "complete", mileage_km=100).status_code == 400
    assert act(m, jid, "cancel").status_code == 200
    assert m["v1"] in fleet.search_available(m["a"], in_days(3), in_days(4)) and not Expense.objects.exists()


def test_repairing_damage_returns_vehicle_to_service(m):
    Vehicle.objects.filter(pk=m["v1"].pk).update(status="damaged")
    d = DamageRecord.objects.create(tenant=m["a"], vehicle=m["v1"], found_at="return", area="Door", description="Dent")
    jid = job(m, mtype="repair", damage=str(d.id)).data["id"]
    assert act(m, jid, "complete", cost="80").status_code == 200
    d.refresh_from_db()
    assert d.status == "repaired" and Vehicle.objects.get(pk=m["v1"].pk).status == "available"
    assert Expense.objects.get().category == "repairs"


def test_scoping_roles_and_mechanic_assignment(m):
    assert job(m, v="v2").status_code == 404  # other branch
    assert job(m, v="vb").status_code == 404
    assert job(m, who="cashier1").status_code == 403
    mine = job(m, assigned_to=str(m["mech1"].id)).data["id"]
    other = job(m, start=10, end=11, assigned_to=str(m["fleet1"].id)).data["id"]
    seen = {r["id"] for r in client(m["mech1"]).get("/api/v1/maintenance/").data["results"]}
    assert mine in seen and other not in seen
    assert act(m, other, "start", "mech1").status_code == 404
    assert client(m["admin_b"]).get(f"/api/v1/maintenance/{mine}/").status_code == 404
    assert APIClient().get("/api/v1/maintenance/").status_code == 401


def expense(m, who="acct", **kw):
    body = {"category": "fuel", "amount": "40.00", "expense_date": timezone.now().date().isoformat(),
            "description": "Fuel", "vehicle": str(m["v1"].id), **kw}
    return client(m[who]).post("/api/v1/expenses/", body, format="json")


def test_expenses_validation_scope_and_voiding(m):
    r = expense(m)
    assert r.status_code == 201, r.data
    e = Expense.objects.get()
    assert e.currency == "SLE" and e.branch == m["a1"] and e.recorded_by == m["acct"]
    assert expense(m, amount="0").status_code == 400
    assert expense(m, expense_date="2999-01-01").status_code == 400
    assert expense(m, vehicle=str(m["vb"].id)).status_code == 400
    assert expense(m, branch=str(m["b1"].id)).status_code == 400
    assert expense(m, "fleet1").status_code == 403
    assert expense(m, "mgr1", vehicle=str(m["v2"].id)).status_code == 400  # other branch's vehicle
    url = f"/api/v1/expenses/{e.id}/void/"
    assert client(m["acct"]).post(url, {}, format="json").status_code == 400
    assert client(m["acct"]).post(url, {"reason": "Entered twice"}, format="json").status_code == 200
    assert client(m["acct"]).post(url, {"reason": "again"}, format="json").status_code == 400
    assert client(m["acct"]).patch(f"/api/v1/expenses/{e.id}/", {"amount": "1"}, format="json").status_code == 404
    assert client(m["admin_b"]).get("/api/v1/expenses/").data["results"] == []


def test_reminders_for_expiries_and_mileage(m, outbox):
    today = timezone.now().date()
    Vehicle.objects.filter(pk=m["v1"].pk).update(insurance_expiry=today - timedelta(days=1),
                                                registration_expiry=today + timedelta(days=10),
                                                roadworthiness_expiry=today + timedelta(days=200),
                                                next_service_mileage=1000, mileage_km=700)
    items = client(m["admin"]).get("/api/v1/maintenance/reminders/").data
    kinds = {i["type"]: i["overdue"] for i in items}
    assert kinds == {"insurance_expiry": True, "registration_expiry": False, "next_service_mileage": False}
    assert client(m["cashier2"]).get("/api/v1/maintenance/reminders/").data == []  # other branch
    sent = services.send_reminder_digests(today)
    assert sent == 2  # company admin + the manager of that branch
    assert services.send_reminder_digests(today) == 2 and len(outbox.to("admin@a.test")) == 1  # de-duplicated
    assert not outbox.to("admin@b.test")


def test_documents_private_and_scoped(m, monkeypatch):
    calls = []
    monkeypatch.setattr(storage, "_upload", lambda d, folder, private: calls.append(private) or
                        {"public_id": f"{folder}/d{len(calls)}", "format": "png"})
    monkeypatch.setattr(storage, "_private_download_url", lambda pid, fmt, exp: "https://signed.test/x")
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "PNG")
    f = lambda: SimpleUploadedFile("c.png", buf.getvalue(), content_type="image/png")  # noqa: E731
    url = f"/api/v1/vehicles/{m['v1'].id}/documents/"
    r = client(m["fleet1"]).post(url, {"file": f(), "doc_type": "insurance", "expiry_date": "2030-05-01"},
                                 format="multipart")
    assert r.status_code == 201 and calls == [True] and "public_id" not in r.data
    assert client(m["fleet1"]).post(url, {"file": f(), "doc_type": "selfie"}, format="multipart").status_code == 400
    assert client(m["cashier1"]).get(url).status_code == 403
    doc = FleetDocument.objects.get()
    assert client(m["fleet1"]).get(f"/api/v1/fleet-documents/{doc.id}/url/").data["url"].startswith("https://signed")
    assert client(m["admin_b"]).get(f"/api/v1/fleet-documents/{doc.id}/url/").status_code == 404
    assert AuditLog.objects.filter(action="fleet.document_viewed").exists()


def test_profitability_excludes_voided_and_respects_scope(m):
    expense(m, amount="100.00")
    bad = expense(m, amount="999.00").data["id"]
    client(m["acct"]).post(f"/api/v1/expenses/{bad}/void/", {"reason": "mistake"}, format="json")
    data = client(m["acct"]).get("/api/v1/maintenance/profitability/").data
    row = next(r for r in data["vehicles"] if r["vehicle"] == str(m["v1"].id))
    assert (row["expenses"], row["rental_income"], row["profit"]) == ("100.00", "0.00", "-100.00")
    assert client(m["cashier1"]).get("/api/v1/maintenance/profitability/").status_code == 403
    assert {r["vehicle"] for r in client(m["mgr1"]).get("/api/v1/maintenance/profitability/").data["vehicles"]} == {str(m["v1"].id)}
    assert client(m["acct"]).get("/api/v1/maintenance/profitability/?from=2030-02-01&to=2030-01-01").status_code == 400
