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


def test_platform_analytics_numbers_and_access(platform_client, db):
    from django.utils import timezone as tz

    plan = mk_plan("an", price=Decimal("120.00"), billing_period="annual")
    t = mk_tenant("anco", plan)
    SubscriptionInvoice.objects.create(number="A-1", tenant=t, plan=plan, plan_name="An", months=12, amount=Decimal("120.00"),
                                       currency="SLE", due_date=tz.localdate(), status="paid", paid_at=tz.now())
    r = platform_client.get("/api/v1/platform/analytics/?range=30d")
    assert r.status_code == 200
    assert r.data["companies"]["active"] == 1 and r.data["payments"]["revenue"][0]["total"] == "120.00"
    assert r.data["subscriptions"]["mrr"][0]["value"] == "10.00" and r.data["subscriptions"]["arr"][0]["value"] == "120.00"
    assert r.data["subscriptions"]["by_plan"][0]["subscribers"] == 1
    assert platform_client.get("/api/v1/platform/analytics/?range=custom&from=2026-02-01&to=2026-01-01").status_code == 400
    assert platform_client.get("/api/v1/platform/analytics/?range=bogus").status_code == 400
    from rest_framework.test import APIClient
    assert APIClient().get("/api/v1/platform/analytics/").status_code in (401, 403)


def test_restricted_platform_roles_and_who_can_change_them(platform_client, db):
    from rest_framework.test import APIClient

    from apps.accounts.models import Role, User

    plan = mk_plan("rp")
    mk_tenant("rpco", plan)
    support = User.objects.create_user("support@nts.test", "Str0ng-Pass-123", full_name="Support", role=Role.PLATFORM_ADMIN,
                                       is_email_verified=True, platform_permissions=["companies.manage", "finance.view"])
    c = APIClient()
    c.force_authenticate(support)
    assert c.get("/api/v1/platform/analytics/").status_code == 200
    assert c.get("/api/v1/platform/withdrawals/balance/").status_code == 403  # no finance.withdraw
    assert c.delete(f"{PLANS}{plan.id}/").status_code == 403 and c.post(f"{PLANS}{plan.id}/archive/").status_code == 403
    assert c.patch(f"{PLANS}{plan.id}/", {"price": "9.00", "reason": "x", "confirm_subscribers": True}, format="json").status_code == 403
    assert c.get("/api/v1/platform/admins/").status_code == 200
    assert c.patch("/api/v1/platform/admins/", {"user": str(support.pk), "permissions": []}, format="json").status_code == 403
    # the unrestricted administrator can change roles, but not restrict themself
    me = User.objects.filter(role=Role.PLATFORM_ADMIN, platform_permissions__isnull=True).first()
    assert platform_client.patch("/api/v1/platform/admins/", {"user": str(support.pk), "permissions": ["finance.view", "bogus"]}, format="json").status_code == 400
    ok = platform_client.patch("/api/v1/platform/admins/", {"user": str(support.pk), "permissions": ["finance.withdraw"]}, format="json")
    support.refresh_from_db()
    c.force_authenticate(support)  # a real request loads the user afresh
    assert ok.status_code == 200 and c.get("/api/v1/platform/withdrawals/balance/").status_code == 200
    assert platform_client.patch("/api/v1/platform/admins/", {"user": str(me.pk), "permissions": []}, format="json").status_code == 400


def test_global_data_edit_delete_restore_with_reason_and_audit(platform_client, db):
    from apps.audit.models import AuditLog
    from apps.branches.models import Branch
    from apps.offerings.models import Service

    t = mk_tenant("gdco", mk_plan("gd"))
    svc = Service.objects.create(tenant=t, name="Airport pickup", price=Decimal("10.00"), price_unit="fixed")
    br = Branch.objects.create(tenant=t, name="Main", code="M1", country="SL", city="Freetown")
    listing = platform_client.get(f"/api/v1/platform/data/?resource=services&tenant={t.pk}")
    assert listing.status_code == 200 and listing.data["results"][0]["label"] == "Airport pickup"
    url = f"/api/v1/platform/data/services/{svc.pk}/"
    assert platform_client.patch(url, {"changes": {"price": "12.00"}}, format="json").status_code == 400  # needs a reason
    ok = platform_client.patch(url, {"changes": {"price": "12.00", "tenant": "x"}, "reason": "Fix typo"}, format="json")
    assert ok.status_code == 200 and ok.data["price"] == "12.00"
    assert AuditLog.objects.filter(action="platform.data_edited", tenant=t).exists()
    assert platform_client.delete(url, {"reason": "Duplicate entry"}, format="json").status_code == 204
    assert not Service.objects.filter(pk=svc.pk).exists()
    deleted = platform_client.get(f"/api/v1/platform/data/?resource=services&tenant={t.pk}").data["deleted"]
    assert platform_client.post(f"/api/v1/platform/data/restore/{deleted[0]['id']}/").status_code == 200
    assert Service.objects.get(pk=svc.pk).price == Decimal("12.00")
    assert platform_client.post(f"/api/v1/platform/data/restore/{deleted[0]['id']}/").status_code == 404
    assert platform_client.get("/api/v1/platform/data/?resource=payments&tenant=" + str(t.pk)).status_code == 400
    assert br.pk


def test_platform_staff_creation_and_extra_data_kinds(platform_client, db):
    from apps.accounts.models import Role, User
    from apps.reservations.models import Reservation

    r = platform_client.post("/api/v1/platform/admins/", {"email": "Fin@nts.test", "full_name": "Fin", "template": "finance"}, format="json")
    assert r.status_code == 201 and r.data["temporary_password"]
    u = User.objects.get(email="fin@nts.test")
    assert u.must_change_password and u.platform_permissions == ["finance.view", "finance.withdraw", "audit.view"]
    assert platform_client.post("/api/v1/platform/admins/", {"email": "fin@nts.test", "full_name": "x"}, format="json").status_code == 400
    from rest_framework.test import APIClient
    c = APIClient(); c.force_authenticate(u)
    assert c.post("/api/v1/platform/admins/", {"email": "z@nts.test", "full_name": "Z"}, format="json").status_code == 403
    t = mk_tenant("pplco", mk_plan("pp"))
    cust = User.objects.create_user("cu@x.test", "Str0ng-Pass-123", full_name="Old Name", role=Role.CUSTOMER, tenant=t, is_email_verified=True)
    url = f"/api/v1/platform/data/customers/{cust.pk}/"
    ok = platform_client.patch(url, {"changes": {"full_name": "New Name", "email": "hack@x.test"}, "reason": "Spelling fix"}, format="json")
    assert ok.status_code == 200 and ok.data["full_name"] == "New Name"
    cust.refresh_from_db(); assert cust.email == "cu@x.test"
    assert platform_client.delete(url, {"reason": "no longer wanted"}, format="json").status_code == 400
    assert platform_client.patch(f"/api/v1/platform/data/staff/{cust.pk}/", {"changes": {"phone": "1"}, "reason": "wrong kind"}, format="json").status_code == 404
