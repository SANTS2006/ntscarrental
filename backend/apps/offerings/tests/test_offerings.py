from datetime import date, timedelta

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.fleet.models import Vehicle, VehicleBlock
from apps.fleet.tests.test_fleet import client, in_days, w  # noqa: F401
from apps.offerings.models import CatalogueLink, RentalRequest, Service
from apps.payments.models import Payment
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import eligible

SERVICE = {"name": "Airport pickup", "description": "Meet and greet", "price": "30.00", "price_unit": "per_trip"}


def enquiry(**kw):
    return {"name": "Event Planner", "email": "planner@x.test", "phone": "+23277000123", "event_type": "wedding",
            "event_date": (date.today() + timedelta(days=30)).isoformat(), "passengers": 40,
            "requirements": "White cars please", **kw}


@pytest.fixture
def o(w):
    w["a"].contact_email = "office@alpha.test"
    w["a"].save()
    return w


def make_link(o, who="admin", **kw):
    r = client(o[who]).post("/api/v1/catalogue-links/", {"label": "Front desk", **kw}, format="json")
    assert r.status_code == 201, r.data
    return CatalogueLink.objects.get(pk=r.data["id"])


# ---------------------------------------------------------------- services
def test_service_management_permissions_validation_and_public_listing(o):
    assert client(o["cashier1"]).post("/api/v1/services/", SERVICE, format="json").status_code == 403
    admin = client(o["admin"])
    r = admin.post("/api/v1/services/", SERVICE, format="json")
    assert r.status_code == 201
    assert admin.post("/api/v1/services/", {**SERVICE, "name": "airport PICKUP"}, format="json").status_code == 400
    assert admin.post("/api/v1/services/", {"name": "Tour", "price_unit": "per_day"}, format="json").status_code == 400
    assert admin.post("/api/v1/services/", {**SERVICE, "name": "Neg", "price": "-1"}, format="json").status_code == 400
    public = APIClient().get("/api/v1/public/tenants/alpha/services/").data
    assert [s["name"] for s in public] == ["Airport pickup"] and "is_active" not in public[0]
    assert APIClient().get("/api/v1/public/tenants/beta/services/").data == []
    admin.patch(f"/api/v1/services/{r.data['id']}/", {"is_active": False}, format="json")
    assert APIClient().get("/api/v1/public/tenants/alpha/services/").data == []
    assert client(o["admin_b"]).patch(f"/api/v1/services/{r.data['id']}/", {"name": "x"}, format="json").status_code == 404


# ---------------------------------------------------------------- website enquiries
def test_website_enquiry_creates_request_only_and_notifies_company(o, outbox):
    r = APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(), format="json")
    assert r.status_code == 201 and r.data["reference"].startswith("REQ-")
    req = RentalRequest.objects.get()
    assert req.tenant == o["a"] and req.status == "new" and req.source == "website"
    assert not Reservation.objects.exists() and not VehicleBlock.objects.exists() and not Payment.objects.exists()
    assert outbox.to("office@alpha.test") and not outbox.to("planner@x.test")  # no mail to unverified addresses
    assert "White cars" not in outbox.messages[0]["htmlContent"]


@pytest.mark.parametrize("bad", [
    {"event_date": "2000-01-01"}, {"event_type": "party"}, {"email": "x"}, {"passengers": 0}, {"name": ""},
])
def test_enquiry_validation(o, bad):
    assert APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(**bad), format="json").status_code == 400
    assert not RentalRequest.objects.exists()


def test_enquiry_cannot_reference_another_companys_records(o):
    foreign_service = Service.objects.create(tenant=o["b"], name="Foreign")
    r = APIClient().post("/api/v1/public/tenants/alpha/enquiries/",
                         enquiry(service=str(foreign_service.id), preferred_category=str(o["suv_b"].id)), format="json")
    assert r.status_code == 201
    req = RentalRequest.objects.get()
    assert req.service is None and req.preferred_category is None
    assert APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(vehicle=str(o["vb"].id)),
                            format="json").status_code == 400


# ---------------------------------------------------------------- QR catalogue
def test_catalogue_shows_branch_vehicles_and_counts_visits(o):
    link = make_link(o, branch=str(o["a1"].id))
    assert len(link.token) >= 20
    r = APIClient().get(f"/api/v1/public/catalogue/{link.token}/")
    assert r.status_code == 200 and [v["name"] for v in r.data["vehicles"]] == ["Corolla"]
    assert not {"vin", "registration_number"} & set(r.data["vehicles"][0])
    Vehicle.objects.filter(pk=o["v1"].pk).update(status="maintenance")
    assert APIClient().get(f"/api/v1/public/catalogue/{link.token}/").data["vehicles"] == []
    link.refresh_from_db()
    assert link.visits == 2
    CatalogueLink.objects.filter(pk=link.pk).update(is_active=False)
    assert APIClient().get(f"/api/v1/public/catalogue/{link.token}/").status_code == 404
    assert APIClient().get("/api/v1/public/catalogue/guess/").status_code == 404


