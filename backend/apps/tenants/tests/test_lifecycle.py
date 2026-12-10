from decimal import Decimal

from apps.audit.models import AuditLog
from apps.billing.models import SubscriptionInvoice
from apps.tenants.models import CompanyStatusHistory, PlanPriceHistory, SubscriptionPlan, Tenant
from apps.tenants.tests.test_platform import platform_client  # noqa: F401

PLANS = "/api/v1/platform/plans/"
TENANTS = "/api/v1/platform/tenants/"


def mk_plan(code="basic", **kw):
    data = dict(name=code.title(), code=code, price=Decimal("100.00"), currency="SLE", billing_period="monthly")
    data.update(kw)
    return SubscriptionPlan.objects.create(**data)


def mk_tenant(slug="acme", plan=None, status="active"):
    return Tenant.objects.create(name=slug.title(), slug=slug, country="SL", status=status, plan=plan)


def test_price_change_needs_reason_confirmation_and_is_recorded(platform_client):
    plan = mk_plan()
    mk_tenant(plan=plan)
    url = f"{PLANS}{plan.id}/"
    assert platform_client.patch(url, {"price": "150.00"}, format="json").status_code == 400  # no reason
    ask = platform_client.patch(url, {"price": "150.00", "reason": "Costs rose"}, format="json")
    assert ask.status_code == 409 and ask.data["error"]["code"] == "confirm_subscribers"
    ok = platform_client.patch(url, {"price": "150.00", "reason": "Costs rose", "confirm_subscribers": True}, format="json")
    assert ok.status_code == 200
    row = PlanPriceHistory.objects.get()
    assert (row.previous_price, row.new_price, row.reason, row.subscribers_at_change) == (Decimal("100.00"), Decimal("150.00"), "Costs rose", 1)
    assert AuditLog.objects.filter(action="plan.price_changed").count() == 1
    assert platform_client.patch(url, {"name": "Renamed"}, format="json").status_code == 200  # no price: no reason needed
    assert platform_client.patch(url, {"price": "-5"}, format="json").status_code == 400


def test_issued_invoice_keeps_its_amount_after_price_change(platform_client):
    plan = mk_plan()
    t = mk_tenant(plan=plan)
    inv = SubscriptionInvoice.objects.create(number="X-1", tenant=t, plan=plan, plan_name="Basic", months=1, amount=Decimal("100.00"),
                                             currency="SLE", due_date="2026-12-01")
    platform_client.patch(f"{PLANS}{plan.id}/", {"price": "300.00", "reason": "r", "confirm_subscribers": True}, format="json")
    inv.refresh_from_db()
    assert inv.amount == Decimal("100.00")


def test_delete_archive_and_restore_plans(platform_client):
    unused = mk_plan("unused")
    assert platform_client.delete(f"{PLANS}{unused.id}/").status_code == 204
    used = mk_plan("used")
    mk_tenant(plan=used)
    refused = platform_client.delete(f"{PLANS}{used.id}/")
    assert refused.status_code == 400 and SubscriptionPlan.objects.filter(pk=used.pk).exists()
    arch = platform_client.post(f"{PLANS}{used.id}/archive/")
    assert arch.status_code == 200 and arch.data["lifecycle"] == "archived" and arch.data["is_active"] is False
    assert platform_client.patch(f"{PLANS}{used.id}/", {"is_active": True}, format="json").status_code == 400
    assert platform_client.post(f"{PLANS}{used.id}/restore/").data["lifecycle"] == "inactive"
    assert Tenant.objects.get(slug="acme").plan_id == used.id  # subscribers untouched


def test_migrate_previews_blocks_and_moves(platform_client):
    old, new = mk_plan("old"), mk_plan("new", price=Decimal("50.00"), max_branches=1)
    a = mk_tenant("a", old)
    b = mk_tenant("b", old)
    from apps.branches.models import Branch
    for i in range(2):
        Branch.objects.create(tenant=b, name=f"B{i}", code=f"B{i}", country="SL", city="X")
    body = {"to_plan": str(new.id)}
    prev = platform_client.post(f"{PLANS}{old.id}/migrate/", body, format="json")
    assert prev.status_code == 200 and prev.data["blocked"] == 1
    assert platform_client.post(f"{PLANS}{old.id}/migrate/", {**body, "confirm": True}, format="json").status_code == 400
    Branch.objects.filter(tenant=b).update(is_active=False)
    done = platform_client.post(f"{PLANS}{old.id}/migrate/", {**body, "confirm": True}, format="json")
    assert done.status_code == 200 and done.data["moved"] == 2
    a.refresh_from_db()
    assert a.plan_id == new.id and AuditLog.objects.filter(action="plan.migrated").count() == 1
    assert platform_client.get(f"{PLANS}{new.id}/details/").data["stats"]["total"] == 2


def test_company_suspend_delete_restore_with_history_and_public_codes(platform_client, client):
    t = mk_tenant()
    base = f"{TENANTS}{t.id}/"
    assert platform_client.post(base + "suspend/", {}, format="json").status_code == 400  # reason needed
    assert platform_client.post(base + "suspend/", {"reason": "Unpaid"}, format="json").status_code == 200
    pub = client.get("/api/v1/public/tenants/acme/")
    assert pub.status_code == 403 and pub.json()["error"]["code"] == "tenant_suspended" and "Unpaid" not in pub.content.decode()
    assert platform_client.post(base + "delete/", {"reason": "Closed"}, format="json").status_code == 200
    gone = client.get("/api/v1/public/tenants/acme/")
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "tenant_deleted"
    assert platform_client.post(base + "reactivate/", {}, format="json").status_code == 400  # deleted: restore first
    assert platform_client.post(base + "restore/", {}, format="json").status_code == 200
    t.refresh_from_db()
    assert t.status == "suspended"
    assert platform_client.post(base + "reactivate/", {}, format="json").status_code == 200
    assert CompanyStatusHistory.objects.filter(tenant=t).count() == 4
    assert len(platform_client.get(base + "history/").data) == 4


def test_plan_feature_switch_blocks_direct_api_calls(db):
    from apps.accounts.models import Role
    from apps.fleet.tests.test_fleet import client
    from apps.tenants.tests.test_auto_suspension import staff

    plan = mk_plan("feat", features={"payroll": False})
    t = mk_tenant("featco", plan)
    admin = staff(t, Role.COMPANY_ADMIN, "fa@x.test")
    blocked = client(admin).get("/api/v1/payroll/runs/")
    assert blocked.status_code == 403 and "plan" in str(blocked.data).lower()
    plan.features = {}
    plan.save()
    assert client(admin).get("/api/v1/payroll/runs/").status_code != 403
