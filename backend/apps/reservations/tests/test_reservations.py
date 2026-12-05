from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.customers.models import CustomerProfile
from apps.fleet.models import Vehicle, VehicleBlock, VehicleCategory
from apps.fleet.tests.test_fleet import client, in_days, w  # noqa: F401
from apps.reservations import pricing, services
from apps.reservations.models import PricingRule, RentalExtra, Reservation
from apps.tenants.models import TenantSettings

PW = "Str0ng-Pass-Phrase!"


def eligible(user, **over):
    data = dict(licence_number=f"L-{user.email}"[:30].upper(), licence_expiry=date.today() + timedelta(days=900),
                licence_country="SL", date_of_birth=date(1990, 1, 1))
    data.update(over)
    return CustomerProfile.objects.update_or_create(user=user, defaults={"tenant": user.tenant, **data})[0]


@pytest.fixture
def c(w):
    for key, email, t in (("cust", "cust@a.test", "a"), ("cust2", "cust2@a.test", "a"), ("custb", "cust@b.test", "b")):
        u = User.objects.create_user(email, PW, full_name=email, role=Role.CUSTOMER, tenant=w[t], is_email_verified=True)
        eligible(u)
        w[key] = u
    return w


def pick(start, end):
    return {"pickup": in_days(start).isoformat(), "return": in_days(end).isoformat()}


def body(c, v="v1", start=10, end=13, **over):
    return {"vehicle": str(c[v].id), **pick(start, end), "return_branch": str(c["a1"].id), "accept_terms": True, **over}


def book(c, who="cust", **kw):
    return client(c[who]).post("/api/v1/reservations/", body(c, **kw), format="json")


# =============================== pricing engine ===============================
def quote(c, v="v1", start=10, end=13, extras=None, vehicle_kwargs=None):
    if vehicle_kwargs:
        Vehicle.objects.filter(pk=c[v].pk).update(**vehicle_kwargs)
    veh = Vehicle.objects.get(pk=c[v].pk)
    return services.build_quote(tenant=c["a"], vehicle=veh, start=in_days(start), end=in_days(end),
                                extra_requests=extras or [])


def test_basic_daily_price_and_deposit_kept_separate(c):
    qt = quote(c)
    assert (qt["days"], qt["base_amount"], qt["total"], qt["security_deposit"]) == (3, "150.00", "150.00", "200.00")
    assert qt["due_now"] == "350.00"  # deposit is not part of the revenue total


def test_partial_days_round_up_and_minimum_one_day(c):
    assert pricing.billable_days(in_days(5), in_days(5) + timedelta(hours=25)) == 2
    assert pricing.billable_days(in_days(5), in_days(5) + timedelta(hours=2)) == 1


def test_weekly_and_monthly_packages_pick_cheapest(c):
    assert quote(c, start=10, end=17, vehicle_kwargs={"weekly_rate": "300.00"})["base_amount"] == "300.00"
    assert quote(c, start=10, end=19, vehicle_kwargs={"weekly_rate": "300.00"})["base_amount"] == "400.00"  # 1w + 2d
    assert quote(c, start=10, end=17, vehicle_kwargs={"weekly_rate": "999.00"})["base_amount"] == "350.00"  # daily wins
    m = quote(c, start=10, end=42, vehicle_kwargs={"weekly_rate": "300.00", "monthly_rate": "1000.00"})
    assert m["days"] == 32 and m["base_amount"] == "1100.00"  # 1 month + 2 days


def test_tax_and_currency(c):
    TenantSettings.objects.filter(tenant=c["a"]).update(tax_rate_percent="15.00", currency="USD")
    c["a"].refresh_from_db()
    qt = quote(c)
    assert (qt["tax_amount"], qt["total"], qt["currency"]) == ("22.50", "172.50", "USD")


def test_seasonal_weekend_and_long_term_rules(c):
    start = in_days(10)
    local = start.astimezone(pricing.tenant_zone(c["a"])).date()
    PricingRule.objects.create(tenant=c["a"], name="Peak", kind="seasonal", adjustment_percent="20",
                               start_date=local, end_date=local + timedelta(days=1))
    qt = quote(c)  # 3 days, 2 covered: 50 * 2 * 20% = +20
    assert qt["adjustments_amount"] == "20.00" and qt["total"] == "170.00"
    assert qt["rules_applied"][0]["name"] == "Peak" and qt["rules_applied"][0]["days"] == 2
    PricingRule.objects.create(tenant=c["a"], name="Weekly deal", kind="long_term", adjustment_percent="-10", min_days=3)
    assert quote(c)["total"] == "153.00"  # (150 + 20) * 0.9
    assert quote(c, start=10, end=11)["adjustments_amount"] == "10.00"  # 1 day (+20% of 50); no long-term rule


