"""Payroll calculation and workflow: draft -> approved -> paid. Money is Decimal throughout.

An employee can never be paid twice for the same period: creating a run excludes anyone already in a
non-cancelled run of the same frequency whose period overlaps (rows are locked while checking).
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.payments.models import Counter, Payment
from apps.tenants.models import Tenant

from .models import PayrollItem, PayrollRun, SalaryComponent, SalaryStructure

CENT = Decimal("0.01")
B = SalaryStructure.Basis
K = SalaryComponent.Kind
PAYMENT_METHODS = ("bank_transfer", "mobile_money", "cash", "cheque")


class PayrollError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def structure_for(employee, on: date) -> SalaryStructure | None:
    return SalaryStructure.objects.filter(employee=employee, effective_from__lte=on).order_by("-effective_from").first()


def commission_base(employee, start: date, end: date) -> Decimal:
    """Rental money collected on bookings this employee created, paid inside the period."""
    total = Payment.objects.filter(tenant=employee.tenant, status="succeeded", reservation__created_by=employee,
                                   paid_at__date__range=(start, end)).aggregate(s=Sum("rental_part"))["s"]
    return money(total)


def totals(basic: Decimal, lines: list) -> dict:
    def s(*kinds):
        return sum((Decimal(x["amount"]) for x in lines if x["kind"] in kinds), Decimal("0"))

    earnings = s(K.ALLOWANCE, K.BONUS, K.OVERTIME, "commission")
    deductions, taxes = s(K.DEDUCTION), s(K.TAX)
    gross = basic + earnings
    return {"basic": money(basic), "earnings": money(earnings), "deductions": money(deductions), "taxes": money(taxes),
            "gross": money(gross), "net": money(gross - deductions - taxes)}


def calculate(structure: SalaryStructure, employee, start: date, end: date, days_worked: int | None) -> dict:
    days = (end - start).days + 1
    if structure.basis == B.DAILY:
        worked = days_worked if days_worked is not None else 0
        basic = money(structure.base_amount * worked)
    elif structure.basis == B.WEEKLY:
        basic = money(structure.base_amount * Decimal(days) / 7)
    else:  # monthly salary, or the retainer of a commission structure
        basic = money(structure.base_amount)
    lines = []
    for c in structure.components.all():
        amount = money(basic * c.value / 100) if c.calculation == SalaryComponent.Calculation.PERCENT else money(c.value)
        lines.append({"kind": c.kind, "name": c.name, "amount": str(amount), "adjustment": False})
    if structure.basis == B.COMMISSION:
        base = commission_base(employee, start, end)
        lines.append({"kind": "commission", "name": f"Commission {structure.commission_percent}% of {base}",
                      "amount": str(money(base * structure.commission_percent / 100)), "adjustment": False})
    return {"lines": lines, **totals(basic, lines)}


def _validate_period(frequency: str, start: date, end: date) -> None:
    if end < start:
        raise PayrollError("The period ends before it starts.")
    days = (end - start).days + 1
    if frequency in (B.MONTHLY, B.COMMISSION) and not 28 <= days <= 31:
        raise PayrollError("A monthly period must cover 28 to 31 days.")
    if frequency == B.WEEKLY and days != 7:
        raise PayrollError("A weekly period must cover exactly 7 days.")
    if frequency == B.DAILY and days > 31:
        raise PayrollError("A daily-wage period cannot exceed 31 days.")


def eligible_employees(tenant, branch=None):
    qs = User.objects.filter(tenant=tenant, is_active=True).exclude(role__in=[Role.CUSTOMER, Role.PLATFORM_ADMIN])
    return qs.filter(branch=branch) if branch else qs


@transaction.atomic
def create_run(*, request, actor, frequency, start: date, end: date, branch=None, employee_ids=None,
               days_worked: dict | None = None) -> tuple[PayrollRun, list[str]]:
    _validate_period(frequency, start, end)
    Tenant.objects.select_for_update().get(pk=actor.tenant_id)  # one payroll build at a time per company
    people = eligible_employees(actor.tenant, branch)
    if employee_ids:
        people = people.filter(pk__in=employee_ids)
        if people.count() != len(set(employee_ids)):
            raise PayrollError("Some selected employees are not available to you.")
    already = set(PayrollItem.objects.filter(
        tenant=actor.tenant, run__frequency=frequency, run__period_start__lte=end, run__period_end__gte=start
    ).exclude(run__status=PayrollRun.Status.CANCELLED).values_list("employee_id", flat=True))

    settings = getattr(actor.tenant, "settings", None)
    currency = settings.currency if settings else "SLE"
    run = PayrollRun.objects.create(tenant=actor.tenant, frequency=frequency, period_start=start, period_end=end,
                                    branch=branch, created_by=actor)
    skipped, count = [], 0
    for person in people.order_by("full_name"):
        structure = structure_for(person, end)
        if person.pk in already:
            skipped.append(f"{person.full_name}: already in a payroll for this period")
        elif structure is None or structure.basis != frequency:
            if employee_ids:
                skipped.append(f"{person.full_name}: no {frequency} salary structure for this period")
        else:
            worked = (days_worked or {}).get(str(person.pk))
            if frequency == B.DAILY and (worked is None or not 0 <= worked <= (end - start).days + 1):
                skipped.append(f"{person.full_name}: enter the days worked")
                continue
            result = calculate(structure, person, start, end, worked)
            PayrollItem.objects.create(tenant=actor.tenant, run=run, employee=person, currency=currency,
                                       days_worked=worked, **result)
            count += 1
    if count == 0:
        raise PayrollError("No one to pay. " + " ".join(skipped) if skipped
                           else f"No employee has a {frequency} salary structure for this period.")
    audit.record("payroll.created", request=request, user=actor, tenant=actor.tenant, resource=run,
                 metadata={"employees": count, "period": f"{start}..{end}"})
    return run, skipped


def _locked_run(run) -> PayrollRun:
    return PayrollRun.objects.select_for_update().get(pk=run.pk)


@transaction.atomic
def adjust_item(*, request, actor, item: PayrollItem, kind: str, name: str, amount: Decimal) -> PayrollItem:
    """One-off bonus, overtime, allowance or deduction on a draft payroll."""
    run = _locked_run(item.run)
    if run.status != PayrollRun.Status.DRAFT:
        raise PayrollError("Only a draft payroll can be adjusted.")
    if item.employee_id == actor.pk and actor.role != Role.COMPANY_ADMIN:
        raise PayrollError("You cannot adjust your own pay.")
    if kind not in K.values or not name.strip() or amount <= 0:
        raise PayrollError("Give a type, a name and a positive amount.")
    item.lines = [*item.lines, {"kind": kind, "name": name.strip()[:60], "amount": str(money(amount)),
                                "adjustment": True}]
    for key, value in totals(item.basic, item.lines).items():
        setattr(item, key, value)
    if item.net < 0:
        raise PayrollError("Deductions cannot exceed the pay.")
    item.save()
    audit.record("payroll.adjusted", request=request, user=actor, tenant=run.tenant, resource=item,
                 metadata={"kind": kind, "amount": str(amount)})
    return item


@transaction.atomic
def approve(*, request, actor, run: PayrollRun) -> PayrollRun:
    run = _locked_run(run)
    if run.status != PayrollRun.Status.DRAFT:
        raise PayrollError("This payroll is not a draft.")
    if actor.role != Role.COMPANY_ADMIN and run.items.filter(employee=actor).exists():
        raise PayrollError("A payroll that includes you must be approved by the company administrator.")
    if run.items.filter(net__lt=0).exists():
        raise PayrollError("A payslip has a negative net amount.")
    run.status, run.approved_by, run.approved_at = PayrollRun.Status.APPROVED, actor, timezone.now()
    run.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    audit.record("payroll.approved", request=request, user=actor, tenant=run.tenant, resource=run)
    return run


@transaction.atomic
def cancel(*, request, actor, run: PayrollRun) -> PayrollRun:
    run = _locked_run(run)
    if run.status == PayrollRun.Status.CANCELLED or run.items.filter(paid_at__isnull=False).exists():
        raise PayrollError("A payroll with payments made cannot be cancelled.")
    run.status = PayrollRun.Status.CANCELLED
    run.save(update_fields=["status", "updated_at"])
    audit.record("payroll.cancelled", request=request, user=actor, tenant=run.tenant, resource=run)
    return run


def pay_item(*, request, actor, item: PayrollItem, method: str, reference: str) -> tuple[PayrollItem, bool]:
    """Record that the salary was paid. Idempotent: paying a paid item changes nothing."""
    if method not in PAYMENT_METHODS:
        raise PayrollError(f"Payment method must be one of: {', '.join(PAYMENT_METHODS)}.")
    with transaction.atomic():
        run = _locked_run(item.run)
        item = PayrollItem.objects.select_for_update().select_related("employee", "tenant").get(pk=item.pk)
        if item.paid_at:
            return item, False
        if run.status != PayrollRun.Status.APPROVED:
            raise PayrollError("Approve the payroll before recording payments.")
        counter, _ = Counter.objects.select_for_update().get_or_create(tenant=run.tenant, name="payslip")
        counter.value += 1
        counter.save(update_fields=["value"])
        item.paid_at, item.paid_by = timezone.now(), actor
        item.payment_method, item.payment_reference = method, reference.strip()[:80]
        item.payslip_number = f"PS-{timezone.now():%Y}-{counter.value:06d}"
        item.save()
        if not run.items.filter(paid_at__isnull=True).exists():
            run.status = PayrollRun.Status.PAID
            run.save(update_fields=["status", "updated_at"])
        audit.record("payroll.paid", request=request, user=actor, tenant=run.tenant, resource=item,
                     metadata={"method": method, "payslip": item.payslip_number})
    send_templated(  # amounts stay in the app; email only announces the payslip
        to=item.employee.email, tenant=item.tenant, subject="Your payslip is ready", heading="Salary paid",
        paragraphs=[f"Payslip {item.payslip_number} for {run.period_start} to {run.period_end} is available.",
                    "Sign in and open My salary to view or download it."], dedupe_key=f"payslip:{item.pk}")
    return item, True


def paid_total(tenant, start: date, end: date, branch_id=None) -> Decimal:
    qs = PayrollItem.objects.filter(tenant=tenant, paid_at__date__range=(start, end))
    if branch_id:
        qs = qs.filter(employee__branch_id=branch_id)
    return money(qs.aggregate(s=Sum("gross"))["s"])
