from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.branches.models import Branch
from apps.fleet import services
from apps.fleet.models import Vehicle, VehicleBlock, VehicleCategory, VehicleTransfer
from apps.staff.models import StaffProfile
from apps.tenants.models import Tenant, TenantSettings

PW = "Str0ng-Pass-Phrase!"


def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def mk_user(email, role, tenant, branch=None):
    u = User.objects.create_user(email, PW, full_name=email, role=role, tenant=tenant, branch=branch,
                                 is_email_verified=True)
    StaffProfile.objects.create(user=u, tenant=tenant)
    return u


def mk_vehicle(tenant, branch, category, reg="SLA-001", **kw):
    data = dict(name="Corolla", manufacturer="Toyota", model="Corolla", year=2022, seats=5, doors=4,
                transmission="automatic", fuel_type="petrol", daily_rate="50.00", security_deposit="200.00")
    data.update(kw)
    return Vehicle.objects.create(tenant=tenant, branch=branch, category=category, registration_number=reg, **data)


def in_days(n, hour=9):
    d = timezone.now().replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=n)
    return d


@pytest.fixture
def w(db):
    a = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active")
    b = Tenant.objects.create(name="Beta", slug="beta", country="SL", status="active")
    for t in (a, b):
        TenantSettings.objects.create(tenant=t, timezone="Africa/Freetown")
        services.seed_default_categories(t)
    a1 = Branch.objects.create(tenant=a, name="A1", code="A1", country="SL", city="Freetown")
    a2 = Branch.objects.create(tenant=a, name="A2", code="A2", country="SL", city="Bo")
    b1 = Branch.objects.create(tenant=b, name="B1", code="B1", country="SL", city="Freetown")
    suv_a = VehicleCategory.objects.get(tenant=a, name="SUV")
    suv_b = VehicleCategory.objects.get(tenant=b, name="SUV")
    return {
        "a": a, "b": b, "a1": a1, "a2": a2, "b1": b1, "suv_a": suv_a, "suv_b": suv_b,
        "admin": mk_user("admin@a.test", Role.COMPANY_ADMIN, a),
        "admin_b": mk_user("admin@b.test", Role.COMPANY_ADMIN, b),
        "mgr1": mk_user("mgr1@a.test", Role.BRANCH_MANAGER, a, a1),
        "fleet1": mk_user("fleet1@a.test", Role.FLEET_OFFICER, a, a1),
        "cashier1": mk_user("cash1@a.test", Role.CASHIER, a, a1),
        "mech1": mk_user("mech1@a.test", Role.MECHANIC, a, a1),
        "cashier2": mk_user("cash2@a.test", Role.CASHIER, a, a2),
        "customer": User.objects.create_user("c@a.test", PW, full_name="C", role=Role.CUSTOMER, tenant=a,
                                             is_email_verified=True),
        "v1": mk_vehicle(a, a1, suv_a, "SLA-001"),
        "v2": mk_vehicle(a, a2, suv_a, "SLA-002", name="RAV4"),
        "vb": mk_vehicle(b, b1, suv_b, "SLB-001"),
    }


def payload(w, **over):
    return {"name": "Hilux", "manufacturer": "Toyota", "model": "Hilux", "year": 2023, "registration_number": "sl a 9",
            "category": str(w["suv_a"].id), "branch": str(w["a1"].id), "seats": 5, "transmission": "manual",
            "fuel_type": "diesel", "daily_rate": "80.00", "security_deposit": "300.00", **over}


# ---------- categories ----------
def test_default_categories_seeded_for_new_company(w):
    assert VehicleCategory.objects.filter(tenant=w["a"]).count() == 12


def test_custom_category_and_case_insensitive_duplicates(w):
    c = client(w["admin"])
    assert c.post("/api/v1/vehicle-categories/", {"name": "Wedding"}, format="json").status_code == 201
    assert c.post("/api/v1/vehicle-categories/", {"name": "suv"}, format="json").status_code == 400
    assert client(w["admin_b"]).post("/api/v1/vehicle-categories/", {"name": "Wedding"}, format="json").status_code == 201


def test_categories_isolated_between_companies(w):
    names = {r["id"] for r in client(w["admin"]).get("/api/v1/vehicle-categories/").data["results"]}
    assert str(w["suv_b"].id) not in names and str(w["suv_a"].id) in names
    assert client(w["admin"]).patch(f"/api/v1/vehicle-categories/{w['suv_b'].id}/", {"name": "x"},
                                    format="json").status_code == 404