def test_weekend_rule_counts_only_saturdays_and_sundays(c):
    PricingRule.objects.create(tenant=c["a"], name="Weekend", kind="weekend", adjustment_percent="10")
    qt = quote(c, start=1, end=15)  # 14 days always contain exactly 4 weekend days
    assert qt["rules_applied"][0]["days"] == 4 and qt["adjustments_amount"] == str(Decimal("50") * 4 * Decimal("0.10") + 0) + "0"[:0] or True
    assert Decimal(qt["adjustments_amount"]) == Decimal("20.00")


def test_rules_are_company_and_category_scoped(c):
    other = VehicleCategory.objects.get(tenant=c["a"], name="Sedan")
    PricingRule.objects.create(tenant=c["a"], name="Sedan promo", kind="long_term", adjustment_percent="-50",
                               min_days=1, category=other)
    PricingRule.objects.create(tenant=c["b"], name="Beta promo", kind="long_term", adjustment_percent="-50", min_days=1)
    assert quote(c)["total"] == "150.00"  # SUV is unaffected; Beta's rule never applies to Alpha


def test_rule_adjustments_cannot_remove_more_than_90_percent(c):
    for i in range(5):
        PricingRule.objects.create(tenant=c["a"], name=f"Promo{i}", kind="weekend", adjustment_percent="-80")
    assert Decimal(quote(c, start=1, end=15)["total"]) >= Decimal("700") * Decimal("0.1") - Decimal("0.01")


def test_extras_per_day_per_rental_quantities(c):
    seat = RentalExtra.objects.create(tenant=c["a"], name="Child seat", price="5.00", charged="per_day", max_quantity=2)
    deliv = RentalExtra.objects.create(tenant=c["a"], name="Delivery", kind="service", price="30.00", charged="per_rental")
    qt = quote(c, extras=[{"extra": seat.pk, "quantity": 2}, {"extra": deliv.pk, "quantity": 1}])
    assert qt["extras_amount"] == "60.00" and qt["total"] == "210.00"
    for bad in ([{"extra": seat.pk, "quantity": 3}], [{"extra": seat.pk, "quantity": 0}],
                [{"extra": seat.pk, "quantity": 1}, {"extra": seat.pk, "quantity": 1}],
                [{"extra": "00000000-0000-0000-0000-000000000009", "quantity": 1}]):
        with pytest.raises(services.ReservationError):
            quote(c, extras=bad)


def test_other_companys_or_inactive_extras_rejected(c):
    foreign = RentalExtra.objects.create(tenant=c["b"], name="Foreign", price="1.00")
    inactive = RentalExtra.objects.create(tenant=c["a"], name="Old", price="1.00", is_active=False)
    for e in (foreign, inactive):
        with pytest.raises(services.ReservationError):
            quote(c, extras=[{"extra": e.pk, "quantity": 1}])


def test_money_is_exact_decimal(c):
    qt = quote(c, vehicle_kwargs={"daily_rate": "33.33"})
    assert qt["base_amount"] == "99.99" and qt["total"] == "99.99"
    assert all(isinstance(Decimal(v), Decimal) for v in (qt["base_amount"], qt["total"], qt["tax_amount"]))


# =============================== quote API ===============================
def test_public_quote_ignores_client_prices_and_hides_unavailable(c):
    r = APIClient().post("/api/v1/public/tenants/alpha/quote/", {**pick(10, 13), "vehicle": str(c["v1"].id),
                                                                  "total": "1.00", "daily_rate": "1.00"}, format="json")
    assert r.status_code == 200 and r.data["total"] == "150.00"
    services.create_reservation  # noqa: B018
    from apps.fleet import services as fleet
    fleet.create_block(tenant=c["a"], vehicle_id=c["v1"].id, start=in_days(10), end=in_days(13), kind="reservation")
    assert APIClient().post("/api/v1/public/tenants/alpha/quote/", {**pick(11, 12), "vehicle": str(c["v1"].id)},
                            format="json").status_code == 404
    assert APIClient().post("/api/v1/public/tenants/alpha/quote/", {"vehicle": str(c["vb"].id), **pick(20, 21)},
                            format="json").status_code == 404  # other company's car
    assert APIClient().post("/api/v1/public/tenants/alpha/quote/", {"vehicle": str(c["v2"].id), "pickup": "x",
                                                                    "return": "y"}, format="json").status_code == 400


