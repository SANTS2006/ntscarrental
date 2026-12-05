import csv
import io
from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401
from apps.maintenance.models import Expense
from apps.payments.models import Payment, Refund
from apps.rentals.tests.test_rentals import give_back, handover, pay, ready, soon
from apps.reports import export, library
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401


@pytest.fixture
def r(c, outbox):
    c["acct"] = mk_user("acct@a.test", Role.ACCOUNTANT, c["a"])
    return c


def get(r, key, who="admin", **params):
    return client(r[who]).get(f"/api/v1/reports/{key}/", params)


def paid(r):
    res = soon(r)
    pay(r, res)  # 150 rental + 200 deposit, cash, branch A1
    return res


def rows_by(report, key):
    return {row[key]: row for row in report["rows"]}


def test_catalogue_and_every_report_runs(r):
    paid(r)
    keys = [x["key"] for x in client(r["admin"]).get("/api/v1/reports/").data]
    assert set(keys) == set(library.REPORTS)
    for key in keys:
        for fmt in (None, "csv", "pdf"):
            res = get(r, key, **({"export": fmt} if fmt else {}))
            assert res.status_code == 200, (key, fmt)
            if fmt == "pdf":
                assert res.content.startswith(b"%PDF")


def test_revenue_excludes_deposits_and_groups_by_period(r):
    paid(r)
    data = get(r, "revenue-by-period", group="day").data
    assert data["totals"]["revenue"] == "150.00" and data["rows"][0]["period"] == date.today().isoformat()
    for group, length in (("week", 10), ("month", 7), ("year", 4)):
        assert len(get(r, "revenue-by-period", group=group).data["rows"][0]["period"]) == length
    assert rows_by(get(r, "revenue-by-vehicle").data, "name")["Corolla"]["revenue"] == "150.00"
    assert rows_by(get(r, "revenue-by-category").data, "name")["SUV"]["revenue"] == "150.00"
    assert rows_by(get(r, "revenue-by-branch").data, "name")["A1"]["revenue"] == "150.00"
    assert get(r, "collections-by-method").data["totals"]["amount"] == "350.00"


def test_deposit_refund_does_not_reduce_revenue(r):
    res = paid(r)
    payment = Payment.objects.get()
    admin = client(r["admin"])
    rid = admin.post("/api/v1/refunds/", {"payment": str(payment.id), "amount": "250.00", "reason": "x"},
                     format="json").data["id"]
    admin.post(f"/api/v1/refunds/{rid}/approve/")
    admin.post(f"/api/v1/refunds/{rid}/process/", {"reference": "R"}, format="json")
    refund = Refund.objects.get()
    assert refund.rental_portion == Decimal("50.00")  # 200 came back out of the deposit, 50 was rental money
    totals = get(r, "revenue-by-period").data["totals"]
    assert (totals["refunded"], totals["revenue"]) == ("50.00", "100.00")
    assert admin.get("/api/v1/dashboard/").data["money"]["revenue"] == "100.00"
    row = rows_by(get(r, "vehicle-profitability").data, "vehicle_name")["Corolla (SLA-001)"]
    assert row["rental_income"] == "100.00"
    assert res.pk


def test_reservation_conversion(r):
    paid(r)
    soon(r, v="v2")  # stays awaiting payment
    totals = get(r, "reservations").data["totals"]
    assert (totals["total"], totals["converted"], totals["pending"], totals["conversion"]) == (2, 1, 1, "50.0")


def test_outstanding_deposits_and_summary(r):
    res = soon(r)
    pay(r, res, "100.00")
    assert get(r, "outstanding-balances").data["rows"] == []  # unpaid holds are not debts yet
    pay(r, res, "250.00")
    Reservation.objects.filter(pk=res.pk).update(extra_charges=Decimal("25.00"))
    assert get(r, "outstanding-balances").data["totals"]["due"] == "25.00"
    held = get(r, "deposits-held").data
    assert held["totals"]["held"] == "200.00" and held["rows"][0]["reference"] == res.reference
    Expense.objects.create(tenant=r["a"], branch=r["a1"], category="fuel", amount=Decimal("40"), currency="SLE",
                           expense_date=date.today(), description="Fuel")
    summary = {x["item"]: x["amount"] for x in get(r, "financial-summary").data["rows"]}
    assert summary["Revenue"] == "150.00" and summary["Operating expenses"] == "40.00"
    assert summary["Profit (revenue less expenses and payroll)"] == "110.00"
    assert summary["Deposits held (now)"] == "200.00" and summary["Payroll"] == "0.00"


def test_fleet_utilisation_and_staff_performance(r):
    res = ready(r)
    handover(r, res)
    give_back(r, res)
    fleet = rows_by(get(r, "fleet-utilisation").data, "vehicle")
    assert fleet["Corolla (SLA-001)"]["rentals"] == 1 and fleet["Corolla (SLA-001)"]["idle"] == "No"
    assert fleet["RAV4 (SLA-002)"]["idle"] == "Yes"
    staff = rows_by(get(r, "staff-performance").data, "name")
    assert staff["cash1@a.test"]["collected"] == "350.00" and staff["mgr1@a.test"]["handovers"] == 1


def test_access_rules_and_branch_confinement(r):
    paid(r)
    assert get(r, "financial-summary", "cashier1").status_code == 403
    assert get(r, "financial-summary", "customer").status_code == 403
    assert APIClient().get("/api/v1/reports/").status_code == 401
    # manager: own branch only, whatever they ask for
    mine = get(r, "revenue-by-branch", "mgr1", branch=str(r["a2"].id)).data
    assert [x["name"] for x in mine["rows"]] == ["A1"]
    assert get(r, "revenue-by-branch", "admin", branch=str(r["a2"].id)).data["rows"] == []
    assert get(r, "revenue-by-branch", "admin_b", branch=str(r["a1"].id)).data["rows"] == []
    assert "payroll" not in [x["key"] for x in client(r["mgr1"]).get("/api/v1/reports/").data]
    assert get(r, "payroll", "mgr1").status_code == 404
    assert "Payroll" not in [x["item"] for x in get(r, "financial-summary", "mgr1").data["rows"]]
    assert get(r, "payroll", "acct").status_code == 200
    assert get(r, "nonsense").status_code == 404


@pytest.mark.parametrize("params", [{"from": "bad"}, {"group": "decade"}, {"export": "xlsx"}, {"branch": "x"},
                                    {"from": "2020-01-01", "to": "2026-01-01"}])
def test_parameter_validation(r, params):
    assert get(r, "revenue-by-period", **params).status_code == 400


def test_csv_export_is_audited_and_safe_for_spreadsheets(r):
    paid(r)
    type(r["cust"]).objects.filter(pk=r["cust"].pk).update(full_name='=HYPERLINK("http://evil","x")')
    response = get(r, "deposits-held", export="csv")
    assert response["Content-Disposition"].endswith('.csv"') and response["Cache-Control"] == "private, no-store"
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[1][1].startswith("'=HYPERLINK") and rows[-1][0] == "Total"
    assert export.safe_cell("-25.00") == "-25.00" and export.safe_cell("-2+3") == "'-2+3" and export.safe_cell("@x") == "'@x"
    assert AuditLog.objects.filter(action="report.exported", resource_id="deposits-held").exists()
