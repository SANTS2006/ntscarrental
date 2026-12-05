from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle, VehicleBlock, VehicleTransfer
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.payments.models import Payment
from apps.rentals.models import AgreementSignature, RentalAgreement, ReturnInspection, VehicleHandover, VehicleReturn
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401
from apps.tenants.models import TenantSettings


def soon(c, v="v1", return_branch="a1", **vehicle):
    """A reservation starting in two hours (so it can be collected)."""
    if vehicle:
        Vehicle.objects.filter(pk=c[v].pk).update(**vehicle)
    start = timezone.now() + timedelta(hours=2)
    r = client(c["cust"]).post("/api/v1/reservations/", {
        "vehicle": str(c[v].id), "pickup": start.isoformat(), "return": (start + timedelta(days=3)).isoformat(),
        "return_branch": str(c[return_branch].id), "accept_terms": True}, format="json")
    assert r.status_code == 201, r.data
    return Reservation.objects.get(pk=r.data["id"])


def pay(c, res, amount="350.00", who="cashier1"):
    r = client(c[who]).post("/api/v1/payments/record/", {"reservation": str(res.id), "amount": amount, "method": "cash"},
                            format="json")
    assert r.status_code == 201, r.data


def sign(c, res, who="cust", **kw):
    a = RentalAgreement.objects.get(reservation=res)
    return client(c[who]).post(f"/api/v1/rental-agreements/{a.id}/sign/",
                               {"typed_name": "Cust Customer", "accept": True, **kw}, format="json")


def ready(c, **kw):
    res = soon(c, **kw)
    pay(c, res)
    assert sign(c, res).status_code == 200
    return res


HANDOVER = {"identity_verified": True, "licence_verified": True, "mileage_km": 1000, "fuel_level": 8,
            "existing_damage": [{"area": "Rear bumper", "description": "Small scratch"}],
            "accessories": ["Spare wheel", "Jack"], "customer_ack_name": "Cust Customer"}


def handover(c, res, who="cashier1", **kw):
    if who == "cashier1":  # cashiers lack handover.process by default; use the branch manager
        who = "mgr1"
    return client(c[who]).post(f"/api/v1/handovers/{res.id}/", {**HANDOVER, **kw}, format="json")


def give_back(c, res, who="mgr1", **kw):
    data = {"mileage_km": 1200, "fuel_level": 8, **kw}
    return client(c[who]).post(f"/api/v1/returns/{res.id}/", data, format="json")


# ---------------------------------------------------------------- agreements
def test_agreement_issued_on_confirmation_with_frozen_content(c, outbox):
    res = soon(c)
    assert not RentalAgreement.objects.exists()  # not confirmed yet
    pay(c, res)
    a = RentalAgreement.objects.get()
    assert a.number.startswith("ALP-A-") and a.status == "issued"
    assert a.content["reservation"] == res.reference and a.content["vehicle"]["registration_number"] == "SLA-001"
    assert a.content["rental_price"] == "150.00" and a.content["security_deposit"] == "200.00"
    Vehicle.objects.filter(pk=c["v1"].pk).update(registration_number="CHANGED")
    a.refresh_from_db()
    assert a.content["vehicle"]["registration_number"] == "SLA-001"


def test_agreement_cannot_be_modified_or_deleted(c, outbox):
    res = soon(c)
    pay(c, res)
    a = RentalAgreement.objects.get()
    a.content = {**a.content, "rental_price": "1.00"}
    with pytest.raises(ValueError):
        a.save()
    with pytest.raises(ValueError):
        a.save(update_fields=["content"])
    with pytest.raises(ValueError):
        a.delete()


def test_customer_signature_is_recorded_against_content_hash(c, outbox):
    res = soon(c)
    pay(c, res)
    assert sign(c, res, accept=False).status_code == 400
    assert sign(c, res, typed_name=" ").status_code == 400
    assert sign(c, res, "cust2").status_code == 404  # someone else's agreement
    assert sign(c, res).status_code == 200
    assert sign(c, res).status_code == 400  # only once
    s = AgreementSignature.objects.get()
    a = RentalAgreement.objects.get()
    assert s.role == "customer" and s.content_hash == a.content_hash and a.status == "signed" and s.ip_address
    assert AuditLog.objects.filter(action="agreement.signed").exists()


