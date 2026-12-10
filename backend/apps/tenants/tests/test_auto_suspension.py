from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.billing import services as billing
from apps.billing.models import SubscriptionInvoice
from apps.tenants import lifecycle
from apps.tenants.models import CompanyStatusHistory, SubscriptionPlan, Tenant, TenantSettings
from apps.tenants.tests.test_lifecycle import mk_plan, mk_tenant  # noqa: F401
from apps.tenants.tests.test_platform import platform_client  # noqa: F401

PW = "Str0ng-Pass-123"


def staff(tenant, role, email):
    from apps.branches.models import Branch

    branch = Branch.objects.get_or_create(tenant=tenant, code="B1", defaults=dict(name="B1", country="SL", city="X"))[0]
    return User.objects.create_user(email, PW, full_name=email, role=role, tenant=tenant, is_email_verified=True,
                                    branch=branch if role != Role.COMPANY_ADMIN else None)


def login(email):
    c = APIClient()
    r = c.post("/api/v1/auth/login/", {"email": email, "password": PW}, format="json")
    if r.status_code == 200:
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    return c, r


def test_trial_expiry_suspends_then_admin_can_only_reach_billing_and_payment_restores(db):
    plan = mk_plan(price=Decimal("100.00"), trial_days=14)
    t = mk_tenant(plan=plan, status="trial")
    TenantSettings.objects.get_or_create(tenant=t)
    admin = staff(t, Role.COMPANY_ADMIN, "boss@x.test")
    staff(t, Role.CASHIER, "cash@x.test")
    assert lifecycle.suspend_unpaid() == 0  # inside the trial
    Tenant.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(days=15))
    t.refresh_from_db()
    assert lifecycle.suspend_unpaid() == 1 and lifecycle.suspend_unpaid() == 0  # idempotent
    t.refresh_from_db()
    assert t.status == "suspended" and t.suspension_kind == "subscription"
    assert CompanyStatusHistory.objects.filter(tenant=t, new_status="suspended").count() == 1
    assert login("cash@x.test")[1].status_code == 401  # staff blocked
    c, r = login("boss@x.test")
    assert r.status_code == 200 and r.data["user"]["billing_only"] is True
    assert c.get("/api/v1/company/subscription/").status_code == 200
    blocked = c.get("/api/v1/branches/")
    assert blocked.status_code == 403
    inv = billing.open_invoice(tenant=t, plan=plan, months=1)
    billing.mark_paid(inv.pk, method="cash", actor=admin)
    t.refresh_from_db()
    assert t.status == "active" and t.suspension_kind == ""
    assert login("cash@x.test")[1].status_code == 200


def test_paid_period_lapse_suspends_after_grace_and_manual_suspension_is_not_lifted_by_payment(db, platform_client):
    plan = mk_plan(price=Decimal("100.00"))
    t = mk_tenant(plan=plan)
    SubscriptionInvoice.objects.create(number="P-1", tenant=t, plan=plan, plan_name="B", months=1, amount=100, currency="SLE",
                                       due_date=timezone.localdate(), status="paid", paid_at=timezone.now(),
                                       period_start=timezone.localdate() - timedelta(days=40),
                                       period_end=timezone.localdate() - timedelta(days=10))
    assert lifecycle.suspend_unpaid() == 1
    # a platform administrator cannot activate it while it is unpaid
    r = platform_client.post(f"/api/v1/platform/tenants/{t.id}/reactivate/", {}, format="json")
    assert r.status_code == 400
    inv = billing.open_invoice(tenant=t, plan=plan, months=1)
    billing.mark_paid(inv.pk, method="cash")
    t.refresh_from_db()
    assert t.status == "active"
    # manual suspension stays until the platform lifts it, whatever is paid
    platform_client.post(f"/api/v1/platform/tenants/{t.id}/suspend/", {"reason": "Fraud check"}, format="json")
    inv2 = billing.open_invoice(tenant=t, plan=plan, months=1)
    billing.mark_paid(inv2.pk, method="cash")
    t.refresh_from_db()
    assert t.status == "suspended" and t.suspension_kind == "manual"
    assert platform_client.post(f"/api/v1/platform/tenants/{t.id}/reactivate/", {}, format="json").status_code == 200