def test_qr_enquiry_is_never_a_reservation_and_stays_in_its_branch(o):
    link = make_link(o, branch=str(o["a1"].id))
    url = f"/api/v1/public/catalogue/{link.token}/enquiries/"
    assert APIClient().post(url, enquiry(vehicle=str(o["v2"].id)), format="json").status_code == 400  # other branch
    r = APIClient().post(url, enquiry(event_type="booking", vehicle=str(o["v1"].id)), format="json")
    assert r.status_code == 201
    req = RentalRequest.objects.get()
    assert req.source == "qr" and req.branch == o["a1"] and req.vehicle == o["v1"]
    assert not Reservation.objects.exists() and not VehicleBlock.objects.exists()
    assert len(client(o["cashier1"]).get("/api/v1/event-requests/").data["results"]) == 1
    assert client(o["cashier2"]).get("/api/v1/event-requests/").data["results"] == []
    assert client(o["admin_b"]).get("/api/v1/event-requests/").data["results"] == []


def test_qr_png_and_link_permissions(o):
    link = make_link(o)
    r = client(o["admin"]).get(f"/api/v1/catalogue-links/{link.id}/png/")
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert client(o["cashier1"]).get("/api/v1/catalogue-links/").status_code == 403
    assert client(o["admin_b"]).get(f"/api/v1/catalogue-links/{link.id}/png/").status_code == 404
    pinned = make_link(o, "mgr1", branch=str(o["a1"].id))
    assert pinned.branch == o["a1"]
    r = client(o["mgr1"]).post("/api/v1/catalogue-links/", {"label": "x", "branch": str(o["a2"].id)}, format="json")
    assert r.status_code == 400


# ---------------------------------------------------------------- review, quote, convert
def decide(o, req, status, who="cashier1", **kw):
    return client(o[who]).post(f"/api/v1/event-requests/{req.id}/decide/", {"status": status, **kw}, format="json")


def new_request(o, **kw):
    APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(**kw), format="json")
    return RentalRequest.objects.latest("created_at")


def test_quote_approve_reject_flow(o, outbox):
    req = new_request(o)
    assert decide(o, req, "converted").status_code == 400
    assert decide(o, req, "quoted").status_code == 400  # amount needed
    assert decide(o, req, "quoted", amount="450.00", note="Two cars for a day").status_code == 200
    mail = outbox.to("planner@x.test")
    assert len(mail) == 1 and "450.00" in mail[0]["htmlContent"]
    assert decide(o, req, "approved").status_code == 200
    assert decide(o, req, "rejected").status_code == 400  # needs reason
    assert decide(o, req, "rejected", note="No drivers available").status_code == 200
    assert decide(o, req, "approved").status_code == 400  # closed
    assert decide(o, req, "reviewing", "mech1").status_code == 403
    assert AuditLog.objects.filter(action="enquiry.quoted").exists()


def test_convert_runs_normal_booking_checks(o, outbox):
    cust = User.objects.create_user("planner@x.test", "Str0ng-Pass-Phrase!", full_name="P", role=Role.CUSTOMER,
                                    tenant=o["a"], is_email_verified=True)
    req = new_request(o, vehicle=str(o["v1"].id), event_type="booking")
    body = {"pickup": in_days(5).isoformat(), "return": in_days(7).isoformat(), "accept_terms": True}
    url = f"/api/v1/event-requests/{req.id}/convert/"
    cashier = client(o["cashier1"])
    assert cashier.post(url, body, format="json").status_code == 400  # not approved
    decide(o, req, "approved")
    assert cashier.post(url, body, format="json").status_code == 400  # no licence on file
    assert not Reservation.objects.exists()
    eligible(cust)
    assert cashier.post(url, {**body, "accept_terms": False}, format="json").status_code == 400
    assert client(o["cashier2"]).post(url, body, format="json").status_code == 404  # other branch
    r = cashier.post(url, body, format="json")
    assert r.status_code == 201, r.data
    res = Reservation.objects.get()
    req.refresh_from_db()
    assert req.status == "converted" and req.reservation == res and res.source == "walk_in"
    assert res.status == "awaiting_payment" and res.total_amount > 0  # priced by the engine, not confirmed
    assert cashier.post(url, body, format="json").status_code == 400  # only once
    assert Reservation.objects.count() == 1


def test_enquiries_are_rate_limited(o):
    codes = [APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(), format="json").status_code
             for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429


def test_suspended_company_takes_no_enquiries(o):
    link = make_link(o)
    type(o["a"]).objects.filter(pk=o["a"].pk).update(status="suspended")
    assert APIClient().post("/api/v1/public/tenants/alpha/enquiries/", enquiry(), format="json").status_code == 404
    assert APIClient().get(f"/api/v1/public/catalogue/{link.token}/").status_code == 404
