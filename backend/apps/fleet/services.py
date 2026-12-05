"""Availability engine and fleet operations.

Rules:
* A vehicle can never have two overlapping ACTIVE blocks (released blocks and lapsed holds are ignored).
* Periods are half-open [start, end): back-to-back rentals (end == next start) are allowed.
* Naive datetimes are interpreted in the company's configured timezone and stored as UTC.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.audit import services as audit

from .models import DEFAULT_CATEGORIES, Vehicle, VehicleBlock, VehicleCategory, VehicleTransfer

MIN_RENTAL = timedelta(hours=1)
MAX_RENTAL = timedelta(days=366)
START_TOLERANCE = timedelta(minutes=5)


class PeriodError(ValueError):
    """Invalid rental period (user-facing message)."""


class ConflictError(Exception):
    """The vehicle is not available for the requested period."""


def tenant_zone(tenant) -> ZoneInfo:
    name = getattr(getattr(tenant, "settings", None), "timezone", "UTC") or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def parse_moment(value, tenant) -> datetime:
    """ISO-8601 string (or datetime) -> aware UTC datetime. Naive input = company local time."""
    dt = value if isinstance(value, datetime) else parse_datetime(str(value or ""))
    if dt is None:
        raise PeriodError("Invalid date/time. Use ISO format, e.g. 2026-03-01T09:00.")
    if timezone.is_naive(dt):
        dt = dt.replace(tzinfo=tenant_zone(tenant))
    return dt.astimezone(ZoneInfo("UTC"))


def validate_period(start: datetime, end: datetime, *, allow_past: bool = False) -> None:
    if end <= start:
        raise PeriodError("Return time must be after pickup time.")
    if end - start < MIN_RENTAL:
        raise PeriodError("The minimum rental period is 1 hour.")
    if end - start > MAX_RENTAL:
        raise PeriodError("The maximum rental period is 366 days.")
    if not allow_past and start < timezone.now() - START_TOLERANCE:
        raise PeriodError("Pickup time cannot be in the past.")


def _active_overlap(start, end) -> Q:
    now = timezone.now()
    lapsed_hold = Q(kind=VehicleBlock.Kind.HOLD, expires_at__lt=now)
    return Q(start_at__lt=end, end_at__gt=start, released_at__isnull=True) & ~lapsed_hold


OVERDUE_BUFFER = timedelta(hours=24)


def _overdue_rentals():
    """Vehicles that should be back but have not been returned."""
    return VehicleBlock.objects.filter(kind=VehicleBlock.Kind.RENTAL, released_at__isnull=True, end_at__lt=timezone.now())


def search_available(tenant, start=None, end=None, *, branch=None, category=None, transmission=None,
                     fuel_type=None, min_seats=None, min_price=None, max_price=None, text=None):
    """Vehicles of `tenant` that can be booked for [start, end). Without dates: bookable vehicles only."""
    qs = (Vehicle.objects.for_tenant(tenant).select_related("category", "branch")
          .exclude(status__in=Vehicle.UNBOOKABLE).filter(category__is_active=True, branch__is_active=True))
    if start is not None and end is not None:
        busy = VehicleBlock.objects.filter(tenant=tenant).filter(_active_overlap(start, end)).values("vehicle_id")
        qs = qs.exclude(pk__in=busy)
        if start < timezone.now() + OVERDUE_BUFFER:
            qs = qs.exclude(pk__in=_overdue_rentals().filter(tenant=tenant).values("vehicle_id"))
    if branch:
        qs = qs.filter(branch=branch)
    if category:
        qs = qs.filter(category=category)
    if transmission:
        qs = qs.filter(transmission=transmission)
    if fuel_type:
        qs = qs.filter(fuel_type=fuel_type)
    if min_seats:
        qs = qs.filter(seats__gte=min_seats)
    if min_price is not None:
        qs = qs.filter(daily_rate__gte=min_price)
    if max_price is not None:
        qs = qs.filter(daily_rate__lte=max_price)
    if text:
        qs = qs.filter(Q(name__icontains=text) | Q(manufacturer__icontains=text) | Q(model__icontains=text))
    return qs


def release_lapsed_holds(vehicle_id) -> int:
    return VehicleBlock.objects.filter(vehicle_id=vehicle_id, kind=VehicleBlock.Kind.HOLD,
                                       released_at__isnull=True, expires_at__lt=timezone.now()
                                       ).update(released_at=timezone.now())


@transaction.atomic
def create_block(*, tenant, vehicle_id, start, end, kind, reference_id=None, note="", expires_at=None,
                 created_by=None, allow_past=False) -> VehicleBlock:
    """Reserve a vehicle for a period. Serialised per vehicle with a row lock; raises ConflictError on overlap."""
    validate_period(start, end, allow_past=allow_past or kind in (VehicleBlock.Kind.MAINTENANCE,
                                                                  VehicleBlock.Kind.OTHER, VehicleBlock.Kind.RENTAL))
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id, tenant=tenant)
    if kind in (VehicleBlock.Kind.RESERVATION, VehicleBlock.Kind.HOLD) and vehicle.status in Vehicle.UNBOOKABLE:
        raise ConflictError("This vehicle is not available for booking.")
    release_lapsed_holds(vehicle.pk)
    if kind in (VehicleBlock.Kind.RESERVATION, VehicleBlock.Kind.HOLD) and start < timezone.now() + OVERDUE_BUFFER \
            and _overdue_rentals().filter(vehicle=vehicle).exists():
        raise ConflictError("The vehicle is not available: it is overdue from its current rental.")
    if VehicleBlock.objects.filter(vehicle=vehicle).filter(_active_overlap(start, end)).exists():
        raise ConflictError("The vehicle is already booked or blocked for part of this period.")
    try:
        with transaction.atomic():  # savepoint so a DB-level rejection leaves the outer transaction usable
            return VehicleBlock.objects.create(
                tenant=tenant, vehicle=vehicle, start_at=start, end_at=end, kind=kind, reference_id=reference_id,
                note=note, expires_at=expires_at, created_by=created_by)
    except IntegrityError as exc:  # PostgreSQL exclusion constraint: a concurrent writer won the race
        raise ConflictError("The vehicle is already booked or blocked for part of this period.") from exc


def release_block(*, block: VehicleBlock) -> VehicleBlock:
    if block.released_at is None:
        block.released_at = timezone.now()
        block.save(update_fields=["released_at", "updated_at"])
    return block


def seed_default_categories(tenant) -> None:
    for name in DEFAULT_CATEGORIES:
        VehicleCategory.objects.get_or_create(tenant=tenant, name__iexact=name, defaults={"name": name})


@transaction.atomic
def transfer_vehicle(*, request, vehicle: Vehicle, to_branch, note="") -> VehicleTransfer:
    """Move a vehicle to another branch of the same company. Blocked while it has current/future commitments."""
    if to_branch.tenant_id != vehicle.tenant_id or not to_branch.is_active:
        raise ConflictError("Choose an active branch of your company.")
    if to_branch.pk == vehicle.branch_id:
        raise ConflictError("The vehicle is already at this branch.")
    pending = VehicleBlock.objects.filter(vehicle=vehicle, released_at__isnull=True, end_at__gt=timezone.now()
                                          ).exclude(kind__in=[VehicleBlock.Kind.MAINTENANCE, VehicleBlock.Kind.OTHER])
    if pending.exists():
        raise ConflictError("The vehicle has active or upcoming reservations and cannot be transferred.")
    record = VehicleTransfer.objects.create(tenant=vehicle.tenant, vehicle=vehicle, from_branch=vehicle.branch,
                                            to_branch=to_branch, transferred_by=request.user, note=note)
    old = vehicle.branch
    vehicle.branch = to_branch
    vehicle.save(update_fields=["branch", "updated_at"])
    audit.record("vehicle.transferred", request=request, tenant=vehicle.tenant, branch=to_branch, resource=vehicle,
                 before={"branch": str(old.pk)}, after={"branch": str(to_branch.pk)})
    return record
