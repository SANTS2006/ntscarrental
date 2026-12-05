"""The report catalogue.

Each report is a function of a `Scope` (company, branch, local-date period, grouping) returning columns, rows and
optional totals. Money is Decimal and formatted to 2 places. Deposits are never revenue. Days are the
company's local calendar days.
"""
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, F, Sum

from apps.accounts.models import Role, User
from apps.fleet.models import Vehicle
from apps.fleet.services import tenant_zone
from apps.maintenance import services as maintenance
from apps.maintenance.models import Expense, MaintenanceRecord
from apps.payments.models import Payment, Refund
from apps.payroll.models import PayrollItem
from apps.rentals.models import DepositEntry, VehicleHandover, VehicleReturn
from apps.reservations.models import Reservation

from . import metrics

R = Reservation.Status
ZERO = Decimal("0")
CONVERTED = [R.CONFIRMED, R.AWAITING_COLLECTION, R.COLLECTED, R.ACTIVE, R.RETURN_PENDING, R.RETURNED,
             R.INSPECTION_COMPLETED, R.COMPLETED]
PENDING = [R.PENDING, R.AWAITING_PAYMENT, R.PAYMENT_PROCESSING, R.PAYMENT_CONFIRMED]
GROUPS = ("day", "week", "month", "year")
ALLOCATIONS = ("days", "equal", "none")
CENT = Decimal("0.01")


@dataclass
class Scope:
    tenant: object
    start: date
    end: date
    branch_id: str | None = None
    group: str = "month"
    include_payroll: bool = False
    allocate: str = "days"  # how vehicle profitability shares overheads: days | equal | none

    @property
    def window(self):
        return metrics.window(self.tenant, self.start, self.end)

    def local(self, moment) -> date:
        return moment.astimezone(tenant_zone(self.tenant)).date()

    def bucket(self, day: date) -> str:
        if self.group == "day":
            return day.isoformat()
        if self.group == "week":
            return (day - timedelta(days=day.weekday())).isoformat()  # Monday of that week
        return f"{day:%Y}" if self.group == "year" else f"{day:%Y-%m}"

    # -- base querysets, always tenant (and branch) scoped
    def reservations(self):
        qs = Reservation.objects.for_tenant(self.tenant)
        return qs.filter(pickup_branch_id=self.branch_id) if self.branch_id else qs

    def payments(self):
        frm, to = self.window
        qs = Payment.objects.filter(tenant=self.tenant, status="succeeded", paid_at__gte=frm, paid_at__lt=to)
        return qs.filter(branch_id=self.branch_id) if self.branch_id else qs

    def refunds(self):
        frm, to = self.window
        qs = Refund.objects.filter(tenant=self.tenant, status="processed", updated_at__gte=frm, updated_at__lt=to)
        return qs.filter(payment__branch_id=self.branch_id) if self.branch_id else qs

    def deposit_entries(self, period=True):
        qs = DepositEntry.objects.filter(tenant=self.tenant)
        if period:
            frm, to = self.window
            qs = qs.filter(created_at__gte=frm, created_at__lt=to)
        return qs.filter(reservation__pickup_branch_id=self.branch_id) if self.branch_id else qs

    def expenses(self):
        qs = Expense.objects.filter(tenant=self.tenant, voided_at__isnull=True,
                                    expense_date__range=(self.start, self.end))
        return qs.filter(branch_id=self.branch_id) if self.branch_id else qs

    def payroll(self):
        frm, to = self.window
        qs = PayrollItem.objects.filter(tenant=self.tenant, paid_at__gte=frm, paid_at__lt=to)
        return qs.filter(employee__branch_id=self.branch_id) if self.branch_id else qs

    def vehicles(self):
        qs = Vehicle.objects.for_tenant(self.tenant).select_related("category", "branch")
        return qs.filter(branch_id=self.branch_id) if self.branch_id else qs


def m(value) -> str:
    return metrics.money(value)


def result(columns, rows, totals=None, note=""):
    """columns: [(key, label, kind)] where kind is text | number | money | percent."""
    return {"columns": [{"key": k, "label": label, "kind": kind} for k, label, kind in columns], "rows": rows,
            "totals": totals or {}, "note": note}