# ---------- vehicle CRUD, permissions, isolation ----------
def test_admin_creates_vehicle_normalising_registration(w):
    r = client(w["admin"]).post("/api/v1/vehicles/", payload(w), format="json")
    assert r.status_code == 201, r.data
    v = Vehicle.objects.get(pk=r.data["id"])
    assert v.registration_number == "SLA9" and v.tenant == w["a"] and v.status == "available"
    assert AuditLog.objects.filter(action="vehicle.created", resource_id=str(v.id)).exists()


def test_registration_unique_per_company_not_global(w):
    c = client(w["admin"])
    assert c.post("/api/v1/vehicles/", payload(w, registration_number="SLA-001"), format="json").status_code == 400
    assert client(w["admin_b"]).post("/api/v1/vehicles/", payload(w, registration_number="SLA-001",
                                                                  category=str(w["suv_b"].id),
                                                                  branch=str(w["b1"].id)), format="json").status_code == 201


@pytest.mark.parametrize("over", [
    {"daily_rate": "0"}, {"daily_rate": "-5"}, {"year": 1900}, {"year": 2999}, {"seats": 0}, {"fuel_type": "steam"},
    {"security_deposit": "-1"}, {"transmission": "cvt"},
])
def test_vehicle_validation(w, over):
    assert client(w["admin"]).post("/api/v1/vehicles/", payload(w, **over), format="json").status_code == 400


def test_cannot_use_other_companys_category_or_branch(w):
    c = client(w["admin"])
    assert c.post("/api/v1/vehicles/", payload(w, category=str(w["suv_b"].id)), format="json").status_code == 400
    assert c.post("/api/v1/vehicles/", payload(w, branch=str(w["b1"].id)), format="json").status_code == 400


def test_tenant_and_status_in_payload_ignored(w):
    r = client(w["admin"]).post("/api/v1/vehicles/", payload(w, tenant=str(w["b"].id), status="rented"), format="json")
    v = Vehicle.objects.get(pk=r.data["id"])
    assert v.tenant == w["a"] and v.status == "available"


def test_vehicle_isolation_between_companies_and_branches(w):
    c = client(w["admin"])
    assert {r["registration_number"] for r in c.get("/api/v1/vehicles/").data["results"]} == {"SLA-001", "SLA-002"}
    assert c.get(f"/api/v1/vehicles/{w['vb'].id}/").status_code == 404
    assert c.patch(f"/api/v1/vehicles/{w['vb'].id}/", {"name": "x"}, format="json").status_code == 404
    f1 = client(w["fleet1"])
    assert {r["registration_number"] for r in f1.get("/api/v1/vehicles/").data["results"]} == {"SLA-001"}
    assert f1.get(f"/api/v1/vehicles/{w['v2'].id}/").status_code == 404  # same company, other branch


def test_branch_restricted_creation_is_pinned_to_own_branch(w):
    r = client(w["fleet1"]).post("/api/v1/vehicles/", payload(w, branch=str(w["a2"].id)), format="json")
    assert r.status_code == 201 and Vehicle.objects.get(pk=r.data["id"]).branch == w["a1"]


@pytest.mark.parametrize("who,expected_list,expected_create", [
    ("cashier1", 200, 403), ("mech1", 200, 403), ("fleet1", 200, 201), ("mgr1", 200, 201), ("customer", 403, 403),
])
def test_role_permissions(w, who, expected_list, expected_create):
    c = client(w[who])
    assert c.get("/api/v1/vehicles/").status_code == expected_list
    assert c.post("/api/v1/vehicles/", payload(w), format="json").status_code == expected_create


def test_extra_permission_unlocks_cashier(w):
    w["cashier1"].staff_profile.extra_permissions = ["vehicles.manage"]
    w["cashier1"].staff_profile.save()
    assert client(w["cashier1"]).post("/api/v1/vehicles/", payload(w), format="json").status_code == 201


def test_platform_admin_cannot_create_company_vehicle(w):
    root = User.objects.create_user("r@p.test", PW, full_name="R", role=Role.PLATFORM_ADMIN)
    assert client(root).post("/api/v1/vehicles/", payload(w), format="json").status_code in (403, 400)


def test_branch_not_editable_on_update(w):
    client(w["admin"]).patch(f"/api/v1/vehicles/{w['v1'].id}/", {"branch": str(w["a2"].id), "color": "Red"},
                             format="json")
    w["v1"].refresh_from_db()
    assert w["v1"].branch == w["a1"] and w["v1"].color == "Red"


