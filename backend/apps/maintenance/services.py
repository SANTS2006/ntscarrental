"""Maintenance workflow, expense recording, expiry/service reminders and vehicle profitability."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.accounts.roles import as_each, holding, holds
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle, VehicleBlock
from apps.payments.models import Payment, Refund
from apps.rentals.models import DamageRecord, DepositEntry
from apps.tenants.models import Tenant

from .models import DEFAULT_TYPES, Expense, FleetDocument, MaintenanceRecord, MaintenanceType

S = MaintenanceRecord.Status
SERVICE_KM_WARNING = 500


class MaintenanceError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def seed_default_types(tenant) -> None:
    for name in DEFAULT_TYPES:
        MaintenanceType.objects.get_or_create(tenant=tenant, name__iexact=name, defaults={"name": name})


def currency_of(tenant) -> str:
    settings = getattr(tenant, "settings", None)
    return settings.currency if settings else "SLE"


@transaction.atomic
def schedule(*, request, actor, vehicle: Vehicle, data: dict) -> MaintenanceRecord:
    """Create a job and block the vehicle for its window (fails if the vehicle is booked then)."""
    start, end = data["start_at"], data["end_at"]
    try:
        block = fleet.create_block(tenant=vehicle.tenant, vehicle_id=vehicle.pk, start=start, end=end,
                                   kind=VehicleBlock.Kind.MAINTENANCE, created_by=actor,
                                   note=data["description"][:300])
    except fleet.PeriodError as exc:
        raise MaintenanceError(str(exc))
    record = MaintenanceRecord.objects.create(tenant=vehicle.tenant, vehicle=vehicle, branch=vehicle.branch,
                                              block=block, **data)
    VehicleBlock.objects.filter(pk=block.pk).update(reference_id=record.pk)
    audit.record("maintenance.scheduled", request=request, user=actor, tenant=vehicle.tenant, branch=vehicle.branch,
                 resource=record)
    return record


def _lock(record: MaintenanceRecord) -> tuple[MaintenanceRecord, Vehicle]:
    record = MaintenanceRecord.objects.select_for_update().get(pk=record.pk)
    vehicle = Vehicle.objects.select_for_update().get(pk=record.vehicle_id)
    return record, vehicle


@transaction.atomic
def start(*, request, actor, record) -> MaintenanceRecord:
    record, vehicle = _lock(record)
    if record.status != S.SCHEDULED:
        raise MaintenanceError("Only scheduled jobs can be started.")
    if vehicle.status == Vehicle.Status.RENTED:
        raise MaintenanceError("The vehicle is currently rented out.")
    record.status = S.IN_PROGRESS
    record.save(update_fields=["status", "updated_at"])
    vehicle.status = Vehicle.Status.MAINTENANCE
    vehicle.save(update_fields=["status", "updated_at"])
    audit.record("maintenance.started", request=request, user=actor, tenant=record.tenant, resource=record)
    return record


def _release_block(record: MaintenanceRecord) -> None:
    if record.block_id:
        VehicleBlock.objects.filter(pk=record.block_id, released_at__isnull=True).update(released_at=timezone.now())


@transaction.atomic
def complete(*, request, actor, record, cost=None, mileage_km=None, next_service_date=None,
             next_service_mileage=None, notes="") -> MaintenanceRecord:
    record, vehicle = _lock(record)
    if record.status not in (S.SCHEDULED, S.IN_PROGRESS):
        raise MaintenanceError("This job is already closed.")
    if cost is not None and cost < 0:
        raise MaintenanceError("Cost cannot be negative.")
    if mileage_km is not None and mileage_km < vehicle.mileage_km:
        raise MaintenanceError(f"Mileage cannot be lower than the last recorded {vehicle.mileage_km} km.")
    record.status, record.completed_at = S.COMPLETED, timezone.now()
    record.cost = cost if cost is not None else record.cost
    record.mileage_km = mileage_km if mileage_km is not None else record.mileage_km
    record.next_service_date = next_service_date or record.next_service_date
    record.next_service_mileage = next_service_mileage or record.next_service_mileage
    record.notes = notes or record.notes
    record.save()
    _release_block(record)
    if mileage_km is not None:
        vehicle.mileage_km = mileage_km
    if record.next_service_date:
        vehicle.next_service_date = record.next_service_date
    if record.next_service_mileage:
        vehicle.next_service_mileage = record.next_service_mileage
    other_open = MaintenanceRecord.objects.filter(vehicle=vehicle, status=S.IN_PROGRESS).exists()
    if vehicle.status == Vehicle.Status.MAINTENANCE and not other_open:
        vehicle.status = Vehicle.Status.AVAILABLE
    if record.damage_id:
        DamageRecord.objects.filter(pk=record.damage_id).update(status=DamageRecord.Status.REPAIRED)
        if vehicle.status == Vehicle.Status.DAMAGED and not DamageRecord.objects.filter(
                vehicle=vehicle, status=DamageRecord.Status.OPEN, found_at="return").exists():
            vehicle.status = Vehicle.Status.AVAILABLE
    vehicle.save()
    if record.cost and record.cost > 0:  # one expense per job, created exactly once
        repairs = "repair" in record.maintenance_type.name.lower()
        Expense.objects.create(
            tenant=record.tenant, vehicle=vehicle, branch=record.branch, maintenance=record,
            category=Expense.Category.REPAIRS if repairs else Expense.Category.MAINTENANCE, amount=record.cost,
            currency=currency_of(record.tenant), expense_date=timezone.now().date(),
            description=f"{record.maintenance_type.name}: {record.description}"[:300],
            vendor=record.service_provider, recorded_by=actor)
    audit.record("maintenance.completed", request=request, user=actor, tenant=record.tenant, resource=record,
                 metadata={"cost": str(record.cost)})
    return record


@transaction.atomic
def cancel(*, request, actor, record) -> MaintenanceRecord:
    record, vehicle = _lock(record)
    if record.status not in (S.SCHEDULED, S.IN_PROGRESS):
        raise MaintenanceError("This job is already closed.")
    was_running = record.status == S.IN_PROGRESS
    record.status = S.CANCELLED
    record.save(update_fields=["status", "updated_at"])
    _release_block(record)
    if was_running and vehicle.status == Vehicle.Status.MAINTENANCE:
        vehicle.status = Vehicle.Status.AVAILABLE
        vehicle.save(update_fields=["status", "updated_at"])
    audit.record("maintenance.cancelled", request=request, user=actor, tenant=record.tenant, resource=record)
    return record


# ------------------------------------------------------------------ reminders
def due_items(tenant, *, branch_id=None, within_days: int = 30, today: date | None = None) -> list[dict]:
    today = today or timezone.now().date()
    horizon = today + timedelta(days=within_days)
    vehicles = Vehicle.objects.for_tenant(tenant).exclude(status=Vehicle.Status.INACTIVE)
    if branch_id:
        vehicles = vehicles.filter(branch_id=branch_id)
    out = []

    def add(v, kind, label, due=None, detail=""):
        out.append({"vehicle": str(v.pk), "vehicle_name": f"{v.name} ({v.registration_number})", "type": kind,
                    "label": label, "due_date": due.isoformat() if due else None,
                    "overdue": bool(due and due < today), "detail": detail})

    for v in vehicles:
        for field, label in (("insurance_expiry", "Insurance expires"), ("roadworthiness_expiry", "Roadworthiness expires"),
                             ("registration_expiry", "Registration expires"), ("next_service_date", "Service due")):
            due = getattr(v, field)
            if due and due <= horizon:
                add(v, field, label, due)
        if v.next_service_mileage and v.mileage_km >= v.next_service_mileage - SERVICE_KM_WARNING:
            add(v, "next_service_mileage", "Service due by mileage",
                detail=f"{v.mileage_km} of {v.next_service_mileage} km")
    for d in FleetDocument.objects.filter(vehicle__in=vehicles, expiry_date__lte=horizon).select_related("vehicle"):
        add(d.vehicle, "document", f"{d.get_doc_type_display()} document expires", d.expiry_date)
    return sorted(out, key=lambda i: i["due_date"] or "")


def send_reminder_digests(today: date | None = None) -> int:
    """Daily email to company admins (all vehicles) and branch managers (their branch)."""
    today = today or timezone.now().date()
    sent = 0
    for tenant in Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES):
        managers = User.objects.filter(holding(Role.COMPANY_ADMIN, Role.BRANCH_MANAGER), tenant=tenant,
                                       is_active=True).distinct()
        for user in managers:
            # Whichever role is in use today, the email covers the widest one the person holds.
            branch_id = None
            if not holds(user, Role.COMPANY_ADMIN):
                branch_id = next(v.branch_id for v in as_each(user) if v.role == Role.BRANCH_MANAGER)
            items = due_items(tenant, branch_id=branch_id, within_days=14, today=today)
            if not items:
                continue
            send_templated(
                to=user.email, tenant=tenant, subject="Fleet reminders", heading="Items due in the next 14 days",
                paragraphs=[f"{i['vehicle_name']}: {i['label']} {i['due_date'] or i['detail']}"
                            + (" (OVERDUE)" if i["overdue"] else "") for i in items[:40]],
                dedupe_key=f"fleet-reminders:{user.pk}:{today.isoformat()}")
            sent += 1
    return sent


# ------------------------------------------------------------------ profitability
def profitability(tenant, *, start: date, end: date, branch_id=None) -> list[dict]:
    """Per vehicle: rental money collected (less rental refunds) plus damage/charge recoveries, minus expenses.
    Security deposits themselves are never counted as income."""
    vehicles = Vehicle.objects.for_tenant(tenant)
    if branch_id:
        vehicles = vehicles.filter(branch_id=branch_id)

    def grouped(qs, key, field="amount"):
        return {row[key]: row["total"] or Decimal("0") for row in qs.values(key).annotate(total=Sum(field))}

    paid = grouped(Payment.objects.filter(tenant=tenant, status="succeeded", paid_at__date__range=(start, end)),
                   "reservation__vehicle_id", "rental_part")
    refunds = grouped(Refund.objects.filter(tenant=tenant, status="processed", updated_at__date__range=(start, end)),
                      "payment__reservation__vehicle_id", "rental_portion")
    entries = DepositEntry.objects.filter(tenant=tenant, created_at__date__range=(start, end))
    deducted = grouped(entries.filter(entry_type="deduction"), "reservation__vehicle_id")
    reversed_ = grouped(entries.filter(entry_type="reversal"), "reservation__vehicle_id")
    spent = grouped(Expense.objects.filter(tenant=tenant, voided_at__isnull=True, expense_date__range=(start, end)),
                    "vehicle_id")
    rows = []
    for v in vehicles:
        rental = paid.get(v.pk, Decimal("0")) - refunds.get(v.pk, Decimal("0"))
        recovered = deducted.get(v.pk, Decimal("0")) - reversed_.get(v.pk, Decimal("0"))
        costs = spent.get(v.pk, Decimal("0"))
        cents = Decimal("0.01")
        rows.append({"vehicle": str(v.pk), "vehicle_name": f"{v.name} ({v.registration_number})",
                     "rental_income": str(rental.quantize(cents)), "deposit_recoveries": str(recovered.quantize(cents)),
                     "expenses": str(costs.quantize(cents)),
                     "profit": str((rental + recovered - costs).quantize(cents))})
    return sorted(rows, key=lambda r: Decimal(r["profit"]), reverse=True)
