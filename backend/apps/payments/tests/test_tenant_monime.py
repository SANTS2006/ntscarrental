import json

from rest_framework.test import APIClient

from apps.accounts.models import Role
from apps.fleet.tests.test_fleet import client
from apps.payments import gateway
from apps.payments.models import TenantMonimeConfig
from apps.payments.tests.test_payments import sign
from apps.tenants.tests.test_auto_suspension import staff
from apps.tenants.tests.test_lifecycle import mk_tenant
from apps.tenants.tests.test_platform import platform_client  # noqa: F401

URL = "/api/v1/monime/settings/"


def test_company_credentials_are_encrypted_never_returned_and_isolated(db, settings):
    settings.MONIME_ACCESS_TOKEN = "platform-token"
    settings.MONIME_SPACE_ID, settings.MONIME_AMOUNT_UNIT = "platform-space", "minor"
    a, b = mk_tenant("alpha"), mk_tenant("beta")
    admin_a, admin_b = staff(a, Role.COMPANY_ADMIN, "a@x.test"), staff(b, Role.COMPANY_ADMIN, "b@x.test")
    cashier = staff(a, Role.CASHIER, "c@x.test")
    body = {"space_id": "spc-alpha", "access_token": "tok-alpha-SECRET", "webhook_secret": "whsec-alpha-SECRET", "amount_unit": "minor"}
    r = client(admin_a).put(URL, body, format="json")
    assert r.status_code == 200 and r.data["configured"] and r.data["has_access_token"]
    assert "SECRET" not in json.dumps(r.data, default=str) and "SECRET" not in json.dumps(client(admin_a).get(URL).data, default=str)
    row = TenantMonimeConfig.objects.get(tenant=a)
    assert "SECRET" not in row.access_token_enc and "SECRET" not in row.webhook_secret_enc  # encrypted at rest
    assert client(cashier).put(URL, body, format="json").status_code == 403
    assert client(admin_b).get(URL).data["configured"] is False  # another company sees nothing of it
    # rotating the token is recorded; the old one is replaced
    r2 = client(admin_a).put(URL, {**body, "access_token": "tok-alpha-NEW-SECRET"}, format="json")
    assert r2.data["rotated_at"] is not None
    # each space uses only its own credentials
    from apps.tenants.models import Tenant

    a, b = Tenant.objects.get(pk=a.pk), Tenant.objects.get(pk=b.pk)  # fresh rows, as a real request has
    with gateway.tenant_credentials(a):
        assert gateway._cfg()["token"] == "tok-alpha-NEW-SECRET" and gateway._cfg()["space"] == "spc-alpha"
    with gateway.tenant_credentials(b):
        assert gateway._cfg()["space"] == "platform-space"  # no space of its own: the platform's, never alpha's
    assert gateway._cfg()["token"] == "platform-token"


def test_company_webhook_is_verified_with_that_companys_own_secret(db):
    a = mk_tenant("gamma")
    admin = staff(a, Role.COMPANY_ADMIN, "g@x.test")
    client(admin).put(URL, {"space_id": "s", "access_token": "t", "webhook_secret": "whsec-gamma-secret-1234567890", "amount_unit": "minor"}, format="json")
    raw = json.dumps({"event": {"id": "e1", "name": "other"}, "object": {}}).encode()
    hook = "/api/v1/payments/webhooks/monime/gamma/"
    bad = APIClient().post(hook, raw, content_type="application/json", HTTP_MONIME_SIGNATURE=sign(raw, secret="wrong-secret-0000000000000000"))
    assert bad.status_code == 401
    good = APIClient().post(hook, raw, content_type="application/json", HTTP_MONIME_SIGNATURE=sign(raw, secret="whsec-gamma-secret-1234567890"))
    assert good.status_code == 200
    assert APIClient().post("/api/v1/payments/webhooks/monime/nobody/", raw, content_type="application/json").status_code == 404
