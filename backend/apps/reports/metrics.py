"""Dashboard figures. Every query starts from the caller's company; branch-restricted callers are pinned to
their branch; cashier figures cover only that cashier. Money is Decimal; deposits are never revenue."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, F, Q, Sum

from apps.accounts.models import Role, User
from apps.accounts.rbac import has_perm
from apps.fleet.models import Vehicle
from apps.fleet.services import tenant_zone
from apps.maintenance import services as maintenance
from apps.maintenance.models import Expense
from apps.payroll import services as payroll
from apps.payments.models import Payment, Receipt, Refund
from apps.rentals.models import DepositEntry
from apps.reservations.models import Reservation

R = Reservation.Status
CENT = Decimal("0.01")
RENTED_STATES = [R.CONFIRMED, R.AWAITING_COLLECTION, R.COLLECTED, R.ACTIVE, R.RETURN_PENDING, R.RETURNED,
                 R.INSPECTION_COMPLETED, R.COMPLETED]
UPCOMING = [R.CONFIRMED, R.AWAITING_COLLECTION]
OPEN_FOR_BALANCE = [R.CONFIRMED, R.AWAITING_COLLECTION, R.COLLECTED, R.ACTIVE, R.RETURN_PENDING, R.RETURNED,
                    R.INSPECTION_COMPLETED, R.COMPLETED]


def money(value) -> str:
    return str(Decimal(value or 0).quantize(CENT))


def _sum(qs, field) -> Decimal:
    return qs.aggregate(s=Sum(field))["s"] or Decimal("0")


def window(tenant, start: date, end: date) -> tuple[datetime, datetime]:
    """Company-local calendar days -> aware [from, to) datetimes."""
    zone = tenant_zone(tenant)
    return (datetime.combine(start, time.min, zone), datetime.combine(end + timedelta(days=1), time.min, zone))


def _outstanding(reservations) -> Decimal:
    owed = reservations.filter(status__in=OPEN_FOR_BALANCE).annotate(
        due=F("total_amount") + F("extra_charges") - F("amount_paid")).filter(due__gt=0)
    return _sum(owed, "due")


def _deposits_held(entries) -> Decimal:
    def s(kind):
        return _sum(entries.filter(entry_type=kind), "amount")

    return s("collected") - s("deduction") + s("reversal") - s("refund")


def _recoveries(entries, frm, to) -> Decimal:
    """Deposit money kept for charges or damage in the window: income, unlike the deposit itself."""
    within = entries.filter(created_at__gte=frm, created_at__lt=to)
    return _sum(within.filter(entry_type="deduction"), "amount") - _sum(within.filter(entry_type="reversal"), "amount")


def _payroll_cost(user, start, end, branch_id) -> Decimal | None:
    """Salary totals are confidential: None (not zero) for anyone who may not see them."""
    if user.role not in (Role.COMPANY_ADMIN, Role.ACCOUNTANT) and not has_perm(user, "payroll.manage"):
        return None
    return payroll.paid_total(user.tenant, start, end, branch_id)


def utilisation(vehicles, reservations, frm: datetime, to: datetime) -> Decimal:
    """Share of available vehicle-time in the window that was booked or rented, in percent."""
    fleet_seconds = (to - frm).total_seconds() * vehicles.count()
    if fleet_seconds <= 0:
        return Decimal("0")
    used = 0.0
    for start, end in reservations.filter(status__in=RENTED_STATES, start_at__lt=to, end_at__gt=frm
                                          ).values_list("start_at", "end_at"):
        used += (min(end, to) - max(start, frm)).total_seconds()
    return Decimal(str(min(100.0, used * 100 / fleet_seconds))).quantize(Decimal("0.1"))


def cashier_dashboard(user, today: date) -> dict:
    from apps.payments import shifts

    frm, to = window(user.tenant, today, today)
    mine = Payment.objects.filter(tenant=user.tenant, recorded_by=user)
    todays = mine.filter(created_at__gte=frm, created_at__lt=to)
    ok = todays.filter(status="succeeded")
    created = Reservation.objects.filter(tenant=user.tenant, created_by=user)
    created_today = created.filter(created_at__gte=frm, created_at__lt=to)
    shift = shifts.open_shift_of(user)
    recent = mine.select_related("reservation").order_by("-created_at")[:10]
    return {
        "kind": "cashier", "date": today.isoformat(),
        "transactions_today": todays.count(),
        "cash_collected_today": money(_sum(ok.filter(method="cash"), "amount")),
        "mobile_money_today": money(_sum(ok.filter(method__in=["monime", "mobile_money_office"]), "amount")),
        "total_processed_today": money(_sum(ok, "amount")),
        "successful": ok.count(), "pending": todays.filter(status__in=["pending", "processing"]).count(),
        "failed": todays.filter(status="failed").count(),
        "reservations_created_today": created_today.count(),
        "walk_in_customers_today": created_today.filter(source="walk_in").values("customer").distinct().count(),
        "receipts_today": Receipt.objects.filter(payment__in=todays).count(),
        "outstanding_on_my_bookings": money(_outstanding(created)),
        "recent": [{"reference": p.reference, "reservation": p.reservation.reference, "amount": money(p.amount),
                    "method": p.method, "status": p.status, "at": p.created_at} for p in recent],
        "shift": ({"id": str(shift.pk), "opened_at": shift.opened_at, **shifts.summary(shift)} if shift else None),
    }


def operations_dashboard(user, *, start: date, end: date, branch_id=None, vehicle_id=None, status=None,
                         method=None, employee_id=None, today: date) -> dict:
    """Company admins see everything (optionally one branch); branch managers only their branch."""
    tenant = user.tenant
    if user.is_branch_restricted:
        branch_id = user.branch_id or "00000000-0000-0000-0000-000000000000"
    frm, to = window(tenant, start, end)
    today_from, today_to = window(tenant, today, today)

    vehicles = Vehicle.objects.for_tenant(tenant)
    res = Reservation.objects.for_tenant(tenant)
    pays = Payment.objects.filter(tenant=tenant)
    expenses = Expense.objects.filter(tenant=tenant, voided_at__isnull=True, expense_date__range=(start, end))
    entries = DepositEntry.objects.filter(tenant=tenant)
    refunds = Refund.objects.filter(tenant=tenant, status="processed", updated_at__gte=frm, updated_at__lt=to)
    if branch_id:
        vehicles = vehicles.filter(branch_id=branch_id)
        res = res.filter(pickup_branch_id=branch_id)
        pays = pays.filter(branch_id=branch_id)
        expenses = expenses.filter(branch_id=branch_id)
        entries = entries.filter(reservation__pickup_branch_id=branch_id)
        refunds = refunds.filter(payment__branch_id=branch_id)
    if vehicle_id:
        vehicles, res = vehicles.filter(pk=vehicle_id), res.filter(vehicle_id=vehicle_id)
        pays, entries = pays.filter(reservation__vehicle_id=vehicle_id), entries.filter(reservation__vehicle_id=vehicle_id)
        expenses = expenses.filter(vehicle_id=vehicle_id)
        refunds = refunds.filter(payment__reservation__vehicle_id=vehicle_id)
    if status:
        res = res.filter(status=status)
    if method:
        pays = pays.filter(method=method)
    if employee_id:
        pays, res = pays.filter(recorded_by_id=employee_id), res.filter(created_by_id=employee_id)

    period_pays = pays.filter(status="succeeded", paid_at__gte=frm, paid_at__lt=to)
    period_res = res.filter(created_at__gte=frm, created_at__lt=to)
    rental_refunds = _sum(refunds, "rental_portion")
    recovered = _recoveries(entries, frm, to)
    revenue = _sum(period_pays, "rental_part") - rental_refunds + recovered
    salaries = _payroll_cost(user, start, end, branch_id)
    spend = _sum(expenses, "amount") + (salaries or Decimal("0"))

    by_status = dict(vehicles.values_list("status").annotate(n=Count("id")))
    customers = User.objects.filter(tenant=tenant, role=Role.CUSTOMER)
    if branch_id:  # customers are company-wide; a branch view counts those who booked at the branch
        customers = customers.filter(reservations__pickup_branch_id=branch_id).distinct()

    branches = []
    from apps.branches.models import Branch

    branch_qs = Branch.objects.for_tenant(tenant)
    if branch_id:
        branch_qs = branch_qs.filter(pk=branch_id)
    # One grouped query per figure, however many branches there are.
    def by(qs, key, total):
        return {row[key]: row["total"] or 0 for row in qs.values(key).annotate(total=total).order_by()}

    in_period = entries.model.objects.filter(tenant=tenant, created_at__gte=frm, created_at__lt=to)
    branch_income = by(Payment.objects.filter(tenant=tenant, status="succeeded", paid_at__gte=frm, paid_at__lt=to),
                       "branch", Sum("rental_part"))
    deducted = by(in_period.filter(entry_type="deduction"), "reservation__pickup_branch", Sum("amount"))
    given_back = by(in_period.filter(entry_type="reversal"), "reservation__pickup_branch", Sum("amount"))
    branch_cost = by(Expense.objects.filter(tenant=tenant, voided_at__isnull=True, expense_date__range=(start, end)),
                     "branch", Sum("amount"))
    branch_count = by(Reservation.objects.for_tenant(tenant).filter(created_at__gte=frm, created_at__lt=to),
                      "pickup_branch", Count("id"))
    for b in branch_qs:
        income = (Decimal(branch_income.get(b.pk, 0)) + Decimal(deducted.get(b.pk, 0))
                  - Decimal(given_back.get(b.pk, 0)))
        cost = Decimal(branch_cost.get(b.pk, 0))
        branches.append({"branch": b.name, "reservations": branch_count.get(b.pk, 0), "revenue": money(income),
                         "expenses": money(cost), "net": money(income - cost)})

    staff = []
    for row in (period_res.exclude(created_by=None).values("created_by__full_name", "created_by__role")
                .annotate(n=Count("id")).order_by("-n")[:20]):
        staff.append({"name": row["created_by__full_name"], "role": row["created_by__role"], "reservations": row["n"]})
    cashiers = [{"name": r["recorded_by__full_name"], "payments": r["n"], "amount": money(r["total"])}
                for r in period_pays.filter(recorded_by__role=Role.CASHIER).values("recorded_by__full_name")
                .annotate(n=Count("id"), total=Sum("amount")).order_by("-total")[:20]]

    profit = maintenance.profitability(tenant, start=start, end=end, branch_id=branch_id)
    return {
        "kind": "operations", "from": start.isoformat(), "to": end.isoformat(), "currency": maintenance.currency_of(tenant),
        "vehicles": {"total": vehicles.count(), "available": by_status.get("available", 0),
                     "rented": by_status.get("rented", 0), "maintenance": by_status.get("maintenance", 0),
                     "unavailable": sum(v for k, v in by_status.items() if k != "available"),
                     "reserved": res.filter(status__in=UPCOMING).values("vehicle").distinct().count()},
        "customers": {"total": customers.count(),
                      "new": customers.filter(created_at__gte=frm, created_at__lt=to).count()},
        "reservations": {
            "total": period_res.count(), "today": res.filter(start_at__gte=today_from, start_at__lt=today_to).count(),
            "upcoming": res.filter(status__in=UPCOMING, start_at__gte=today_from).count(),
            "active": res.filter(status__in=[R.ACTIVE, R.RETURN_PENDING]).count(),
            "completed": period_res.filter(status=R.COMPLETED).count(),
            "cancelled": period_res.filter(status__in=[R.CANCELLED, R.REFUNDED]).count()},
        "money": {
            "revenue": money(revenue), "expenses": money(spend), "net_operating": money(revenue - spend),
            "deposit_recoveries": money(recovered),
            "payroll": None if salaries is None else money(salaries),
            "maintenance_expenses": money(_sum(expenses.filter(category__in=["maintenance", "repairs", "spare_parts"]), "amount")),
            "outstanding": money(_outstanding(res)), "deposits_held": money(_deposits_held(entries)),
            "cash_collected": money(_sum(period_pays.filter(method="cash"), "amount")),
            "mobile_money_collected": money(_sum(period_pays.filter(method__in=["monime", "mobile_money_office"]), "amount"))},
        "utilisation_percent": str(utilisation(vehicles, res, frm, to)),
        "branches": branches, "staff": staff, "cashiers": cashiers, "vehicle_profitability": profit[:10],
        "staff_total": User.objects.filter(tenant=tenant, is_active=True).exclude(role=Role.CUSTOMER)
        .filter(Q(branch_id=branch_id) if branch_id else Q()).count(),
        "branch_total": branch_qs.count(),
    }


def finance_dashboard(user, *, start: date, end: date, branch_id=None) -> dict:
    tenant = user.tenant
    if user.is_branch_restricted:
        branch_id = user.branch_id or "00000000-0000-0000-0000-000000000000"
    frm, to = window(tenant, start, end)
    pays = Payment.objects.filter(tenant=tenant, status="succeeded", paid_at__gte=frm, paid_at__lt=to)
    refunds = Refund.objects.filter(tenant=tenant, status="processed", updated_at__gte=frm, updated_at__lt=to)
    expenses = Expense.objects.filter(tenant=tenant, voided_at__isnull=True, expense_date__range=(start, end))
    res = Reservation.objects.for_tenant(tenant)
    entries = DepositEntry.objects.filter(tenant=tenant)
    if branch_id:
        pays, refunds = pays.filter(branch_id=branch_id), refunds.filter(payment__branch_id=branch_id)
        expenses, res = expenses.filter(branch_id=branch_id), res.filter(pickup_branch_id=branch_id)
        entries = entries.filter(reservation__pickup_branch_id=branch_id)
    recovered = _recoveries(entries, frm, to)
    revenue = _sum(pays, "rental_part") - _sum(refunds, "rental_portion") + recovered
    salaries = _payroll_cost(user, start, end, branch_id)
    spend = _sum(expenses, "amount") + (salaries or Decimal("0"))
    return {
        "kind": "finance", "from": start.isoformat(), "to": end.isoformat(), "currency": maintenance.currency_of(tenant),
        "total_collections": money(_sum(pays, "amount")),
        "collections_by_method": [{"method": r["method"], "amount": money(r["total"]), "count": r["n"]}
                                  for r in pays.values("method").annotate(total=Sum("amount"), n=Count("id"))],
        "rental_revenue": money(revenue), "deposit_recoveries": money(recovered), "refunds": money(_sum(refunds, "amount")),
        "deposit_refunds": money(_sum(refunds.filter(kind="deposit"), "amount")),
        "deposits_held": money(_deposits_held(entries)), "outstanding": money(_outstanding(res)),
        "operating_expenses": money(spend), "payroll": None if salaries is None else money(salaries),
        "expenses_by_category": [{"category": r["category"], "amount": money(r["total"])}
                                 for r in expenses.values("category").annotate(total=Sum("amount"))],
        "net_operating": money(revenue - spend),
    }