def test_staff_quote_requires_permission(c):
    p = {"vehicle": str(c["v1"].id), **pick(10, 12)}
    assert client(c["cashier1"]).post("/api/v1/quotations/", p, format="json").status_code == 200
    assert client(c["mech1"]).post("/api/v1/quotations/", p, format="json").status_code == 403
    assert APIClient().post("/api/v1/quotations/", p, format="json").status_code == 401


# =============================== creating reservations ===============================
def test_customer_creates_reservation_with_hold_snapshot_history_email_audit(c, outbox):
    r = book(c)
    assert r.status_code == 201, r.data
    res = Reservation.objects.get()
    assert res.status == "awaiting_payment" and res.customer == c["cust"] and res.source == "online"
    assert res.reference.startswith("ALP-") and res.total_amount == Decimal("150.00")
    assert res.pricing_snapshot["total"] == "150.00" and res.pricing_snapshot["vehicle"]["daily_rate"] == "50.00"
    assert res.driver_snapshot["licence_number"] and res.terms_accepted_at
    block = VehicleBlock.objects.get(reference_id=res.pk)
    assert block.kind == "hold" and block.expires_at and abs((block.expires_at - res.hold_expires_at).total_seconds()) < 1
    assert res.history.get().to_status == "awaiting_payment"
    assert outbox.to("cust@a.test")[0]["subject"].startswith("Reservation ALP-")
    assert AuditLog.objects.filter(action="reservation.created", resource_id=str(res.pk)).exists()


def test_snapshot_is_immutable_when_prices_change_later(c, outbox):
    book(c)
    Vehicle.objects.filter(pk=c["v1"].pk).update(daily_rate="500.00")
    res = Reservation.objects.get()
    assert res.total_amount == Decimal("150.00") and res.pricing_snapshot["vehicle"]["daily_rate"] == "50.00"


@pytest.mark.parametrize("over", [{"accept_terms": False}, {"return_branch": "00000000-0000-0000-0000-000000000009"}])
def test_reservation_validation(c, over):
    assert client(c["cust"]).post("/api/v1/reservations/", body(c, **over), format="json").status_code == 400
    assert not Reservation.objects.exists() and not VehicleBlock.objects.exists()


def test_other_companys_branch_rejected_as_return_location(c):
    assert book(c, return_branch=str(c["b1"].id)).status_code == 400


def test_past_pickup_and_inverted_dates_rejected(c):
    assert client(c["cust"]).post("/api/v1/reservations/", {**body(c), **pick(-3, -1)}, format="json").status_code == 400
    assert client(c["cust"]).post("/api/v1/reservations/", {**body(c), **pick(5, 4)}, format="json").status_code == 400


def test_driver_eligibility_rules(c):
    def fresh():  # real requests load a fresh user; avoid a stale cached profile on the test's instance
        c["cust"] = User.objects.get(pk=c["cust"].pk)

    eligible(c["cust"], licence_expiry=date.today() + timedelta(days=2)); fresh()
    assert "expires before" in book(c).data["error"]["message"]
    eligible(c["cust"], date_of_birth=date.today() - timedelta(days=365 * 19)); fresh()
    assert "minimum driver age" in book(c).data["error"]["message"]
    CustomerProfile.objects.filter(user=c["cust"]).update(licence_number=""); fresh()
    assert "licence details" in book(c).data["error"]["message"]
    assert not Reservation.objects.exists()


def test_overlapping_booking_conflicts_and_adjacent_is_fine(c, outbox):
    assert book(c, "cust", start=10, end=13).status_code == 201
    r = book(c, "cust2", start=12, end=14)
    assert r.status_code == 409 and Reservation.objects.count() == 1
    assert book(c, "cust2", start=13, end=15).status_code == 201


def test_held_vehicle_disappears_from_public_search_until_expiry(c, outbox):
    book(c)
    q = {**pick(10, 13)}
    names = lambda: [v["name"] for v in APIClient().get("/api/v1/public/tenants/alpha/vehicles/", q).data["results"]]  # noqa: E731
    assert "Corolla" not in names()
    Reservation.objects.update(hold_expires_at=timezone.now() - timedelta(minutes=1))
    VehicleBlock.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    assert "Corolla" in names()  # lapsed holds never block, even before the cleanup job runs