def total_of(rows, *keys) -> dict:
    return {k: m(sum((Decimal(r[k]) for r in rows), ZERO)) for k in keys}


# ------------------------------------------------------------------ reservations
def reservations_by_period(s: Scope):
    frm, to = s.window
    data = defaultdict(lambda: {"total": 0, "completed": 0, "cancelled": 0, "pending": 0, "converted": 0})
    for status, created in s.reservations().filter(created_at__gte=frm, created_at__lt=to).values_list("status", "created_at"):
        row = data[s.bucket(s.local(created))]
        row["total"] += 1
        row["completed"] += status == R.COMPLETED
        row["cancelled"] += status in (R.CANCELLED, R.REFUNDED)
        row["pending"] += status in PENDING
        row["converted"] += status in CONVERTED
    rows = [{"period": k, **v, "conversion": f"{v['converted'] * 100 / v['total']:.1f}"} for k, v in sorted(data.items())]
    keys = ("total", "completed", "cancelled", "pending", "converted")
    totals = {k: sum(r[k] for r in rows) for k in keys}
    totals["conversion"] = f"{totals['converted'] * 100 / totals['total']:.1f}" if totals["total"] else "0.0"
    return result([("period", "Period", "text"), ("total", "Reservations", "number"), ("converted", "Confirmed or later", "number"),
                   ("completed", "Completed", "number"), ("cancelled", "Cancelled", "number"),
                   ("pending", "Pending", "number"), ("conversion", "Conversion %", "percent")], rows, totals,
                  "Conversion is the share of reservations made in the period that reached confirmation.")


# ------------------------------------------------------------------ revenue
def revenue_by_period(s: Scope):
    data = defaultdict(lambda: {"collected": ZERO, "refunded": ZERO, "recovered": ZERO})
    for paid_at, rental in s.payments().values_list("paid_at", "rental_part"):
        data[s.bucket(s.local(paid_at))]["collected"] += rental
    for at, portion in s.refunds().values_list("updated_at", "rental_portion"):
        data[s.bucket(s.local(at))]["refunded"] += portion
    for at, kind, amount in s.deposit_entries().filter(entry_type__in=["deduction", "reversal"]
                                                       ).values_list("created_at", "entry_type", "amount"):
        data[s.bucket(s.local(at))]["recovered"] += amount if kind == "deduction" else -amount
    rows = [{"period": k, "collected": m(v["collected"]), "refunded": m(v["refunded"]), "recovered": m(v["recovered"]),
             "revenue": m(v["collected"] - v["refunded"] + v["recovered"])} for k, v in sorted(data.items())]
    return result([("period", "Period", "text"), ("collected", "Rental collected", "money"),
                   ("refunded", "Rental refunded", "money"), ("recovered", "Deposit recoveries", "money"),
                   ("revenue", "Revenue", "money")], rows, total_of(rows, "collected", "refunded", "recovered", "revenue"))


def _revenue_by(s: Scope, key: str, label: str):
    """Rental money collected less rental refunds, plus deposit recoveries, grouped by a reservation attribute."""
    totals: dict = defaultdict(lambda: [ZERO, 0])
    for row in s.payments().values(name=F(f"reservation__{key}")).annotate(total=Sum("rental_part"), n=Count("reservation", distinct=True)):
        totals[row["name"]][0] += row["total"] or ZERO
        totals[row["name"]][1] += row["n"]
    for row in s.refunds().values(name=F(f"payment__reservation__{key}")).annotate(total=Sum("rental_portion")):
        totals[row["name"]][0] -= row["total"] or ZERO
    for kind, sign in (("deduction", 1), ("reversal", -1)):
        for row in s.deposit_entries().filter(entry_type=kind).values(name=F(f"reservation__{key}")).annotate(total=Sum("amount")):
            totals[row["name"]][0] += sign * (row["total"] or ZERO)
    rows = sorted(({"name": str(k), "bookings": v[1], "revenue": m(v[0])} for k, v in totals.items()),
                  key=lambda r: Decimal(r["revenue"]), reverse=True)
    return result([("name", label, "text"), ("bookings", "Paying bookings", "number"), ("revenue", "Revenue", "money")],
                  rows, total_of(rows, "revenue"))


