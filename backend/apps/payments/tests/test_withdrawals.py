from decimal import Decimal

from apps.audit.models import AuditLog
from apps.fleet.tests.test_fleet import client
from apps.payments.models import Withdrawal
from apps.payments.tests.test_payments import record, reserve
from apps.reservations.tests.test_reservations import c  # noqa: F401
from apps.fleet.tests.test_fleet import w  # noqa: F401

URL = "/api/v1/withdrawals/"


def test_withdrawals_balance_permission_and_records(c, outbox):
    res = reserve(c)
    assert record(c, res, amount="350.00").status_code == 201  # 150 rental + 200 deposit
    admin = next(u for k, u in c.items() if getattr(u, "role", "") == "company_admin" and u.tenant == res.tenant)
    cl = client(admin)
    bal = cl.get(URL + "balance/").data
    assert bal["available"] == "150.00"  # the 200 deposit is held for the customer, not withdrawable

    body = {"amount": "100.00", "method": "bank", "destination": "Bank 123", "purpose": "Owner draw"}
    ok = cl.post(URL, body, format="json", HTTP_IDEMPOTENCY_KEY="w-1")
    assert ok.status_code == 201 and ok.data["balance_after"] == "50.00"
    again = cl.post(URL, body, format="json", HTTP_IDEMPOTENCY_KEY="w-1")
    assert again.status_code == 200 and Withdrawal.objects.count() == 1
    over = cl.post(URL, {**body, "amount": "60.00"}, format="json")
    assert over.status_code == 400 and Withdrawal.objects.count() == 1
    assert cl.post(URL, {**body, "method": "crypto"}, format="json").status_code == 400
    assert AuditLog.objects.filter(action="withdrawal.made").count() == 1

    assert client(c["cashier1"]).get(URL).status_code == 403  # no permission
    assert client(c["customer"]).get(URL).status_code == 403
    assert len(cl.get(URL).data["results"]) == 1

    wid = ok.data["id"]
    assert cl.post(f"{URL}{wid}/reverse/", {}, format="json").status_code == 400  # reason needed
    assert cl.post(f"{URL}{wid}/reverse/", {"reason": "Wrong account"}, format="json").status_code == 200
    assert cl.post(f"{URL}{wid}/reverse/", {"reason": "again"}, format="json").status_code == 400
    assert cl.get(URL + "balance/").data["available"] == "150.00"
    assert AuditLog.objects.filter(action="withdrawal.reversed").count() == 1
