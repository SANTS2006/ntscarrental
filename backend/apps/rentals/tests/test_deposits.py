import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.core import storage
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.payments.models import Payment, Refund
from apps.rentals import deposits
from apps.rentals.models import DamageRecord, DepositDispute, DepositEntry, InspectionPhoto
from apps.rentals.tests.test_rentals import give_back, handover, pay, ready, soon
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401


@pytest.fixture
def cloud(monkeypatch):
    calls = []
    monkeypatch.setattr(storage, "_upload", lambda data, folder, private: calls.append((folder, private)) or
                        {"public_id": f"{folder}/p{len(calls)}", "format": "png"})
    monkeypatch.setattr(storage, "_private_download_url", lambda pid, fmt, exp: f"https://signed.test/{pid}.{fmt}")
    return calls


def png():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "green").save(buf, "PNG")
    return SimpleUploadedFile("car.png", buf.getvalue(), content_type="image/png")


def photo(c, res, stage="return", who="mgr1", **kw):
    return client(c[who]).post(f"/api/v1/inspections/{res.id}/photos/", {"file": png(), "stage": stage, **kw},
                               format="multipart")


def returned(c, damage=True, **vehicle):
    res = ready(c, **vehicle)
    assert handover(c, res).status_code == 201
    extra = {"new_damage": [{"area": "Door", "description": "Deep dent"}]} if damage else {}
    assert give_back(c, res, **extra).status_code == 201
    res.refresh_from_db()
    return res


def deduct(c, res, who="mgr1", **kw):
    data = {"amount": "50.00", "reason": "Door dent repair", **kw}
    return client(c[who]).post(f"/api/v1/deposits/{res.id}/deductions/", data, format="json")


def new_damage(res):
    return DamageRecord.objects.get(reservation=res, found_at="return")


def statement(c, res, who="mgr1"):
    return client(c[who]).get(f"/api/v1/deposits/{res.id}/").data


# ---------------------------------------------------------------- ledger collection
def test_deposit_collected_is_recorded_separately_from_rental_income(c, outbox):
    res = soon(c)
    pay(c, res, "100.00")  # all rental, no deposit yet
    assert not DepositEntry.objects.exists()
    pay(c, res, "250.00")
    e = DepositEntry.objects.get()
    assert (e.entry_type, e.amount) == ("collected", Decimal("200.00"))
    res.refresh_from_db()
    assert res.amount_paid == Decimal("150.00")  # deposit is not counted as rental money
    s = statement(c, res)
    assert (s["required"], s["collected"], s["balance"]) == ("200.00", "200.00", "200.00")


def test_ledger_entries_cannot_be_edited_or_deleted(c, outbox):
    res = soon(c)
    pay(c, res)
    e = DepositEntry.objects.get()
    e.amount = Decimal("1")
    with pytest.raises(ValueError):
        e.save()
    with pytest.raises(ValueError):
        e.delete()


# ---------------------------------------------------------------- photos, damage, comparison
def test_photos_private_scoped_and_stage_limited(c, outbox, cloud):
    res = ready(c)
    assert photo(c, res, "return").status_code == 400  # not out yet
    r = photo(c, res, "handover", caption="Front")
    assert r.status_code == 201 and "public_id" not in r.data
    assert cloud[0][1] is True and f"/inspections/{res.pk}" in cloud[0][0]
    assert photo(c, res, "sideways").status_code == 400
    assert photo(c, res, "handover", "cust").status_code == 403
    assert photo(c, res, "handover", "admin_b").status_code == 404
    url = f"/api/v1/inspections/{res.id}/photos/{r.data['id']}/url/"
    assert client(c["cust"]).get(url).data["url"].startswith("https://signed.test/")
    assert client(c["cust2"]).get(url).status_code == 404
    assert APIClient().get(url).status_code == 401
    handover(c, res)
    give_back(c, res)
    assert photo(c, res, "handover").status_code == 400  # handover evidence is closed after return
    assert photo(c, res, "return").status_code == 201


def test_damage_records_distinguish_existing_from_new_and_compare(c, outbox):
    res = returned(c)
    kinds = {(d.found_at, d.area) for d in DamageRecord.objects.all()}
    assert kinds == {("handover", "Rear bumper"), ("return", "Door")}
    data = client(c["mgr1"]).get(f"/api/v1/inspections/{res.id}/comparison/").data
    assert data["distance_km"] == 200 and data["existing_damage"][0]["area"] == "Rear bumper"
    assert data["new_damage"][0]["area"] == "Door" and data["handover"]["mileage_km"] == 1000
    assert client(c["cust"]).get(f"/api/v1/inspections/{res.id}/comparison/").status_code == 200
    assert client(c["cust2"]).get(f"/api/v1/inspections/{res.id}/comparison/").status_code == 404