def revenue_by_vehicle(s: Scope):
    return _revenue_by(s, "vehicle__name", "Vehicle")


def revenue_by_category(s: Scope):
    return _revenue_by(s, "vehicle__category__name", "Category")


def revenue_by_branch(s: Scope):
    return _revenue_by(s, "pickup_branch__name", "Branch")


def collections_by_method(s: Scope):
    labels = dict(Payment.Method.choices)
    rows = [{"method": labels.get(r["method"], r["method"]), "count": r["n"], "amount": m(r["total"])}
            for r in s.payments().values("method").annotate(total=Sum("amount"), n=Count("id")).order_by("-total")]
    return result([("method", "Payment method", "text"), ("count", "Payments", "number"), ("amount", "Collected", "money")],
                  rows, total_of(rows, "amount"), "Collections include security deposits; they are not all revenue.")


# ------------------------------------------------------------------ expenses
def expenses_by_category(s: Scope):
    labels = dict(Expense.Category.choices)
    rows = [{"category": labels.get(r["category"], r["category"]), "amount": m(r["total"])}
            for r in s.expenses().values("category").annotate(total=Sum("amount")).order_by("-total")]
    if s.include_payroll:
        salaries = s.payroll().aggregate(t=Sum("gross"))["t"]
        if salaries:
            rows.append({"category": "Staff salaries", "amount": m(salaries)})
    return result([("category", "Category", "text"), ("amount", "Amount", "money")], rows, total_of(rows, "amount"),
                  "" if s.include_payroll else "Salaries are not included for your access level.")


def expenses_by_branch(s: Scope):
    rows = [{"branch": r["branch__name"] or "Company-wide", "amount": m(r["total"])}
            for r in s.expenses().values("branch__name").annotate(total=Sum("amount")).order_by("-total")]
    return result([("branch", "Branch", "text"), ("amount", "Operating expenses", "money")], rows, total_of(rows, "amount"),
                  "Excludes salaries.")


# ------------------------------------------------------------------ fleet
def fleet_utilisation(s: Scope):
    frm, to = s.window
    period_days = Decimal((s.end - s.start).days + 1)
    used: dict = defaultdict(float)
    count: dict = defaultdict(int)
    for vehicle_id, start, end in s.reservations().filter(status__in=metrics.RENTED_STATES, start_at__lt=to, end_at__gt=frm
                                                          ).values_list("vehicle_id", "start_at", "end_at"):
        used[vehicle_id] += (min(end, to) - max(start, frm)).total_seconds() / 86400
        count[vehicle_id] += 1
    distance: dict = defaultdict(int)
    returned: dict = defaultdict(int)
    for vehicle_id, out_km, in_km in VehicleReturn.objects.filter(
            tenant=s.tenant, returned_at__gte=frm, returned_at__lt=to, reservation__in=s.reservations(),
            reservation__handover__isnull=False,
    ).values_list("reservation__vehicle_id", "reservation__handover__mileage_km", "mileage_km"):
        distance[vehicle_id] += max(0, in_km - out_km)
        returned[vehicle_id] += 1
    jobs = dict(MaintenanceRecord.objects.filter(tenant=s.tenant, start_at__gte=frm, start_at__lt=to)
                .exclude(status="cancelled").values_list("vehicle_id").annotate(n=Count("id")))
    rows = []
    for v in s.vehicles():
        days = Decimal(str(round(used.get(v.pk, 0), 1)))
        rows.append({"vehicle": f"{v.name} ({v.registration_number})", "category": v.category.name, "branch": v.branch.name,
                     "status": v.get_status_display(), "rentals": count.get(v.pk, 0), "days": str(days),
                     "utilisation": f"{min(Decimal(100), days * 100 / period_days):.1f}",
                     "distance": distance.get(v.pk, 0),
                     "per_rental": round(distance[v.pk] / returned[v.pk]) if returned.get(v.pk) else 0,
                     "maintenance": jobs.get(v.pk, 0), "idle": "Yes" if not count.get(v.pk) else "No"})
    rows.sort(key=lambda r: Decimal(r["utilisation"]), reverse=True)
    return result([("vehicle", "Vehicle", "text"), ("category", "Category", "text"), ("branch", "Branch", "text"),
                   ("status", "Current status", "text"), ("rentals", "Rentals", "number"), ("days", "Days booked", "number"),
                   ("utilisation", "Utilisation %", "percent"), ("distance", "Distance driven (km)", "number"),
                   ("per_rental", "Km per return", "number"), ("maintenance", "Maintenance jobs", "number"),
                   ("idle", "Idle", "text")], rows,
                  {"rentals": sum(r["rentals"] for r in rows), "distance": sum(r["distance"] for r in rows),
                   "idle": sum(r["idle"] == "Yes" for r in rows)},
                  "Distance is the odometer difference between handover and return, for vehicles returned in the period.")