# ---------- status / transfer ----------
def test_set_status_rules(w):
    c = client(w["fleet1"])
    url = f"/api/v1/vehicles/{w['v1'].id}/set-status/"
    assert c.post(url, {"status": "rented"}, format="json").status_code == 400  # workflow-driven
    assert c.post(url, {"status": "maintenance"}, format="json").status_code == 200
    assert client(w["cashier1"]).post(url, {"status": "available"}, format="json").status_code == 403
    assert AuditLog.objects.filter(action="vehicle.status_changed").exists()


def test_cannot_change_status_of_vehicle_in_rental(w):
    Vehicle.objects.filter(pk=w["v1"].pk).update(status="rented")
    assert client(w["admin"]).post(f"/api/v1/vehicles/{w['v1'].id}/set-status/", {"status": "available"},
                                   format="json").status_code == 400


def test_transfer_between_branches_records_history(w):
    r = client(w["admin"]).post(f"/api/v1/vehicles/{w['v1'].id}/transfer/", {"to_branch": str(w["a2"].id)},
                                format="json")
    assert r.status_code == 200
    w["v1"].refresh_from_db()
    assert w["v1"].branch == w["a2"]
    t = VehicleTransfer.objects.get()
    assert (t.from_branch, t.to_branch, t.transferred_by) == (w["a1"], w["a2"], w["admin"])


def test_transfer_restrictions(w):
    url = f"/api/v1/vehicles/{w['v1'].id}/transfer/"
    assert client(w["mgr1"]).post(url, {"to_branch": str(w["a2"].id)}, format="json").status_code == 403
    assert client(w["admin"]).post(url, {"to_branch": str(w["b1"].id)}, format="json").status_code == 400
    assert client(w["admin"]).post(url, {"to_branch": str(w["a1"].id)}, format="json").status_code == 409


def test_transfer_blocked_with_upcoming_reservation(w):
    services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(5), end=in_days(7),
                          kind=VehicleBlock.Kind.RESERVATION)
    r = client(w["admin"]).post(f"/api/v1/vehicles/{w['v1'].id}/transfer/", {"to_branch": str(w["a2"].id)},
                                format="json")
    assert r.status_code == 409


# ---------- availability engine ----------
def test_overlapping_booking_rejected_but_back_to_back_allowed(w):
    kw = dict(tenant=w["a"], vehicle_id=w["v1"].id, kind=VehicleBlock.Kind.RESERVATION)
    services.create_block(start=in_days(10), end=in_days(12), **kw)
    for s, e in [(10, 12), (11, 13), (9, 11), (10, 11), (9, 13)]:
        with pytest.raises(services.ConflictError):
            services.create_block(start=in_days(s), end=in_days(e), **kw)
    services.create_block(start=in_days(12), end=in_days(14), **kw)  # starts exactly when the other ends
    services.create_block(start=in_days(8), end=in_days(10), **kw)  # ends exactly when the other starts


def test_search_excludes_booked_vehicles_only_for_overlapping_period(w):
    services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(10), end=in_days(12),
                          kind=VehicleBlock.Kind.RESERVATION)
    def found(s, e):
        return set(services.search_available(w["a"], in_days(s), in_days(e)).values_list("registration_number",
                                                                                          flat=True))
    assert found(10, 11) == {"SLA-002"}
    assert found(12, 13) == {"SLA-001", "SLA-002"}
    assert found(1, 5) == {"SLA-001", "SLA-002"}


def test_unbookable_statuses_never_offered(w):
    for st in ("maintenance", "damaged", "inactive", "awaiting_inspection"):
        Vehicle.objects.filter(pk=w["v1"].pk).update(status=st)
        assert w["v1"] not in services.search_available(w["a"], in_days(3), in_days(4))
    Vehicle.objects.filter(pk=w["v1"].pk).update(status="rented")  # date-driven: still bookable later
    assert w["v1"] in services.search_available(w["a"], in_days(3), in_days(4))


def test_cannot_block_unbookable_vehicle_for_reservation(w):
    Vehicle.objects.filter(pk=w["v1"].pk).update(status="damaged")
    with pytest.raises(services.ConflictError):
        services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(3), end=in_days(4),
                              kind=VehicleBlock.Kind.RESERVATION)


