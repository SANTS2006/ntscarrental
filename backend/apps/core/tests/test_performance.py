"""List screens must not run more database queries just because there are more rows (the "N+1" problem)."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.branches.models import Branch
from apps.fleet.tests.test_fleet import client, mk_user, mk_vehicle, w  # noqa: F401
from apps.maintenance.models import Expense
from apps.rentals.tests.test_rentals import give_back, handover, pay, sign
from apps.reports.library import REPORTS
from apps.reservations.tests.test_reservations import c, eligible  # noqa: F401

from .test_security import PUBLIC, routes, takes_an_id

START = timezone.now() + timedelta(hours=2)


def rental(c, number):
    """One complete rental on its own vehicle and customer, so every related list gains rows."""
    branch = Branch.objects.create(tenant=c["a"], name=f"P{number}", code=f"P{number}", country="SL", city="Bo")
    vehicle = mk_vehicle(c["a"], c["a1"], c["suv_a"], f"PRF-{number:03d}", name=f"Car {number}")
    customer = User.objects.create_user(f"p{number}@a.test", "x-Long-pass-123", full_name=f"P {number}",
                                        role=Role.CUSTOMER, tenant=c["a"], is_email_verified=True)
    eligible(customer)
    mk_user(f"s{number}@a.test", Role.CASHIER, c["a"], branch)
    Expense.objects.create(tenant=c["a"], vehicle=vehicle, branch=c["a1"], category="fuel", amount=Decimal("5"),
                           currency="SLE", expense_date=date.today(), description="Fuel")
    c["cust"] = customer
    response = client(customer).post("/api/v1/reservations/", {
        "vehicle": str(vehicle.id), "pickup": START.isoformat(), "return": (START + timedelta(days=3)).isoformat(),
        "return_branch": str(c["a1"].id), "accept_terms": True}, format="json")
    assert response.status_code == 201, response.data
    from apps.reservations.models import Reservation

    res = Reservation.objects.get(pk=response.data["id"])
    pay(c, res)
    assert sign(c, res).status_code == 200
    assert handover(c, res).status_code == 201
    assert give_back(c, res).status_code == 201


def list_urls():
    found = ["/" + t for t, _ in routes() if not takes_an_id(t) and not t.startswith(PUBLIC)]
    public = ["vehicles", "branches", "extras", "services", "categories"]
    found += [f"/api/v1/reports/{key}/" for key in REPORTS]
    return sorted(set(found + [f"/api/v1/public/tenants/alpha/{name}/" for name in public]))


def count_queries(user) -> dict:
    counts = {}
    who = client(user)
    for url in list_urls():
        cache.clear()
        with CaptureQueriesContext(connection) as captured:
            response = who.get(url)
        if response.status_code == 200:
            counts[url] = len(captured)
    return counts


def test_list_endpoints_do_not_query_once_per_row(c, outbox):
    rental(c, 1)
    first = count_queries(c["admin"])
    for number in range(2, 7):
        rental(c, number)
    second = count_queries(c["admin"])
    assert len(first) > 15, sorted(first)
    grown = {url: (first[url], second[url]) for url in first if second.get(url, 0) > first[url] + 2}
    assert not grown, grown