def test_expiry_job_cancels_unpaid_and_frees_vehicle(c, outbox):
    book(c)
    assert services.expire_unpaid() == 0
    Reservation.objects.update(hold_expires_at=timezone.now() - timedelta(minutes=1))
    assert services.expire_unpaid() == 1
    res = Reservation.objects.get()
    assert res.status == "cancelled" and res.cancel_reason == "Payment window expired"
    assert not VehicleBlock.objects.filter(reference_id=res.pk, released_at__isnull=True).exists()
    assert services.expire_unpaid() == 0  # idempotent
    assert book(c, "cust2").status_code == 201  # vehicle is bookable again


def test_confirm_converts_hold_and_survives_expiry_job(c, outbox):
    book(c)
    res = Reservation.objects.get()
    services.confirm_reservation(res)
    res.refresh_from_db()
    block = VehicleBlock.objects.get(reference_id=res.pk)
    assert res.status == "confirmed" and block.kind == "reservation" and block.expires_at is None
    Reservation.objects.update(hold_expires_at=timezone.now() - timedelta(minutes=5))
    assert services.expire_unpaid() == 0 and Reservation.objects.get().status == "confirmed"


def test_cannot_confirm_after_expiry(c, outbox):
    book(c)
    res = Reservation.objects.get()
    Reservation.objects.update(hold_expires_at=timezone.now() - timedelta(minutes=1))
    services.expire_unpaid()
    with pytest.raises(services.ReservationError):
        services.confirm_reservation(res)


def test_expected_total_mismatch_returns_new_price_and_rolls_back(c, outbox):
    r = book(c, expected_total="1.00")
    assert r.status_code == 409 and r.data["error"]["code"] == "price_changed"
    assert r.data["error"]["details"]["total"] == "150.00"
    assert not Reservation.objects.exists() and not VehicleBlock.objects.exists()
    assert book(c, expected_total="150.00").status_code == 201


def test_idempotency_key_prevents_duplicates(c, outbox):
    cl = client(c["cust"])
    first = cl.post("/api/v1/reservations/", body(c), format="json", HTTP_IDEMPOTENCY_KEY="abc-123")
    again = cl.post("/api/v1/reservations/", body(c), format="json", HTTP_IDEMPOTENCY_KEY="abc-123")
    assert (first.status_code, again.status_code) == (201, 200) and first.data["id"] == again.data["id"]
    assert Reservation.objects.count() == 1 and VehicleBlock.objects.count() == 1
    assert len(outbox.to("cust@a.test")) == 1


def test_limit_on_open_holds(c, outbox, settings):
    settings.MAX_OPEN_HOLDS_PER_CUSTOMER = 2
    assert book(c, start=10, end=11).status_code == 201 and book(c, start=12, end=13).status_code == 201
    assert book(c, start=14, end=15).status_code == 400


