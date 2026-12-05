from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401
from apps.payments.models import CashierShift, Payment, Refund, ShiftEntry
from apps.rentals.tests.test_rentals import soon
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401


@pytest.fixture
def d(c, settings, outbox):
    settings.REQUIRE_CASHIER_SHIFT = True
    c["cashier1b"] = mk_user("cash1b@a.test", Role.CASHIER, c["a"], c["a1"])
    c["acct"] = mk_user("acct@a.test", Role.ACCOUNTANT, c["a"])
    return c


def open_shift(d, who="cashier1", balance="100.00"):
    return client(d[who]).post("/api/v1/shifts/", {"opening_balance": balance}, format="json")


def cash(d, res, amount="350.00", who="cashier1", method="cash"):
    return client(d[who]).post("/api/v1/payments/record/", {"reservation": str(res.id), "amount": amount,
                                                            "method": method}, format="json")


def close(d, sid, actual, who="cashier1", notes=""):
    return client(d[who]).post(f"/api/v1/shifts/{sid}/close/", {"actual_cash": actual, "notes": notes}, format="json")


def entry(d, sid, who="mgr1", **kw):
    body = {"entry_type": "adjustment_out", "amount": "20.00", "reason": "Petty cash", **kw}
    return client(d[who]).post(f"/api/v1/shifts/{sid}/entries/", body, format="json")


# ---------------------------------------------------------------- shifts
def test_cashier_must_open_a_shift_before_taking_cash(d):
    res = soon(d)
    assert cash(d, res).status_code == 400
    assert cash(d, res, method="mobile_money_office", amount="10.00").status_code == 201  # not drawer cash
    assert open_shift(d).status_code == 201
    r = cash(d, res, "100.00")
    assert r.status_code == 201, r.data
    assert Payment.objects.get(method="cash").shift == CashierShift.objects.get()


def test_only_one_open_shift_and_validation(d):
    assert open_shift(d, balance="-1").status_code == 400
    assert open_shift(d).status_code == 201
    assert open_shift(d).status_code == 400
    assert open_shift(d, "mech1").status_code == 403


def test_expected_cash_variance_and_closure(d):
    sid = open_shift(d).data["id"]
    res = soon(d)
    cash(d, res, "350.00")
    assert entry(d, sid).status_code == 201  # 20 removed
    assert entry(d, sid, entry_type="adjustment_in", amount="5.00").status_code == 201
    summary = client(d["cashier1"]).get(f"/api/v1/shifts/{sid}/").data["summary"]
    assert summary["expected_cash"] == "435.00"  # 100 + 350 + 5 - 20
    assert close(d, sid, "430.00").status_code == 400  # short by 5: needs an explanation
    r = close(d, sid, "430.00", notes="Gave wrong change")
    assert r.status_code == 200 and r.data["variance"] == "-5.00" and r.data["expected_cash"] == "435.00"
    assert close(d, sid, "435.00").status_code == 400  # closed for good
    assert entry(d, sid).status_code == 400
    assert AuditLog.objects.filter(action="shift.closed").exists()
    assert open_shift(d).status_code == 201  # a new shift may start


def test_drawer_changes_need_another_authorised_person(d):
    sid = open_shift(d).data["id"]
    assert entry(d, sid, "cashier1").status_code == 403
    assert entry(d, sid, reason=" ").status_code == 400
    assert entry(d, sid, amount="0").status_code == 400
    assert entry(d, sid, entry_type="bribe").status_code == 400
    assert entry(d, sid, "admin_b").status_code in (403, 404)
    from apps.staff.models import StaffProfile

    assert open_shift(d, "mgr1").status_code == 403  # managers do not take cash, so have no drawer
    StaffProfile.objects.filter(user=d["cashier1"]).update(extra_permissions=["refunds.manage"])
    d["cashier1"] = User.objects.get(pk=d["cashier1"].pk)
    assert entry(d, sid, "cashier1").status_code == 400  # even with approval rights: not your own drawer
    assert not ShiftEntry.objects.exists()


def test_cash_refund_comes_out_of_the_drawer_once(d):
    sid = open_shift(d).data["id"]
    res = soon(d)
    cash(d, res, "350.00")
    p = Payment.objects.get()
    admin = client(d["admin"])
    rid = admin.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "50.00", "reason": "x"}, format="json").data["id"]
    assert entry(d, sid, entry_type="cash_refund", refund=rid).status_code == 400  # not processed yet
    admin.post(f"/api/v1/refunds/{rid}/approve/")
    admin.post(f"/api/v1/refunds/{rid}/process/", {"reference": "CASH"}, format="json")
    r = entry(d, sid, entry_type="cash_refund", refund=rid, reason="Paid at desk")
    assert r.status_code == 201 and r.data["summary"]["cash_refunds"] == "50.00"
    assert r.data["summary"]["expected_cash"] == "400.00"
    assert entry(d, sid, entry_type="cash_refund", refund=rid).status_code == 400
    assert Refund.objects.count() == 1


def test_cashiers_cannot_see_or_close_each_others_shifts(d):
    sid = open_shift(d).data["id"]
    other = client(d["cashier1b"])
    assert other.get(f"/api/v1/shifts/{sid}/").status_code == 404
    assert other.get("/api/v1/shifts/").data == []
    assert close(d, sid, "100.00", "cashier1b").status_code == 404
    assert close(d, sid, "100.00", "mgr1").status_code == 404  # only the cashier counts their drawer
    assert [s["id"] for s in client(d["mgr1"]).get("/api/v1/shifts/").data] == [sid]
    assert [s["id"] for s in client(d["acct"]).get("/api/v1/shifts/").data] == [sid]
    assert client(d["admin_b"]).get("/api/v1/shifts/").data == []