def share_out(pool: Decimal, weights: dict) -> dict:
    """Split `pool` in proportion to `weights`, to the cent, so the shares add up to exactly the pool."""
    total = sum(weights.values(), ZERO)
    if not total or not pool:
        return {k: ZERO for k in weights}
    cents = int(pool / CENT)
    exact = {k: cents * w / total for k, w in weights.items()}
    shares = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: (exact[k] - shares[k], str(k)), reverse=True)[:cents - sum(shares.values())]:
        shares[k] += 1
    return {k: v * CENT for k, v in shares.items()}


def vehicle_profitability(s: Scope):
    rows = maintenance.profitability(s.tenant, start=s.start, end=s.end, branch_id=s.branch_id)
    columns = [("vehicle_name", "Vehicle", "text"), ("rental_income", "Rental income", "money"),
               ("deposit_recoveries", "Deposit recoveries", "money"), ("expenses", "Vehicle expenses", "money"),
               ("profit", "Direct profit" if s.allocate != "none" else "Profit", "money")]
    keys = ["rental_income", "deposit_recoveries", "expenses", "profit"]
    if s.allocate == "none":
        return result(columns, rows, total_of(rows, *keys), "Salaries and general overheads are not shared out.")

    general = s.expenses().filter(vehicle__isnull=True).aggregate(t=Sum("amount"))["t"] or ZERO
    salaries = (s.payroll().aggregate(t=Sum("gross"))["t"] or ZERO) if s.include_payroll else ZERO
    pool = general + salaries

    frm, to = s.window
    booked: dict = defaultdict(float)
    for vehicle_id, start, end in s.reservations().filter(status__in=metrics.RENTED_STATES, start_at__lt=to,
                                                          end_at__gt=frm).values_list("vehicle_id", "start_at", "end_at"):
        booked[str(vehicle_id)] += (min(end, to) - max(start, frm)).total_seconds() / 86400
    inactive = {str(pk) for pk in s.vehicles().filter(status=Vehicle.Status.INACTIVE).values_list("pk", flat=True)}
    # A retired vehicle only carries overheads if it did something in the period.
    taking_part = [r["vehicle"] for r in rows if r["vehicle"] not in inactive or booked.get(r["vehicle"])
                   or any(Decimal(r[k]) for k in keys)]
    method = s.allocate
    weights = {v: Decimal(str(round(booked.get(v, 0), 4))) for v in taking_part}
    if method == "days" and not any(weights.values()):
        method = "equal"
    if method == "equal":
        weights = {v: Decimal(1) for v in taking_part}
    shares = share_out(pool, weights)
    for r in rows:
        share = shares.get(r["vehicle"], ZERO)
        r["overheads"] = m(share)
        r["net_profit"] = m(Decimal(r["profit"]) - share)
    rows.sort(key=lambda r: Decimal(r["net_profit"]), reverse=True)
    columns += [("overheads", "Share of overheads", "money"), ("net_profit", "Profit after overheads", "money")]
    how = "in proportion to days booked" if method == "days" else "equally between vehicles"
    what = "General expenses and salaries" if s.include_payroll else "General expenses (salaries are hidden at your access level)"
    note = f"{what} of {m(pool)} are shared {how}."
    if s.branch_id:
        note += " Only this branch's costs are included; company-wide costs are not."
    return result(columns, rows, total_of(rows, *keys, "overheads", "net_profit"), note)