def test_tampered_agreement_cannot_be_signed(c, outbox):
    res = soon(c)
    pay(c, res)
    a = RentalAgreement.objects.get()
    RentalAgreement.objects.filter(pk=a.pk).update(content={**a.content, "rental_price": "0.01"})  # bypass save()
    r = sign(c, res)
    assert r.status_code == 400 and "integrity" in r.data["error"]["message"]
    assert not AgreementSignature.objects.exists()


def test_agreement_access_and_pdf(c, outbox):
    res = soon(c)
    pay(c, res)
    a = RentalAgreement.objects.get()
    url = f"/api/v1/rental-agreements/{a.id}/pdf/"
    r = client(c["cust"]).get(url)
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert r["Cache-Control"] == "private, no-store"
    assert client(c["mgr1"]).get(url).status_code == 200
    assert client(c["cust2"]).get(url).status_code == 404
    assert client(c["admin_b"]).get(url).status_code == 404
    assert client(c["mech1"]).get(url).status_code == 403
    assert APIClient().get(url).status_code == 401


def test_pdf_survives_markup_in_user_text(c, outbox):
    res = soon(c)
    type(c["cust"]).objects.filter(pk=c["cust"].pk).update(full_name="<b>Evil</b> & <unclosed")
    pay(c, res)
    a = RentalAgreement.objects.get()
    assert client(c["admin"]).get(f"/api/v1/rental-agreements/{a.id}/pdf/").content.startswith(b"%PDF")


# ---------------------------------------------------------------- handover
def test_handover_requires_payment_signature_and_checks(c, outbox):
    res = soon(c)
    assert handover(c, res).status_code == 400  # not confirmed
    pay(c, res, "100.00")
    assert handover(c, res).status_code == 400
    pay(c, res, "250.00")
    assert "signed" in handover(c, res).data["error"]["message"]
    sign(c, res)
    assert handover(c, res, identity_verified=False).status_code == 400
    assert handover(c, res, licence_verified=False).status_code == 400
    assert handover(c, res, fuel_level=9).status_code == 400
    assert handover(c, res, customer_ack_name="").status_code == 400
    Vehicle.objects.filter(pk=c["v1"].pk).update(mileage_km=5000)
    assert handover(c, res, mileage_km=100).status_code == 400
    Vehicle.objects.filter(pk=c["v1"].pk).update(mileage_km=0, status="damaged")
    assert handover(c, res).status_code == 400
    assert not VehicleHandover.objects.exists()


def test_successful_handover_activates_rental(c, outbox):
    res = ready(c)
    r = handover(c, res)
    assert r.status_code == 201, r.data
    res.refresh_from_db()
    v = Vehicle.objects.get(pk=c["v1"].pk)
    assert res.status == "active" and v.status == "rented" and v.mileage_km == 1000
    assert VehicleBlock.objects.get(reference_id=res.pk).kind == "rental"
    assert [h.to_status for h in res.history.all()][-3:] == ["awaiting_collection", "collected", "active"]
    h = VehicleHandover.objects.get()
    assert h.performed_by == c["mgr1"] and h.existing_damage[0]["area"] == "Rear bumper"
    assert AuditLog.objects.filter(action="vehicle.handed_over").exists()
    assert handover(c, res).status_code == 400  # not twice
    with pytest.raises(ValueError):
        h.save()


def test_handover_too_early_and_permissions_and_scope(c, outbox):
    res = ready(c)
    assert client(c["cashier1"]).post(f"/api/v1/handovers/{res.id}/", HANDOVER, format="json").status_code == 403
    assert client(c["cust"]).post(f"/api/v1/handovers/{res.id}/", HANDOVER, format="json").status_code == 403
    assert client(c["admin_b"]).post(f"/api/v1/handovers/{res.id}/", HANDOVER, format="json").status_code == 404
    Reservation.objects.filter(pk=res.pk).update(start_at=timezone.now() + timedelta(days=5),
                                                end_at=timezone.now() + timedelta(days=8))
    assert "too early" in handover(c, res).data["error"]["message"]