def test_damage_update_permissions(c, outbox):
    res = returned(c)
    d = new_damage(res)
    url = f"/api/v1/damages/{d.id}/"
    assert client(c["cashier1"]).patch(url, {"status": "repaired"}, format="json").status_code == 403
    assert client(c["mech1"]).patch(url, {"status": "repaired", "estimated_cost": "75.00", "severity": "moderate"},
                                    format="json").status_code == 200
    assert client(c["mech1"]).patch(url, {"estimated_cost": "-1"}, format="json").status_code == 400
    assert client(c["admin_b"]).patch(url, {"status": "open"}, format="json").status_code == 404
    client(c["mech1"]).patch(url, {"area": "Roof"}, format="json")
    d.refresh_from_db()
    assert d.area == "Door" and d.status == "repaired"


# ---------------------------------------------------------------- deductions
def test_deduction_requires_return_reason_evidence_and_permission(c, outbox):
    res = ready(c)
    assert deduct(c, res).status_code == 400  # not returned yet
    handover(c, res)
    give_back(c, res, new_damage=[{"area": "Door", "description": "Deep dent"}])
    assert deduct(c, res).status_code == 400  # no evidence
    d = new_damage(res)
    assert deduct(c, res, damage=str(d.id), reason=" ").status_code == 400
    assert deduct(c, res, damage=str(d.id), amount="200.01").status_code == 400
    old = DamageRecord.objects.get(found_at="handover")
    assert deduct(c, res, damage=str(old.id)).status_code == 400  # pre-existing damage cannot be charged
    assert deduct(c, res, "cashier1", damage=str(d.id)).status_code == 403
    assert deduct(c, res, "cust", damage=str(d.id)).status_code == 403
    assert deduct(c, res, "admin_b", damage=str(d.id)).status_code == 404
    assert not DepositEntry.objects.filter(entry_type="deduction").exists()
    r = deduct(c, res, damage=str(d.id))
    assert r.status_code == 201, r.data
    assert (r.data["deducted"], r.data["balance"]) == ("50.00", "150.00")
    e = DepositEntry.objects.get(entry_type="deduction")
    assert e.recorded_by == c["mgr1"] and e.damage == d and e.reason == "Door dent repair"
    assert any(m["subject"].startswith("Deposit deduction") for m in outbox.to("cust@a.test"))
    assert AuditLog.objects.filter(action="deposit.deducted").exists()


def test_photo_evidence_must_belong_to_the_rental(c, outbox, cloud):
    res = returned(c, damage=False)
    other = InspectionPhoto.objects.none()
    assert deduct(c, res, evidence=["00000000-0000-0000-0000-000000000009"]).status_code == 400
    pid = photo(c, res).data["id"]
    assert deduct(c, res, evidence=[pid]).status_code == 201
    assert not other


def test_deduction_can_settle_return_charges(c, outbox):
    res = ready(c)
    handover(c, res)
    give_back(c, res, other_charges=[{"label": "Cleaning", "amount": "30.00"}])
    res.refresh_from_db()
    assert deduct(c, res, amount="31.00", apply_to_charges=True).status_code == 400  # more than outstanding
    r = deduct(c, res, amount="30.00", reason="Cleaning", apply_to_charges=True)
    assert r.status_code == 201 and r.data["outstanding_charges"] == "0.00" and r.data["balance"] == "170.00"


# ---------------------------------------------------------------- release and refunds
def test_release_goes_through_refund_approval_and_updates_ledger(c, outbox):
    res = returned(c)
    deduct(c, res, damage=str(new_damage(res).id))
    url = f"/api/v1/deposits/{res.id}/release/"
    mgr, admin = client(c["mgr1"]), client(c["admin"])
    assert mgr.post(url, {"amount": "200.00"}, format="json").status_code == 400  # 50 was deducted
    assert client(c["cashier1"]).post(url, {"amount": "10.00"}, format="json").status_code == 403
    r = mgr.post(url, {"amount": "150.00", "reason": "Balance back"}, format="json")
    assert r.status_code == 201, r.data
    assert mgr.post(url, {"amount": "1.00"}, format="json").status_code == 400  # already spoken for
    rf = Refund.objects.get()
    assert rf.kind == "deposit" and statement(c, res)["balance"] == "150.00" and statement(c, res)["available"] == "0.00"
    admin.post(f"/api/v1/refunds/{rf.id}/approve/")
    assert admin.post(f"/api/v1/refunds/{rf.id}/process/", {"reference": "MM-1"}, format="json").status_code == 200
    s = statement(c, res)
    assert (s["collected"], s["deducted"], s["refunded"], s["balance"]) == ("200.00", "50.00", "150.00", "0.00")
    res.refresh_from_db()
    assert res.amount_paid == Decimal("150.00")  # rental income untouched by a deposit refund


