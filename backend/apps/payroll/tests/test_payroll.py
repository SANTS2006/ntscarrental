from datetime import date, timedelta
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401
from apps.payroll.models import PayrollItem, PayrollRun, SalaryStructure
from apps.staff.models import StaffProfile

START, END = date(2026, 3, 1), date(2026, 3, 31)


@pytest.fixture
def p(w):
    w["acct"] = mk_user("acct@a.test", Role.ACCOUNTANT, w["a"])
    return w


def structure(p, who="cashier1", by="admin", basis="monthly", base="1000.00", components=None, start="2026-01-01", **kw):
    body = {"employee": str(p[who].id), "basis": basis, "base_amount": base, "effective_from": start,
            "components": components or [], **kw}
    return client(p[by]).post("/api/v1/payroll/structures/", body, format="json")


def run(p, by="admin", frequency="monthly", start=START, end=END, **kw):
    return client(p[by]).post("/api/v1/payroll/runs/", {"frequency": frequency, "period_start": start.isoformat(),
                                                        "period_end": end.isoformat(), **kw}, format="json")


def act(p, rid, verb, by="admin"):
    return client(p[by]).post(f"/api/v1/payroll/runs/{rid}/{verb}/")


def pay(p, item, by="admin", method="bank_transfer"):
    return client(p[by]).post(f"/api/v1/payroll/items/{item.pk}/pay/", {"method": method, "reference": "TX1"}, format="json")


def adjust(p, item, by="admin", kind="bonus", amount="50.00", name="Extra"):
    return client(p[by]).post(f"/api/v1/payroll/items/{item.pk}/adjust/", {"kind": kind, "amount": amount, "name": name},
                              format="json")


def grant_payroll(p, who):
    StaffProfile.objects.filter(user=p[who]).update(extra_permissions=["payroll.manage"])
    p[who] = User.objects.get(pk=p[who].pk)


COMPONENTS = [
    {"name": "Transport", "kind": "allowance", "calculation": "fixed", "value": "100.00"},
    {"name": "Housing", "kind": "allowance", "calculation": "percent_of_basic", "value": "10.00"},
    {"name": "Social security", "kind": "tax", "calculation": "percent_of_basic", "value": "5.00"},
    {"name": "Loan", "kind": "deduction", "calculation": "fixed", "value": "40.00"},
]


def test_calculation_of_allowances_deductions_and_taxes(p):
    assert structure(p, components=COMPONENTS).status_code == 201
    r = run(p)
    assert r.status_code == 201, r.data
    i = PayrollItem.objects.get()
    assert (i.basic, i.earnings, i.gross, i.taxes, i.deductions, i.net) == tuple(
        map(Decimal, ("1000.00", "200.00", "1200.00", "50.00", "40.00", "1110.00")))


def test_weekly_daily_and_period_rules(p):
    structure(p, basis="weekly", base="140.00")
    assert run(p, frequency="weekly").status_code == 400  # not 7 days
    assert run(p, frequency="weekly", start=date(2026, 3, 2), end=date(2026, 3, 8)).status_code == 201
    structure(p, who="mech1", basis="daily", base="25.00")
    assert run(p, frequency="daily", start=date(2026, 3, 1), end=date(2026, 3, 10)).status_code == 400  # days missing
    r = run(p, frequency="daily", start=date(2026, 3, 1), end=date(2026, 3, 10), days_worked={str(p["mech1"].id): 8})
    assert r.status_code == 201 and PayrollItem.objects.get(employee=p["mech1"]).basic == Decimal("200.00")
    assert run(p, start=date(2026, 3, 1), end=date(2026, 3, 10)).status_code == 400


def test_salary_changes_keep_history_and_apply_by_effective_date(p):
    structure(p, base="1000.00", start="2026-01-01")
    structure(p, base="1500.00", start="2026-04-01")
    assert structure(p, base="1.00", start="2026-04-01").status_code == 400
    run(p)
    assert PayrollItem.objects.get().basic == Decimal("1000.00")
    run(p, start=date(2026, 4, 1), end=date(2026, 4, 30))
    assert PayrollItem.objects.get(run__period_start=date(2026, 4, 1)).basic == Decimal("1500.00")
    assert SalaryStructure.objects.count() == 2
    assert AuditLog.objects.filter(action="salary.changed").count() == 2


def test_no_one_is_paid_twice_for_a_period(p):
    structure(p)
    assert run(p).status_code == 201
    assert run(p).status_code == 400
    assert run(p, start=date(2026, 3, 15), end=date(2026, 4, 13)).status_code == 400  # overlapping
    rid = PayrollRun.objects.get().pk
    assert act(p, rid, "cancel").status_code == 200
    assert run(p).status_code == 201  # a cancelled payroll frees the period