# ------------------------------------------------------------------ people
def staff_performance(s: Scope):
    frm, to = s.window
    people = User.objects.filter(tenant=s.tenant).exclude(role=Role.CUSTOMER).select_related("branch")
    if s.branch_id:
        people = people.filter(branch_id=s.branch_id)

    def counts(qs, field):
        return dict(qs.values_list(field).annotate(n=Count("id")))

    booked = counts(s.reservations().filter(created_at__gte=frm, created_at__lt=to), "created_by")
    recorded = {r["recorded_by"]: r for r in s.payments().values("recorded_by").annotate(n=Count("id"), total=Sum("amount"))}
    handovers = counts(VehicleHandover.objects.filter(tenant=s.tenant, created_at__gte=frm, created_at__lt=to), "performed_by")
    returns = counts(VehicleReturn.objects.filter(tenant=s.tenant, created_at__gte=frm, created_at__lt=to), "performed_by")
    rows = [{"name": p.full_name, "role": p.get_role_display(), "branch": p.branch.name if p.branch else "All",
             "reservations": booked.get(p.pk, 0), "payments": recorded.get(p.pk, {}).get("n", 0),
             "collected": m(recorded.get(p.pk, {}).get("total")), "handovers": handovers.get(p.pk, 0),
             "returns": returns.get(p.pk, 0)} for p in people.order_by("full_name")]
    return result([("name", "Name", "text"), ("role", "Role", "text"), ("branch", "Branch", "text"),
                   ("reservations", "Reservations created", "number"), ("payments", "Payments recorded", "number"),
                   ("collected", "Amount collected", "money"), ("handovers", "Handovers", "number"),
                   ("returns", "Returns", "number")], rows, total_of(rows, "collected"))


def payroll_report(s: Scope):
    rows = [{"employee": i.employee.full_name, "payslip": i.payslip_number, "paid": s.local(i.paid_at).isoformat(),
             "gross": m(i.gross), "taxes": m(i.taxes), "deductions": m(i.deductions), "net": m(i.net)}
            for i in s.payroll().select_related("employee").order_by("paid_at")]
    return result([("employee", "Employee", "text"), ("payslip", "Payslip", "text"), ("paid", "Paid on", "text"),
                   ("gross", "Gross", "money"), ("taxes", "Taxes", "money"), ("deductions", "Deductions", "money"),
                   ("net", "Net", "money")], rows, total_of(rows, "gross", "taxes", "deductions", "net"))


# ------------------------------------------------------------------ money owed and held
def outstanding_balances(s: Scope):
    qs = (s.reservations().filter(status__in=metrics.OPEN_FOR_BALANCE)
          .annotate(due=F("total_amount") + F("extra_charges") - F("amount_paid")).filter(due__gt=0)
          .select_related("customer", "vehicle", "pickup_branch").order_by("start_at"))
    rows = [{"reference": r.reference, "customer": r.customer.full_name, "phone": r.customer.phone,
             "vehicle": r.vehicle.name, "branch": r.pickup_branch.name, "status": r.get_status_display(),
             "total": m(r.total_amount + r.extra_charges), "paid": m(r.amount_paid), "due": m(r.due)} for r in qs]
    return result([("reference", "Reservation", "text"), ("customer", "Customer", "text"), ("phone", "Phone", "text"),
                   ("vehicle", "Vehicle", "text"), ("branch", "Branch", "text"), ("status", "Status", "text"),
                   ("total", "Charges", "money"), ("paid", "Paid", "money"), ("due", "Outstanding", "money")],
                  rows, total_of(rows, "total", "paid", "due"), "Current balances; the date filter does not apply.")


def deposits_held(s: Scope):
    data: dict = OrderedDict()
    sign = {"collected": 1, "reversal": 1, "deduction": -1, "refund": -1}
    for e in s.deposit_entries(period=False).select_related("reservation__customer").order_by("created_at"):
        row = data.setdefault(e.reservation_id, {"reference": e.reservation.reference,
                                                 "customer": e.reservation.customer.full_name,
                                                 "collected": ZERO, "deducted": ZERO, "refunded": ZERO, "held": ZERO})
        row["held"] += sign[e.entry_type] * e.amount
        row["collected"] += e.amount if e.entry_type == "collected" else ZERO
        row["deducted"] += e.amount if e.entry_type == "deduction" else -e.amount if e.entry_type == "reversal" else ZERO
        row["refunded"] += e.amount if e.entry_type == "refund" else ZERO
    rows = [{**v, "collected": m(v["collected"]), "deducted": m(v["deducted"]), "refunded": m(v["refunded"]),
             "held": m(v["held"])} for v in data.values() if v["held"] != 0]
    return result([("reference", "Reservation", "text"), ("customer", "Customer", "text"), ("collected", "Collected", "money"),
                   ("deducted", "Deducted", "money"), ("refunded", "Refunded", "money"), ("held", "Still held", "money")],
                  rows, total_of(rows, "collected", "deducted", "refunded", "held"),
                  "Deposits are money owed back to customers, not revenue. Current position.")