def test_deducted_deposit_cannot_be_refunded_through_ordinary_refunds(c, outbox):
    res = returned(c)
    deduct(c, res, amount="200.00", damage=str(new_damage(res).id))
    p = Payment.objects.get()
    r = client(c["mgr1"]).post("/api/v1/refunds/", {"payment": str(p.id), "amount": "200.00", "reason": "x"}, format="json")
    assert r.status_code == 400
    assert client(c["mgr1"]).post("/api/v1/refunds/", {"payment": str(p.id), "amount": "150.00", "reason": "x"},
                                  format="json").status_code == 201


def test_overpayment_refund_does_not_touch_deposit_or_rental(c, outbox):
    res = soon(c)
    pay(c, res)
    first = Payment.objects.get()
    extra = Payment.objects.create(tenant=first.tenant, reference="PAY-X", reservation=res, customer=first.customer,
                                   method="cash", status="succeeded", currency="SLE", amount=Decimal("40"))
    rf = Refund.objects.create(tenant=first.tenant, payment=extra, amount=Decimal("40"), reason="Overpayment",
                               system_generated=True, status="approved")
    assert client(c["admin"]).post(f"/api/v1/refunds/{rf.id}/process/", {"reference": "R"}, format="json").status_code == 200
    res.refresh_from_db()
    assert (res.amount_paid, res.deposit_paid) == (Decimal("150.00"), Decimal("200.00"))
    assert deposits.balance(res) == Decimal("200")


# ---------------------------------------------------------------- disputes
def test_dispute_lifecycle_upheld_reverses_deduction(c, outbox):
    res = returned(c)
    deduct(c, res, damage=str(new_damage(res).id))
    entry = DepositEntry.objects.get(entry_type="deduction")
    url = f"/api/v1/deposits/entries/{entry.id}/dispute/"
    cust = client(c["cust"])
    assert client(c["cust2"]).post(url, {"message": "That is not my damage"}, format="json").status_code == 404
    assert client(c["mgr1"]).post(url, {"message": "That is not my damage"}, format="json").status_code == 403
    assert cust.post(url, {"message": "no"}, format="json").status_code == 400
    r = cust.post(url, {"message": "That dent was there before I collected it"}, format="json")
    assert r.status_code == 201
    assert cust.post(url, {"message": "Another complaint about it"}, format="json").status_code == 400
    rows = client(c["mgr1"]).get("/api/v1/deposits/disputes/").data
    assert rows[0]["status"] == "open" and client(c["admin_b"]).get("/api/v1/deposits/disputes/").data == []
    resolve = f"/api/v1/deposits/disputes/{r.data['id']}/resolve/"
    assert client(c["mgr1"]).post(resolve, {"uphold": True}, format="json").status_code == 400  # reason needed
    assert client(c["mgr1"]).post(resolve, {"uphold": True, "resolution": "Photos agree"}, format="json").status_code == 200
    assert client(c["mgr1"]).post(resolve, {"uphold": False, "resolution": "again"}, format="json").status_code == 400
    assert deposits.balance(res) == Decimal("200")
    assert DepositEntry.objects.get(entry_type="reversal").reverses == entry
    assert DepositDispute.objects.get().status == "upheld"
    assert cust.post(url, {"message": "That is not my damage at all"}, format="json").status_code == 400  # reversed
    data = cust.get(f"/api/v1/deposits/{res.id}/").data
    assert [e["entry_type"] for e in data["entries"]] == ["collected", "deduction", "reversal"]
    assert data["entries"][1]["reversed"] is True


def test_statement_visibility(c, outbox):
    res = returned(c)
    url = f"/api/v1/deposits/{res.id}/"
    assert client(c["cust"]).get(url).status_code == 200
    assert client(c["cust2"]).get(url).status_code == 404
    assert client(c["admin_b"]).get(url).status_code == 404
    assert client(c["mech1"]).get(url).status_code == 403
    assert Reservation.objects.get(pk=res.pk).deposit_amount == Decimal("200.00")