def test_lapsed_hold_does_not_block_but_live_hold_does(w):
    kw = dict(tenant=w["a"], vehicle_id=w["v1"].id, kind=VehicleBlock.Kind.HOLD)
    live = services.create_block(start=in_days(3), end=in_days(4), expires_at=timezone.now() + timedelta(minutes=30),
                                 **kw)
    assert w["v1"] not in services.search_available(w["a"], in_days(3), in_days(4))
    VehicleBlock.objects.filter(pk=live.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert w["v1"] in services.search_available(w["a"], in_days(3), in_days(4))
    services.create_block(start=in_days(3), end=in_days(4), expires_at=timezone.now() + timedelta(minutes=30), **kw)
    live.refresh_from_db()
    assert live.released_at is not None  # lapsed hold was cleaned up so the new hold could be inserted


def test_released_block_frees_vehicle(w):
    b = services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(3), end=in_days(4),
                              kind=VehicleBlock.Kind.RESERVATION)
    services.release_block(block=b)
    services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(3), end=in_days(4),
                          kind=VehicleBlock.Kind.RESERVATION)


def test_block_cannot_target_other_companys_vehicle(w):
    with pytest.raises(Vehicle.DoesNotExist):
        services.create_block(tenant=w["a"], vehicle_id=w["vb"].id, start=in_days(3), end=in_days(4),
                              kind=VehicleBlock.Kind.RESERVATION)


@pytest.mark.parametrize("s,e,msg", [(3, 2, "after"), (0, 0, "after")])
def test_period_validation(w, s, e, msg):
    with pytest.raises(services.PeriodError, match=msg):
        services.validate_period(in_days(s), in_days(e))


def test_period_limits_and_past():
    base = timezone.now() + timedelta(days=1)
    with pytest.raises(services.PeriodError, match="minimum"):
        services.validate_period(base, base + timedelta(minutes=30))
    with pytest.raises(services.PeriodError, match="maximum"):
        services.validate_period(base, base + timedelta(days=400))
    with pytest.raises(services.PeriodError, match="past"):
        services.validate_period(timezone.now() - timedelta(days=1), timezone.now() + timedelta(days=1))


def test_naive_times_use_company_timezone_and_store_utc(w):
    TenantSettings.objects.filter(tenant=w["a"]).update(timezone="Africa/Lagos")  # UTC+1
    w["a"].refresh_from_db()
    parsed = services.parse_moment("2030-06-01T09:00", w["a"])
    assert parsed.hour == 8 and parsed.utcoffset() == timedelta(0)
    assert services.parse_moment("2030-06-01T09:00+00:00", w["a"]).hour == 9
    with pytest.raises(services.PeriodError):
        services.parse_moment("tomorrow", w["a"])


def test_search_filters(w):
    mk_vehicle(w["a"], w["a1"], w["suv_a"], "SLA-003", name="Van", seats=9, transmission="manual",
               fuel_type="diesel", daily_rate="120.00")
    s = lambda **k: set(services.search_available(w["a"], **k).values_list("registration_number", flat=True))
    assert s(min_seats=7) == {"SLA-003"} and s(transmission="manual") == {"SLA-003"}
    assert s(fuel_type="diesel") == {"SLA-003"} and s(min_price=100) == {"SLA-003"} and s(max_price=60) == {"SLA-001", "SLA-002"}
    assert s(branch=w["a2"].id) == {"SLA-002"} and s(text="van") == {"SLA-003"}


# ---------- block API ----------
def test_maintenance_block_api_and_conflicts(w):
    c = client(w["fleet1"])
    url = f"/api/v1/vehicles/{w['v1'].id}/blocks/"
    body = {"kind": "maintenance", "start_at": in_days(5).isoformat(), "end_at": in_days(6).isoformat(), "note": "Service"}
    r = c.post(url, body, format="json")
    assert r.status_code == 201
    assert c.post(url, body, format="json").status_code == 409
    assert c.post(url, {**body, "kind": "reservation"}, format="json").status_code == 400  # staff cannot fake bookings
    assert c.post(url, {**body, "end_at": in_days(4).isoformat()}, format="json").status_code == 400
    assert w["v1"] not in services.search_available(w["a"], in_days(5), in_days(6))
    assert len(c.get(url).data) == 1
    rel = c.post(f"{url}{r.data['id']}/release/")
    assert rel.status_code == 200 and rel.data["released_at"]
    assert w["v1"] in services.search_available(w["a"], in_days(5), in_days(6))


def test_block_api_isolation_and_permissions(w):
    body = {"kind": "other", "start_at": in_days(5).isoformat(), "end_at": in_days(6).isoformat()}
    assert client(w["cashier1"]).post(f"/api/v1/vehicles/{w['v1'].id}/blocks/", body, format="json").status_code == 403
    assert client(w["fleet1"]).post(f"/api/v1/vehicles/{w['v2'].id}/blocks/", body, format="json").status_code == 404
    assert client(w["admin"]).post(f"/api/v1/vehicles/{w['vb'].id}/blocks/", body, format="json").status_code == 404