def test_vehicle_still_out_cannot_be_handed_over_again(c, outbox):
    res = ready(c)
    assert handover(c, res).status_code == 201
    second = Reservation.objects.get(pk=res.pk)
    second.pk, second.reference, second.status, second.idempotency_key = None, "ALP-X-2", "confirmed", ""
    second.save()
    RentalAgreement.objects.create(tenant=c["a"], reservation=second, number="X2", content={}, content_hash="x",
                                   status="signed")
    Reservation.objects.filter(pk=second.pk).update(amount_paid=Decimal("150"), deposit_paid=Decimal("200"))
    Vehicle.objects.filter(pk=c["v1"].pk).update(status="available")
    assert "still out" in handover(c, second).data["error"]["message"]


# ---------------------------------------------------------------- return
def test_return_on_time_no_charges_then_inspection_completes(c, outbox):
    res = ready(c)
    handover(c, res)
    r = give_back(c, res)
    assert r.status_code == 201, r.data
    assert r.data["total_charges"] == "0.00" or r.data["total_charges"] == "0"
    res.refresh_from_db()
    v = Vehicle.objects.get(pk=c["v1"].pk)
    assert res.status == "returned" and v.status == "awaiting_inspection" and v.mileage_km == 1200
    assert not VehicleBlock.objects.filter(reference_id=res.pk, released_at__isnull=True).exists()
    insp = client(c["mgr1"]).post(f"/api/v1/inspections/{res.id}/", {"passed": True}, format="json")
    assert insp.status_code == 200
    res.refresh_from_db()
    v.refresh_from_db()
    assert res.status == "completed" and v.status == "available" and ReturnInspection.objects.get().passed


def test_failed_inspection_marks_vehicle_damaged_and_needs_reason(c, outbox):
    res = ready(c)
    handover(c, res)
    give_back(c, res)
    url = f"/api/v1/inspections/{res.id}/"
    assert client(c["mgr1"]).post(url, {"passed": False}, format="json").status_code == 400
    assert client(c["mgr1"]).post(url, {"passed": "yes"}, format="json").status_code == 400
    assert client(c["mgr1"]).post(url, {"passed": False, "notes": "Cracked windscreen"}, format="json").status_code == 200
    assert Vehicle.objects.get(pk=c["v1"].pk).status == "damaged"


def test_return_charges_late_mileage_fuel_and_other_are_computed_server_side(c, outbox):
    TenantSettings.objects.filter(tenant=c["a"]).update(fuel_price_per_litre="2.00", late_grace_minutes=60)
    res = ready(c, included_km_per_day=100, extra_mileage_charge="0.50", late_return_charge="40.00",
                fuel_tank_litres=48)
    handover(c, res)
    Vehicle.objects.filter(pk=c["v1"].pk).update(included_km_per_day=100000, late_return_charge="1.00")  # later edits ignored
    now = timezone.now()
    Reservation.objects.filter(pk=res.pk).update(start_at=now - timedelta(days=4), end_at=now - timedelta(hours=26))
    r = give_back(c, res, mileage_km=1000 + 450, fuel_level=4,
                  other_charges=[{"label": "Cleaning", "amount": "15.00"}], total_charges="0", charges=[])
    assert r.status_code == 201, r.data
    got = {x["type"]: x["amount"] for x in r.data["charges"]}
    assert got == {"late": "80.00", "mileage": "75.00", "fuel": "48.00", "other": "15.00"}  # 2 days, 150 km, 24 L
    assert r.data["total_charges"] == "218.00"
    res.refresh_from_db()
    assert res.extra_charges == Decimal("218.00") and res.total_amount == Decimal("150.00")  # booking price untouched
    data = client(c["cust"]).get(f"/api/v1/reservations/{res.id}/").data
    assert data["balance_due"] == "218.00"


