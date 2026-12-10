from decimal import Decimal

from django.utils import timezone

from apps.billing.models import PlatformWithdrawal, SubscriptionInvoice
from apps.fleet.tests.test_fleet import client
from apps.payments.models import Withdrawal
from apps.tenants.models import PlatformSettings
from apps.tenants.tests.test_lifecycle import mk_plan, mk_tenant
from apps.tenants.tests.test_platform import platform_client  # noqa: F401

URL = "/api/v1/platform/withdrawals/"


def paid(tenant, plan, amount):
    SubscriptionInvoice.objects.create(number=f"N-{amount}", tenant=tenant, plan=plan, plan_name="P", months=1, amount=amount,
                                       currency="SLE", due_date=timezone.localdate(), status="paid", paid_at=timezone.now())


def test_platform_withdrawals_balance_rules_and_separation(platform_client):
    PlatformSettings.load()
    plan = mk_plan()
    t = mk_tenant(plan=plan)
    paid(t, plan, Decimal("500.00"))
    assert platform_client.get(URL + "balance/").data["available"] == "500.00"
    body = {"amount": "200.00", "method": "bank", "destination": "Platform account"}
    ok = platform_client.post(URL, body, format="json", HTTP_IDEMPOTENCY_KEY="k1")
    assert ok.status_code == 201 and ok.data["balance_after"] == "300.00"
    assert platform_client.post(URL, body, format="json", HTTP_IDEMPOTENCY_KEY="k1").status_code == 200
    assert PlatformWithdrawal.objects.count() == 1
    assert platform_client.post(URL, {**body, "amount": "400.00"}, format="json").status_code == 400  # over balance
    assert Withdrawal.objects.count() == 0  # a company's own withdrawals are untouched
    wid = ok.data["id"]
    assert platform_client.post(f"{URL}{wid}/reverse/", {"reason": "Wrong account"}, format="json").status_code == 200
    assert platform_client.get(URL + "balance/").data["available"] == "500.00"


def test_only_platform_administrator_can_use_it(db, platform_client):
    from apps.accounts.models import Role
    from apps.tenants.tests.test_auto_suspension import staff

    t = mk_tenant("z")
    admin = staff(t, Role.COMPANY_ADMIN, "ca@x.test")
    assert client(admin).get(URL).status_code == 403
    assert client(admin).post(URL, {"amount": "1", "method": "bank", "destination": "x"}, format="json").status_code == 403