def test_workflow_adjust_approve_pay_and_payslip(p, outbox):
    structure(p, components=COMPONENTS)
    rid = run(p).data["id"]
    item = PayrollItem.objects.get()
    assert pay(p, item).status_code == 400  # not approved
    assert adjust(p, item, kind="overtime", amount="60.00").data["net"] == "1170.00"
    assert adjust(p, item, kind="deduction", amount="99999.00").status_code == 400
    assert adjust(p, item, kind="bribe").status_code == 400
    cashier = client(p["cashier1"])
    assert cashier.get("/api/v1/payroll/me/").data["history"] == []  # drafts are not shown to the employee
    assert act(p, rid, "approve").status_code == 200
    assert adjust(p, item).status_code == 400
    assert cashier.get(f"/api/v1/payroll/items/{item.pk}/payslip/").status_code == 400  # unpaid
    first = pay(p, item)
    again = pay(p, item)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.data["payslip_number"] == again.data["payslip_number"]
    assert PayrollRun.objects.get().status == "paid" and act(p, rid, "cancel").status_code == 400
    pdf = cashier.get(f"/api/v1/payroll/items/{item.pk}/payslip/")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf["Cache-Control"] == "private, no-store"
    mail = outbox.to("cash1@a.test")
    assert len(mail) == 1 and "1170" not in mail[0]["htmlContent"]  # amounts are not emailed
    item.refresh_from_db()
    item.net = Decimal("1")
    with pytest.raises(ValueError):
        item.save()
    assert pay(p, item, method="bitcoin").status_code == 400


def test_commission_uses_rental_money_on_own_bookings(p, settings, outbox):
    from apps.payments.models import Payment
    from apps.rentals.tests.test_rentals import soon
    from apps.reservations.models import Reservation
    from apps.reservations.tests.test_reservations import eligible

    cust = User.objects.create_user("k@a.test", "Str0ng-Pass-Phrase!", full_name="K", role=Role.CUSTOMER,
                                    tenant=p["a"], is_email_verified=True)
    eligible(cust)
    p["cust"] = cust
    res = soon(p)
    Reservation.objects.filter(pk=res.pk).update(created_by=p["cashier1"])
    paid = date.today()
    Payment.objects.create(tenant=p["a"], reference="PAY-C", reservation=res, customer=cust, method="cash",
                           status="succeeded", currency="SLE", amount=Decimal("300"), rental_part=Decimal("200"),
                           paid_at=__import__("django").utils.timezone.now())
    structure(p, basis="commission", base="100.00", commission_percent="10.00")
    start = paid.replace(day=1)
    end = start + timedelta(days=30)
    if (end - start).days + 1 > 31:
        end = start + timedelta(days=29)
    assert run(p, frequency="commission", start=start, end=end).status_code == 201
    item = PayrollItem.objects.get()
    assert (item.basic, item.earnings, item.net) == (Decimal("100.00"), Decimal("20.00"), Decimal("120.00"))


def test_only_payroll_managers_have_access(p):
    structure(p)
    for who in ("cashier1", "mgr1", "acct", "fleet1"):
        c = client(p[who])
        assert c.get("/api/v1/payroll/structures/").status_code == 403, who
        assert c.get("/api/v1/payroll/runs/").status_code == 403, who
    assert client(p["customer"]).get("/api/v1/payroll/me/").status_code == 403
    assert APIClient().get("/api/v1/payroll/me/").status_code == 401
    assert client(p["admin_b"]).get("/api/v1/payroll/structures/").data == []
    assert structure(p, who="cashier1", by="admin_b", start="2026-02-01").status_code == 400  # foreign employee


def test_granted_branch_manager_is_confined_and_cannot_pay_themselves_alone(p):
    grant_payroll(p, "mgr1")
    assert structure(p, who="cashier1", by="mgr1").status_code == 201
    assert structure(p, who="cashier2", by="mgr1").status_code == 400  # other branch
    assert structure(p, who="mgr1", by="mgr1").status_code == 400  # own salary
    structure(p, who="mgr1", by="admin")
    structure(p, who="cashier2", by="admin")
    r = run(p, by="mgr1")
    assert r.status_code == 201
    assert {i.employee.email for i in PayrollItem.objects.all()} == {"cash1@a.test", "mgr1@a.test"}
    rid = r.data["id"]
    mine = PayrollItem.objects.get(employee=p["mgr1"])
    assert adjust(p, mine, by="mgr1").status_code == 400
    assert act(p, rid, "approve", by="mgr1").status_code == 400  # includes the approver
    assert act(p, rid, "approve", by="admin").status_code == 200


def test_employees_see_only_their_own_pay(p, outbox):
    structure(p, who="cashier1")
    structure(p, who="cashier2", base="2000.00")
    rid = run(p).data["id"]
    act(p, rid, "approve")
    for item in PayrollItem.objects.all():
        pay(p, item)
    mine = client(p["cashier1"]).get("/api/v1/payroll/me/").data
    assert [h["net"] for h in mine["history"]] == ["1000.00"] and mine["structure"]["base_amount"] == "1000.00"
    other = PayrollItem.objects.get(employee=p["cashier2"])
    assert client(p["cashier1"]).get(f"/api/v1/payroll/items/{other.pk}/payslip/").status_code == 404
    assert client(p["admin_b"]).get(f"/api/v1/payroll/items/{other.pk}/payslip/").status_code == 404


def test_dashboards_include_payroll_only_for_those_allowed(p, outbox):
    structure(p)
    today = date.today()
    start = today.replace(day=1)
    rid = run(p, start=start, end=start + timedelta(days=29)).data["id"]
    act(p, rid, "approve")
    pay(p, PayrollItem.objects.get())
    admin = client(p["admin"]).get("/api/v1/dashboard/").data["money"]
    assert admin["payroll"] == "1000.00" and admin["expenses"] == "1000.00"
    assert client(p["acct"]).get("/api/v1/dashboard/").data["payroll"] == "1000.00"
    manager = client(p["mgr1"]).get("/api/v1/dashboard/").data["money"]
    assert manager["payroll"] is None and manager["expenses"] == "0.00"
