"""Server-side search, the staff role table and what a booking still owes."""
from decimal import Decimal

from apps.accounts import rbac
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.payments.tests.test_payments import monime, reserve  # noqa: F401
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401


def detail(c, res):
    return client(c["cust"]).get(f"/api/v1/reservations/{res.id}/").data


def test_balance_due_includes_an_unpaid_deposit(c, outbox):
    res = reserve(c)
    Reservation.objects.filter(pk=res.pk).update(deposit_amount=Decimal("50.00"), amount_paid=res.total_amount)
    data = detail(c, res)
    assert data["balance_due"] == "50.00" and data["deposit_due"] == "50.00"  # was shown as 0 before
    Reservation.objects.filter(pk=res.pk).update(deposit_paid=Decimal("50.00"))
    assert detail(c, res)["balance_due"] == "0.00"


def test_a_cancelled_booking_owes_nothing(c, outbox):
    res = reserve(c)
    Reservation.objects.filter(pk=res.pk).update(status=Reservation.Status.CANCELLED)
    data = detail(c, res)
    assert data["balance_due"] == "0.00" and data["deposit_due"] == "0.00"


def test_staff_role_table_comes_from_rbac(c):
    r = client(c["admin"]).get("/api/v1/staff/roles/")
    assert r.status_code == 200, r.data
    assert r.data["permissions"] == rbac.PERMISSIONS
    assert r.data["role_defaults"]["cashier"] == sorted(rbac.ROLE_DEFAULTS["cashier"])
    assert "customer" not in r.data["role_defaults"]
    assert client(c["cust"]).get("/api/v1/staff/roles/").status_code == 403


def test_payments_can_be_searched_but_only_within_ones_own_records(c, monime):
    res = reserve(c)
    assert client(c["cust"]).post("/api/v1/payments/initiate/", {"reservation": str(res.id)},
                                  format="json").status_code in (200, 201)
    found = lambda who, term: client(c[who]).get("/api/v1/payments/", {"search": term}).data["count"]
    assert found("cust", res.reference) == 1
    assert found("admin", "cust@a.test") == 1
    assert found("admin", "no-such-thing") == 0
    assert found("cust2", res.reference) == 0 and found("admin_b", res.reference) == 0