def test_return_charges_can_be_paid_after_return(c, outbox):
    res = ready(c, late_return_charge="40.00")
    handover(c, res)
    now = timezone.now()
    Reservation.objects.filter(pk=res.pk).update(start_at=now - timedelta(days=4), end_at=now - timedelta(hours=5))
    give_back(c, res)
    pay(c, res, "40.00")
    res.refresh_from_db()
    assert res.amount_paid == Decimal("190.00") and res.deposit_paid == Decimal("200.00")
    assert Payment.objects.count() == 2


def test_grace_period_means_no_late_fee(c, outbox):
    res = ready(c, late_return_charge="40.00")
    handover(c, res)
    now = timezone.now()
    Reservation.objects.filter(pk=res.pk).update(start_at=now - timedelta(days=3), end_at=now - timedelta(minutes=30))
    assert give_back(c, res).data["charges"] == []


def test_return_validation_and_permissions(c, outbox):
    res = ready(c)
    assert give_back(c, res).status_code == 400  # not active yet
    handover(c, res)
    assert give_back(c, res, mileage_km=500).status_code == 400
    assert give_back(c, res, other_charges=[{"label": "x", "amount": "-5"}]).status_code == 400
    assert give_back(c, res, "cashier2").status_code == 403 or give_back(c, res, "cashier2").status_code == 404
    assert give_back(c, res, "admin_b").status_code == 404
    assert not VehicleReturn.objects.exists()


def test_one_way_return_moves_vehicle_and_return_branch_staff_can_process(c, outbox):
    mgr2 = type(c["mgr1"]).objects.create_user("mgr2@a.test", "Str0ng-Pass-Phrase!", full_name="M2",
                                               role="branch_manager", tenant=c["a"], branch=c["a2"], is_email_verified=True)
    res = ready(c, return_branch="a2")
    handover(c, res)
    c["mgr2"] = mgr2
    board = client(mgr2).get("/api/v1/rentals/board/").data
    assert [x["reference"] for x in board["active"]] == [res.reference]
    assert give_back(c, res, "mgr2").status_code == 201
    v = Vehicle.objects.get(pk=c["v1"].pk)
    assert v.branch == c["a2"] and VehicleTransfer.objects.get().to_branch == c["a2"]


def test_overdue_rental_blocks_new_near_term_bookings(c, outbox):
    res = ready(c)
    handover(c, res)
    now = timezone.now()
    VehicleBlock.objects.filter(reference_id=res.pk).update(start_at=now - timedelta(days=4), end_at=now - timedelta(hours=3))
    start = now + timedelta(hours=1)
    assert c["v1"] not in fleet.search_available(c["a"], start, start + timedelta(days=1))
    with pytest.raises(fleet.ConflictError):
        fleet.create_block(tenant=c["a"], vehicle_id=c["v1"].id, start=start, end=start + timedelta(days=1), kind="hold")
    later = now + timedelta(days=5)
    assert c["v1"] in fleet.search_available(c["a"], later, later + timedelta(days=1))


def test_board_and_report_pdfs_scoped(c, outbox):
    res = ready(c)
    assert [x["reference"] for x in client(c["mgr1"]).get("/api/v1/rentals/board/").data["collections"]] == [res.reference]
    assert client(c["admin_b"]).get("/api/v1/rentals/board/").data["collections"] == []
    assert client(c["mech1"]).get("/api/v1/rentals/board/").status_code == 403
    handover(c, res)
    give_back(c, res, new_damage=[{"area": "Door", "description": "Dent"}])
    for kind in ("handovers", "returns"):
        url = f"/api/v1/{kind}/{res.id}/pdf/"
        assert client(c["cust"]).get(url).content.startswith(b"%PDF")
        assert client(c["mgr1"]).get(url).status_code == 200
        assert client(c["cust2"]).get(url).status_code == 404
    assert len(client(c["mgr1"]).get("/api/v1/rentals/board/").data["inspections"]) == 1
