import base64
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts.models import Role
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.maintenance.models import Expense
from apps.rentals.tests.test_rentals import give_back, handover, ready
from apps.reports import library, schedules
from apps.reports.models import ReportSchedule
from apps.reservations.tests.test_reservations import c  # noqa: F401

from .test_reports import get, paid, r, rows_by  # noqa: F401

URL = "/api/v1/report-schedules/"


def later(days):
    """A moment `days` ahead, at midday so every company's local hour is past the sending hour."""
    return (timezone.now() + timedelta(days=days)).replace(hour=12)


def subscribe(r, who="admin", report="financial-summary", frequency="daily", **extra):
    return client(r[who]).post(URL, {"report": report, "frequency": frequency, **extra}, format="json")


def test_period_can_span_years_but_not_forever(r):
    today = date.today()
    assert get(r, "revenue-by-period", **{"from": (today - timedelta(days=1500)).isoformat()}).status_code == 200
    assert get(r, "revenue-by-period", **{"from": (today - timedelta(days=1900)).isoformat()}).status_code == 400
    old = (today - timedelta(days=500)).isoformat()
    assert client(r["admin"]).get("/api/v1/dashboard/", {"from": old}).status_code == 400  # dashboard keeps its cap


def test_fleet_report_shows_distance_driven(r):
    res = ready(r)
    assert handover(r, res).status_code == 201
    out = res.handover.mileage_km
    assert give_back(r, res, mileage_km=out + 240).status_code == 201
    report = get(r, "fleet-utilisation").data
    row = next(x for x in report["rows"] if x["distance"])
    assert (row["distance"], row["per_rental"], report["totals"]["distance"]) == (240, 240, 240)


def test_share_out_adds_up_to_the_cent():
    shares = library.share_out(Decimal("100.00"), {"a": Decimal(1), "b": Decimal(1), "c": Decimal(1)})
    assert sorted(shares.values()) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert library.share_out(Decimal("10.00"), {"a": Decimal(0)}) == {"a": 0}


def test_overheads_are_shared_between_vehicles(r):
    paid(r)
    Expense.objects.create(tenant=r["a"], category="operating", amount=Decimal("90.00"), currency="SLE",
                           expense_date=date.today(), description="Office rent")
    equal = get(r, "vehicle-profitability", allocate="equal").data
    assert equal["totals"]["overheads"] == "90.00"
    assert Decimal(equal["totals"]["net_profit"]) == Decimal(equal["totals"]["profit"]) - Decimal("90")
    assert len({row["overheads"] for row in equal["rows"]}) == 1
    booked = rows_by(get(r, "vehicle-profitability", **{"from": date.today().isoformat(),
                                                        "to": (date.today() + timedelta(days=30)).isoformat(),
                                                        "allocate": "days"}).data, "vehicle_name")
    assert booked["Corolla (SLA-001)"]["overheads"] == "90.00"  # the only vehicle booked carries it
    plain = get(r, "vehicle-profitability", allocate="none").data
    assert "net_profit" not in plain["totals"]
    assert get(r, "vehicle-profitability", allocate="magic").status_code == 400


def test_scheduled_report_is_emailed_once_per_period(r, outbox):
    assert subscribe(r).status_code == 201
    assert subscribe(r).status_code == 400  # same report twice
    assert schedules.send_due() == 0  # the current day has not finished
    assert schedules.send_due(later(1)) == 1
    assert schedules.send_due(later(1)) == 0
    message = outbox.to(r["admin"].email)[-1]
    attachment = message["attachment"][0]
    assert attachment["name"].endswith(".pdf") and base64.b64decode(attachment["content"]).startswith(b"%PDF")
    assert ReportSchedule.objects.get().last_sent_at is not None


def test_periods(r):
    day = date(2026, 3, 4)  # a Wednesday
    assert schedules.period_for("daily", day) == (date(2026, 3, 3), date(2026, 3, 3))
    assert schedules.period_for("weekly", day) == (date(2026, 2, 23), date(2026, 3, 1))
    assert schedules.period_for("monthly", day) == (date(2026, 2, 1), date(2026, 2, 28))


def test_access_is_checked_again_when_sending(r, outbox):
    assert subscribe(r, who="acct", format="csv").status_code == 201
    acct = r["acct"]
    acct.role, acct.branch = Role.MECHANIC, r["mgr1"].branch
    acct.save(update_fields=["role", "branch"])
    assert schedules.send_due(later(1)) == 0
    assert not [m for m in outbox.to(acct.email) if "attachment" in m]
    assert "no longer" in ReportSchedule.objects.get().last_error


def test_a_failed_send_is_retried(r, outbox, monkeypatch):
    subscribe(r)

    def boom(*args, **kwargs):
        raise RuntimeError("mail down")

    real = schedules.send_templated
    monkeypatch.setattr(schedules, "send_templated", boom)
    assert schedules.send_due(later(1)) == 0
    monkeypatch.setattr(schedules, "send_templated", real)
    assert schedules.send_due(later(1)) == 1


def test_schedules_are_private_and_permission_checked(r):
    sid = subscribe(r).data["id"]
    assert client(r["acct"]).get(URL).data == []
    assert client(r["acct"]).delete(f"{URL}{sid}/").status_code == 404
    assert subscribe(r, report="nope").status_code == 400
    assert client(r["admin"]).delete(f"{URL}{sid}/").status_code == 204