# ---------------------------------------------------------------- dashboards
def test_cashier_dashboard_shows_only_own_activity(d):
    open_shift(d)
    open_shift(d, "cashier1b")
    res = soon(d)
    cash(d, res, "100.00")
    cash(d, res, "40.00", "cashier1b")
    cash(d, res, "10.00", method="mobile_money_office")
    mine = client(d["cashier1"]).get("/api/v1/dashboard/").data
    assert mine["kind"] == "cashier" and mine["cash_collected_today"] == "100.00"
    assert mine["mobile_money_today"] == "10.00" and mine["transactions_today"] == 2 and mine["receipts_today"] == 2
    assert mine["shift"]["expected_cash"] == "200.00"
    assert all(r["amount"] != "40.00" for r in mine["recent"])
    theirs = client(d["cashier1b"]).get("/api/v1/dashboard/?view=finance&employee=x").data
    assert theirs["kind"] == "cashier" and theirs["cash_collected_today"] == "40.00"


def test_operations_dashboard_figures_and_branch_isolation(d):
    open_shift(d)
    res = soon(d)
    cash(d, res)
    admin = client(d["admin"]).get("/api/v1/dashboard/").data
    assert admin["kind"] == "operations" and admin["currency"] == "SLE"
    assert admin["money"]["revenue"] == "150.00" and admin["money"]["deposits_held"] == "200.00"
    assert admin["money"]["cash_collected"] == "350.00" and admin["money"]["outstanding"] == "0.00"
    assert admin["vehicles"]["total"] == 2 and admin["reservations"]["upcoming"] == 1
    assert {b["branch"] for b in admin["branches"]} == {"A1", "A2"}
    assert admin["cashiers"][0]["amount"] == "350.00" and Decimal(admin["utilisation_percent"]) >= 0
    mgr = client(d["mgr1"]).get("/api/v1/dashboard/").data
    assert mgr["vehicles"]["total"] == 1 and [b["branch"] for b in mgr["branches"]] == ["A1"]
    sneaky = client(d["mgr1"]).get(f"/api/v1/dashboard/?branch={d['a2'].id}").data
    assert [b["branch"] for b in sneaky["branches"]] == ["A1"]  # parameter cannot widen scope
    foreign = client(d["admin_b"]).get(f"/api/v1/dashboard/?branch={d['a1'].id}").data
    assert foreign["money"]["revenue"] == "0.00" and foreign["branches"] == []


def test_finance_dashboard_and_filters(d):
    open_shift(d)
    res = soon(d)
    cash(d, res)
    fin = client(d["acct"]).get("/api/v1/dashboard/").data
    assert fin["kind"] == "finance" and fin["total_collections"] == "350.00" and fin["rental_revenue"] == "150.00"
    assert fin["collections_by_method"] == [{"method": "cash", "amount": "350.00", "count": 1}]
    admin = client(d["admin"])
    assert admin.get(f"/api/v1/dashboard/?vehicle={d['v2'].id}").data["money"]["revenue"] == "0.00"
    assert admin.get("/api/v1/dashboard/?method=monime").data["money"]["cash_collected"] == "0.00"
    assert admin.get("/api/v1/dashboard/?from=2020-01-01&to=2020-01-31").data["money"]["revenue"] == "0.00"
    for bad in ("?from=x", "?from=2030-02-01&to=2030-01-01", "?vehicle=nope", "?status=nope", "?from=2000-01-01"):
        assert admin.get("/api/v1/dashboard/" + bad).status_code == 400


def test_dashboard_access_rules(d):
    assert client(d["mech1"]).get("/api/v1/dashboard/").status_code == 403
    assert client(d["customer"]).get("/api/v1/dashboard/").status_code == 403
    assert APIClient().get("/api/v1/dashboard/").status_code == 401
    root = User.objects.create_user("r@p.test", "Str0ng-Pass-Phrase!", full_name="R", role=Role.PLATFORM_ADMIN)
    assert client(root).get("/api/v1/dashboard/").status_code == 403
    assert Reservation.objects.count() == 0


def test_revenue_includes_money_recovered_from_deposits(d):
    from apps.rentals.models import DepositEntry

    open_shift(d)
    res = soon(d)
    cash(d, res)
    DepositEntry.objects.create(tenant=d["a"], reservation=res, entry_type="deduction", amount=Decimal("30"), reason="dent")
    ops = client(d["admin"]).get("/api/v1/dashboard/").data
    assert ops["money"]["revenue"] == "180.00" and ops["money"]["deposit_recoveries"] == "30.00"
    assert ops["money"]["deposits_held"] == "170.00"
    fin = client(d["acct"]).get("/api/v1/dashboard/").data
    assert fin["rental_revenue"] == "180.00" and fin["net_operating"] == "180.00"


def test_platform_dashboard_counts_vehicles_and_bookings(d):
    root = User.objects.create_user("root@p.test", "Str0ng-Pass-Phrase!", full_name="R", role=Role.PLATFORM_ADMIN)
    soon(d)
    data = client(root).get("/api/v1/platform/dashboard/").data
    assert data["vehicles_total"] == 3 and data["reservations"]["total"] == 1