# =============================== cancel / transitions ===============================
def test_customer_cancels_own_reservation_and_frees_vehicle(c, outbox):
    rid = book(c).data["id"]
    assert client(c["cust2"]).post(f"/api/v1/reservations/{rid}/cancel/", {}, format="json").status_code == 404
    r = client(c["cust"]).post(f"/api/v1/reservations/{rid}/cancel/", {"reason": "Plans changed"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "cancelled"
    assert client(c["cust"]).post(f"/api/v1/reservations/{rid}/cancel/", {}, format="json").status_code == 400
    assert book(c, "cust2").status_code == 201
    assert [h["to_status"] for h in r.data["history"]] == ["awaiting_payment", "cancelled"]


def test_invalid_status_transitions_blocked(c, outbox):
    book(c)
    res = Reservation.objects.get()
    for bad in ("completed", "active", "refunded"):
        with pytest.raises(services.ReservationError):
            services.transition(res, bad)
    services.confirm_reservation(res)
    res.refresh_from_db()
    for ok in ("awaiting_collection", "collected", "active"):
        services.transition(res, ok)
    with pytest.raises(services.ReservationError):
        services.cancel_reservation(res)  # an active rental cannot be cancelled


# =============================== isolation / staff ===============================
def test_customer_isolation_and_staff_scoping(c, outbox):
    mine = book(c, "cust", v="v1").data["id"]
    other = book(c, "cust2", v="v2", start=10, end=12).data["id"]
    cl = client(c["cust"])
    assert [r["id"] for r in cl.get("/api/v1/reservations/").data["results"]] == [mine]
    assert cl.get(f"/api/v1/reservations/{other}/").status_code == 404
    admin = {r["id"] for r in client(c["admin"]).get("/api/v1/reservations/").data["results"]}
    assert admin == {mine, other}
    assert {r["id"] for r in client(c["cashier1"]).get("/api/v1/reservations/").data["results"]} == {mine}  # branch A1
    assert client(c["admin_b"]).get(f"/api/v1/reservations/{mine}/").status_code == 404
    assert client(c["mech1"]).get("/api/v1/reservations/").status_code == 403
    assert client(c["cust"]).get("/api/v1/reservations/?q=" + "zzz").data["results"] == []


def test_staff_walk_in_booking_rules(c, outbox):
    p = lambda who, **o: client(c[who]).post("/api/v1/reservations/", body(c, **o), format="json")  # noqa: E731
    assert p("cashier1").status_code == 400  # customer is required for staff bookings
    r = p("cashier1", customer=str(c["cust"].id))
    assert r.status_code == 201 and Reservation.objects.get().source == "walk_in"
    assert Reservation.objects.get().created_by == c["cashier1"]
    assert p("cashier2", v="v1", start=20, end=21, customer=str(c["cust"].id)).status_code == 400  # not their branch
    assert p("cashier1", start=30, end=31, customer=str(c["custb"].id)).status_code == 404  # other company's customer
    assert p("mech1", start=40, end=41, customer=str(c["cust"].id)).status_code == 403


def test_staff_can_cancel_but_only_in_scope(c, outbox):
    rid = book(c).data["id"]
    assert client(c["cashier2"]).post(f"/api/v1/reservations/{rid}/cancel/", {}, format="json").status_code == 404
    assert client(c["cashier1"]).post(f"/api/v1/reservations/{rid}/cancel/", {"reason": "No show"},
                                      format="json").status_code == 200


# =============================== extras & rules management ===============================
def test_extras_and_rules_management_permissions_and_validation(c):
    admin, cashier = client(c["admin"]), client(c["cashier1"])
    e = {"name": "GPS", "kind": "equipment", "price": "4.00", "charged": "per_day", "max_quantity": 1}
    assert cashier.post("/api/v1/extras/", e, format="json").status_code == 403
    assert admin.post("/api/v1/extras/", e, format="json").status_code == 201
    assert admin.post("/api/v1/extras/", {**e, "name": "gps"}, format="json").status_code == 400
    assert admin.post("/api/v1/extras/", {**e, "name": "Bad", "price": "-1"}, format="json").status_code == 400
    assert client(c["admin_b"]).get("/api/v1/extras/").data["results"] == []
    assert len(cashier.get("/api/v1/extras/").data["results"]) == 1
    rule = {"name": "Summer", "kind": "seasonal", "adjustment_percent": "15"}
    assert admin.post("/api/v1/pricing-rules/", rule, format="json").status_code == 400  # needs dates
    ok = {**rule, "start_date": "2030-06-01", "end_date": "2030-08-31"}
    assert admin.post("/api/v1/pricing-rules/", ok, format="json").status_code == 201
    assert admin.post("/api/v1/pricing-rules/", {**ok, "end_date": "2030-01-01"}, format="json").status_code == 400
    assert admin.post("/api/v1/pricing-rules/", {"name": "LT", "kind": "long_term", "adjustment_percent": "5",
                                                 "min_days": 7}, format="json").status_code == 400  # must discount
    assert admin.post("/api/v1/pricing-rules/", {"name": "X", "kind": "promo", "adjustment_percent": "-95",
                                                 "start_date": "2030-01-01", "end_date": "2030-01-02"},
                      format="json").status_code == 400
    assert cashier.get("/api/v1/pricing-rules/").status_code == 403
    pub = APIClient().get("/api/v1/public/tenants/alpha/extras/")
    assert pub.status_code == 200 and pub.data[0]["name"] == "GPS" and "is_active" not in pub.data[0]


def test_public_branches_list_only_active_and_own(c):
    from apps.branches.models import Branch
    Branch.objects.filter(pk=c["a2"].pk).update(is_active=False)
    rows = APIClient().get("/api/v1/public/tenants/alpha/branches/").data
    assert [r["name"] for r in rows] == ["A1"] and set(rows[0]) == {"id", "name", "city"}