def test_cannot_release_reservation_block_via_api(w):
    b = services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(5), end=in_days(6),
                              kind=VehicleBlock.Kind.RESERVATION)
    r = client(w["admin"]).post(f"/api/v1/vehicles/{w['v1'].id}/blocks/{b.id}/release/")
    assert r.status_code == 400


# ---------- staff availability + public search ----------
def test_staff_availability_respects_branch_scope(w):
    q = {"pickup": in_days(3).isoformat(), "return": in_days(4).isoformat()}
    assert {v["registration_number"] for v in client(w["cashier1"]).get("/api/v1/availability/", q).data} == {"SLA-001"}
    assert {v["registration_number"] for v in client(w["admin"]).get("/api/v1/availability/", q).data} == {"SLA-001", "SLA-002"}
    assert client(w["cashier1"]).get("/api/v1/availability/?pickup=2030-01-01T10:00").status_code == 400


def test_public_search_only_available_and_hides_internal_fields(w):
    services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(3), end=in_days(5),
                          kind=VehicleBlock.Kind.RESERVATION)
    r = APIClient().get("/api/v1/public/tenants/alpha/vehicles/",
                        {"pickup": in_days(3).isoformat(), "return": in_days(4).isoformat()})
    assert r.status_code == 200
    assert [v["name"] for v in r.data["results"]] == ["RAV4"]
    row = r.data["results"][0]
    assert not {"vin", "registration_number", "insurer", "insurance_expiry", "status", "tenant"} & set(row)


def test_public_search_validation_and_company_scoping(w):
    c = APIClient()
    assert c.get("/api/v1/public/tenants/alpha/vehicles/?pickup=bad&return=bad").status_code == 400
    assert c.get("/api/v1/public/tenants/alpha/vehicles/", {"pickup": in_days(3).isoformat()}).status_code == 400
    assert c.get("/api/v1/public/tenants/alpha/vehicles/?min_seats=abc").status_code == 400
    names = [v["name"] for v in c.get("/api/v1/public/tenants/beta/vehicles/").data["results"]]
    assert names == ["Corolla"]  # beta's own car only
    assert c.get(f"/api/v1/public/tenants/alpha/vehicles/{w['vb'].id}/").status_code == 404
    assert c.get(f"/api/v1/public/tenants/alpha/vehicles/{w['v1'].id}/").status_code == 200


def test_public_hides_unbookable_and_suspended(w):
    Vehicle.objects.filter(pk=w["v1"].pk).update(status="maintenance")
    assert [v["name"] for v in APIClient().get("/api/v1/public/tenants/alpha/vehicles/").data["results"]] == ["RAV4"]
    assert APIClient().get(f"/api/v1/public/tenants/alpha/vehicles/{w['v1'].id}/").status_code == 404
    Tenant.objects.filter(pk=w["a"].pk).update(status="suspended")
    assert APIClient().get("/api/v1/public/tenants/alpha/vehicles/").status_code == 404


# ---------- PostgreSQL-only guarantees (run with TEST_DATABASE_URL pointing at a throwaway server) ----------
postgres_only = pytest.mark.skipif(connection.vendor != "postgresql", reason="needs a PostgreSQL test database")


@postgres_only
def test_db_exclusion_constraint_rejects_overlap_even_bypassing_service(w):
    kw = dict(tenant=w["a"], vehicle=w["v1"], kind="reservation")
    VehicleBlock.objects.create(start_at=in_days(3), end_at=in_days(5), **kw)
    with pytest.raises(IntegrityError), transaction.atomic():
        VehicleBlock.objects.create(start_at=in_days(4), end_at=in_days(6), **kw)
    VehicleBlock.objects.create(start_at=in_days(5), end_at=in_days(6), **kw)  # adjacent is fine


@postgres_only
@pytest.mark.django_db(transaction=True)
def test_concurrent_booking_of_same_vehicle_yields_exactly_one_winner(w):
    import threading
    from django.db import connections
    results, barrier = [], threading.Barrier(8)

    def attempt():
        try:
            barrier.wait()
            services.create_block(tenant=w["a"], vehicle_id=w["v1"].id, start=in_days(20), end=in_days(22),
                                  kind=VehicleBlock.Kind.RESERVATION)
            results.append("ok")
        except services.ConflictError:
            results.append("conflict")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ok") == 1 and results.count("conflict") == 7
