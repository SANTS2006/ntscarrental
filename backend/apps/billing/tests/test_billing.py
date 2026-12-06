"""Subscription invoices, online and manual payment, renewals and plan limits."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.billing import limits, services
from apps.billing.models import StoredFile, SubscriptionCheckout, SubscriptionInvoice
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.payments.tests.test_payments import complete, monime, post_event  # noqa: F401
from apps.tenants.models import SubscriptionPlan, Tenant

SUB, PAY = "/api/v1/company/subscription/", "/api/v1/company/subscription/checkout/"


@pytest.fixture
def plan(db):
    return SubscriptionPlan.objects.create(name="Pro", code="pro", billing_period="monthly", price=Decimal("49.00"),
                                           currency="SLE", max_vehicles=50, max_branches=10, max_staff=50)


@pytest.fixture
def root(db):
    user = User.objects.create_user("root@platform.test", "Str0ng!Passw0rd#", full_name="Root",
                                    role=Role.PLATFORM_ADMIN)
    api = APIClient()
    api.force_authenticate(user)
    return api


def checkout(w, plan, **extra):
    return client(w["admin"]).post(PAY, {"plan": plan.code, **extra}, format="json")


def test_month_arithmetic():
    assert services.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert services.add_months(date(2026, 12, 5), 12) == date(2027, 12, 5)


def test_online_payment_uses_the_plan_price_and_only_counts_once_verified(w, plan, monime):
    Tenant.objects.filter(pk=w["a"].pk).update(status="trial")
    r = checkout(w, plan, amount="1.00", price="1.00")
    assert r.status_code == 201, r.data
    invoice = SubscriptionInvoice.objects.get()
    assert invoice.amount == Decimal("49.00") and monime.created[0]["amount"] == Decimal("49.00")
    assert checkout(w, plan).data["redirect_url"] == r.data["redirect_url"] and len(monime.created) == 1
    assert invoice.status == "open" and client(w["admin"]).get(SUB).data["state"] == "none"

    post_event("sps-1", event_id="early")  # a notification while Monime still says pending pays nothing
    invoice.refresh_from_db()
    assert invoice.status == "open"

    assert complete(monime).data["status"] == "succeeded"
    assert complete(monime, event_id="again").data["status"] == "already_succeeded"
    invoice.refresh_from_db()
    tenant = Tenant.objects.get(pk=w["a"].pk)
    today = timezone.localdate()
    assert invoice.status == "paid" and invoice.method == "monime"
    assert tenant.plan == plan and tenant.status == "active"
    assert invoice.period_start == today
    assert invoice.period_end == services.add_months(today, 1) - timedelta(days=1)
    data = client(w["admin"]).get(SUB).data
    assert data["state"] == "paid" and data["invoices"][0]["number"] == invoice.number


def test_paying_early_adds_time_instead_of_overlapping(w, plan, monime):
    checkout(w, plan)
    complete(monime)
    first = SubscriptionInvoice.objects.get()
    checkout(w, plan)
    complete(monime, sid="sps-2", event_id="second")
    second = SubscriptionInvoice.objects.exclude(pk=first.pk).get()
    assert second.period_start == first.period_end + timedelta(days=1)


def test_only_a_company_administrator_pays_and_sees_only_their_own(w, plan, monime):
    for who in ("mgr1", "cashier1"):
        assert client(w[who]).get(SUB).status_code == 403
        assert client(w[who]).post(PAY, {"plan": plan.code}, format="json").status_code == 403
    checkout(w, plan)
    assert client(w["admin_b"]).get(SUB).data["invoices"] == []
    assert client(w["admin"]).get("/api/v1/platform/invoices/").status_code == 403


def test_without_monime_nothing_is_billed(w, plan, settings):
    settings.MONIME_ACCESS_TOKEN = ""
    r = checkout(w, plan)
    assert r.status_code == 503 and r.data["error"]["code"] == "gateway_unavailable"
    assert not SubscriptionInvoice.objects.exists()


def test_platform_admin_bills_and_records_money_received(w, plan, root, outbox):
    r = root.post("/api/v1/platform/invoices/", {"tenant": str(w["a"].pk), "plan": str(plan.pk), "months": 3,
                                                  "amount": "120.00"}, format="json")
    assert r.status_code == 201, r.data
    url = f"/api/v1/platform/invoices/{r.data['id']}/"
    assert root.post(url + "record-payment/", {"method": "monime"}, format="json").status_code == 400
    paid = root.post(url + "record-payment/", {"method": "bank_transfer", "reference": "BK-1"}, format="json")
    assert paid.status_code == 200 and paid.data["status"] == "paid" and paid.data["period_end"]
    dashboard = root.get("/api/v1/platform/dashboard/").data
    assert dashboard["subscription_revenue"] == [{"currency": paid.data["currency"], "total": "120.00"}]
    assert root.post(url + "record-payment/", {"method": "cash"}, format="json").status_code == 400
    assert root.post(url + "void/").status_code == 400
    assert Tenant.objects.get(pk=w["a"].pk).plan == plan
    assert "Payment received for invoice" in outbox.to("admin@a.test")[-1]["subject"]


def test_renewal_invoice_is_raised_once_a_week_ahead(w, plan, outbox):
    invoice = services.open_invoice(tenant=w["a"], plan=plan, months=1)
    services.mark_paid(invoice.pk, method="cash")
    assert services.send_renewals() == 0  # a month is still left
    SubscriptionInvoice.objects.filter(pk=invoice.pk).update(period_end=timezone.localdate() + timedelta(days=3))
    assert services.send_renewals() == 1 and services.send_renewals() == 0
    renewal = SubscriptionInvoice.objects.get(status="open")
    assert renewal.due_date == timezone.localdate() + timedelta(days=4)
    assert Tenant.objects.get(pk=w["a"].pk).status == "active"


def test_a_plan_too_small_for_the_company_cannot_be_bought(w, monime):
    tiny = SubscriptionPlan.objects.create(name="Tiny", code="tiny", price=Decimal("5"), currency="SLE",
                                           max_vehicles=0)
    r = checkout(w, tiny)
    assert r.status_code == 400 and "too small" in str(r.data)


def test_limits_stop_additions_but_keep_what_exists(w, plan):
    have = limits.usage(w["a"])
    plan.max_branches, plan.max_staff, plan.max_vehicles = have["branches"], have["staff"], have["vehicles"]
    plan.save()
    Tenant.objects.filter(pk=w["a"].pk).update(plan=plan)
    admin = client(w["admin"])
    r = admin.post("/api/v1/branches/", {"name": "New", "code": "NEW", "city": "Bo", "country": "SL"}, format="json")
    assert r.status_code == 400 and "Your plan allows" in str(r.data), r.data
    r = admin.post("/api/v1/staff/", {"email": "new@a.test", "full_name": "N", "phone": "+23277000000",
                                      "role": "accountant"}, format="json")
    assert r.status_code == 400 and "Your plan allows" in str(r.data), r.data
    assert limits.usage(w["a"]) == have
    # retiring one frees a place; bringing it back needs one
    url = f"/api/v1/vehicles/{w['v1'].pk}/set-status/"
    assert admin.post(url, {"status": "inactive"}, format="json").status_code == 200
    plan.max_vehicles = have["vehicles"] - 1
    plan.save()
    assert admin.post(url, {"status": "available"}, format="json").status_code == 400
    assert limits.usage(w["b"])["branches"] >= 1  # the other company is not counted or limited


def test_storage_limit(w, plan):
    plan.storage_mb = 1
    plan.save()
    Tenant.objects.filter(pk=w["a"].pk).update(plan=plan)
    StoredFile.objects.create(tenant=w["a"], public_id="rental/x/1", size=1024 * 1024 - 10)
    assert not limits.storage_exceeded(w["a"], 10) and limits.storage_exceeded(w["a"], 11)
    assert not limits.storage_exceeded(w["b"], 10**9)