def refunds_report(s: Scope):
    rows = [{"date": s.local(r.updated_at).isoformat(), "payment": r.payment.reference, "type": r.get_kind_display(),
             "reason": r.reason, "reference": r.external_reference, "amount": m(r.amount)}
            for r in s.refunds().select_related("payment").order_by("updated_at")]
    return result([("date", "Date", "text"), ("payment", "Payment", "text"), ("type", "Type", "text"),
                   ("reason", "Reason", "text"), ("reference", "Payout reference", "text"), ("amount", "Amount", "money")],
                  rows, total_of(rows, "amount"))


def financial_summary(s: Scope):
    collections = s.payments().aggregate(t=Sum("amount"))["t"] or ZERO
    revenue = Decimal(revenue_by_period(s)["totals"]["revenue"])
    refunds = s.refunds().aggregate(t=Sum("amount"))["t"] or ZERO
    deposit_refunds = s.deposit_entries().filter(entry_type="refund").aggregate(t=Sum("amount"))["t"] or ZERO
    expenses = s.expenses().aggregate(t=Sum("amount"))["t"] or ZERO
    salaries = (s.payroll().aggregate(t=Sum("gross"))["t"] or ZERO) if s.include_payroll else None
    held = metrics._deposits_held(s.deposit_entries(period=False))
    owed = metrics._outstanding(s.reservations())
    lines = [("Total collections (includes deposits)", collections), ("Revenue", revenue), ("All refunds paid", refunds),
             ("of which deposit refunds", deposit_refunds), ("Operating expenses", expenses)]
    if salaries is not None:
        lines.append(("Payroll", salaries))
    lines += [("Profit (revenue less expenses and payroll)", revenue - expenses - (salaries or ZERO)),
              ("Outstanding balances (now)", owed), ("Deposits held (now)", held)]
    return result([("item", "Item", "text"), ("amount", "Amount", "money")], [{"item": a, "amount": m(b)} for a, b in lines],
                  note="" if salaries is not None else "Payroll is excluded for your access level, so profit is before salaries.")


# key -> (title, section, function, has period grouping)
REPORTS = {
    "financial-summary": ("Financial summary", "Financial", financial_summary, False),
    "revenue-by-period": ("Revenue over time", "Revenue", revenue_by_period, True),
    "revenue-by-vehicle": ("Revenue by vehicle", "Revenue", revenue_by_vehicle, False),
    "revenue-by-category": ("Revenue by category", "Revenue", revenue_by_category, False),
    "revenue-by-branch": ("Revenue by branch", "Revenue", revenue_by_branch, False),
    "collections-by-method": ("Collections by payment method", "Revenue", collections_by_method, False),
    "outstanding-balances": ("Outstanding balances", "Financial", outstanding_balances, False),
    "refunds": ("Refunds", "Financial", refunds_report, False),
    "deposits-held": ("Deposits held", "Financial", deposits_held, False),
    "expenses-by-category": ("Expenses by category", "Expenses", expenses_by_category, False),
    "expenses-by-branch": ("Expenses by branch", "Expenses", expenses_by_branch, False),
    "reservations": ("Reservations and conversion", "Reservations", reservations_by_period, True),
    "fleet-utilisation": ("Fleet utilisation and idle vehicles", "Fleet", fleet_utilisation, False),
    "vehicle-profitability": ("Vehicle profitability", "Fleet", vehicle_profitability, False),
    "staff-performance": ("Staff performance", "Staff", staff_performance, False),
    "payroll": ("Payroll payments", "Staff", payroll_report, False),
}
