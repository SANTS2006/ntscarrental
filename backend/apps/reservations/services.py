"""Reservation lifecycle. All state changes go through `transition`; money comes only from the pricing engine."""
import secrets
from datetime import date, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit import services as audit
from apps.branches.models import Branch
from apps.core.email import send_templated
from apps.fleet import services as fleet
from apps.fleet.models import Vehicle, VehicleBlock

from apps.core import idempotency
from . import pricing
from .models import PricingRule, RentalExtra, Reservation, ReservationStatusHistory

S = Reservation.Status
TRANSITIONS = {
    S.PENDING: {S.AWAITING_PAYMENT, S.CANCELLED},
    S.AWAITING_PAYMENT: {S.PAYMENT_PROCESSING, S.PAYMENT_CONFIRMED, S.CONFIRMED, S.CANCELLED},
    S.PAYMENT_PROCESSING: {S.AWAITING_PAYMENT, S.PAYMENT_CONFIRMED, S.CONFIRMED, S.CANCELLED},
    S.PAYMENT_CONFIRMED: {S.CONFIRMED, S.CANCELLED},
    S.CONFIRMED: {S.AWAITING_COLLECTION, S.CANCELLED},
    S.AWAITING_COLLECTION: {S.COLLECTED, S.CANCELLED},
    S.COLLECTED: {S.ACTIVE},
    S.ACTIVE: {S.RETURN_PENDING},
    S.RETURN_PENDING: {S.RETURNED},
    S.RETURNED: {S.INSPECTION_COMPLETED},
    S.INSPECTION_COMPLETED: {S.COMPLETED},
    S.CANCELLED: {S.REFUNDED},
    S.COMPLETED: set(),
    S.REFUNDED: set(),
}
CANCELLABLE = {S.PENDING, S.AWAITING_PAYMENT, S.PAYMENT_PROCESSING, S.PAYMENT_CONFIRMED, S.CONFIRMED,
               S.AWAITING_COLLECTION}
HOLD_STATES = {S.PENDING, S.AWAITING_PAYMENT, S.PAYMENT_PROCESSING}


class ReservationError(ValueError):
    """User-facing rule violation (HTTP 400)."""


class PriceChanged(Exception):
    def __init__(self, quote):
        self.quote = quote


def _settings(tenant):
    return tenant.settings


def available_extras(tenant) -> dict:
    return {str(e.pk): e for e in RentalExtra.objects.for_tenant(tenant).filter(is_active=True)}


def build_quote(*, tenant, vehicle, start, end, extra_requests=None) -> dict:
    ts = _settings(tenant)
    rules = list(PricingRule.objects.for_tenant(tenant).filter(is_active=True))
    try:
        return pricing.compute_quote(vehicle=vehicle, start=start, end=end, extras=available_extras(tenant),
                                     rules=rules, extra_requests=extra_requests or [], tax_percent=ts.tax_rate_percent,
                                     currency=ts.currency, tenant=tenant)
    except pricing.QuoteError as exc:
        raise ReservationError(str(exc))


def new_reference(tenant) -> str:
    prefix = "".join(c for c in tenant.name.upper() if c.isalnum())[:3] or "RSV"
    for _ in range(10):
        ref = f"{prefix}-{timezone.now():%y%m%d}-{secrets.token_hex(3).upper()}"
        if not Reservation.objects.filter(reference=ref).exists():
            return ref
    raise ReservationError("Could not allocate a booking reference. Please retry.")


def check_driver_eligibility(customer, end_at, tenant) -> dict:
    """Driver must have licence details valid through the whole rental and be of the minimum age."""
    profile = getattr(customer, "customer_profile", None)
    if profile is None or not profile.licence_number or not profile.licence_expiry:
        raise ReservationError("Add your driving licence details to your profile before booking.")
    if profile.licence_expiry < end_at.date():
        raise ReservationError("Your driving licence expires before the end of this rental.")
    if not profile.date_of_birth:
        raise ReservationError("Add your date of birth to your profile before booking.")
    today = date.today()
    dob = profile.date_of_birth
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    min_age = _settings(tenant).min_driver_age
    if age < min_age:
        raise ReservationError(f"The minimum driver age is {min_age}.")
    return {"licence_number": profile.licence_number, "licence_expiry": profile.licence_expiry.isoformat(),
            "licence_country": profile.licence_country, "date_of_birth": dob.isoformat()}


def transition(reservation: Reservation, new, *, by=None, note="") -> Reservation:
    if new not in TRANSITIONS.get(reservation.status, set()):
        raise ReservationError(f"A reservation that is '{reservation.status}' cannot move to '{new}'.")
    old = reservation.status
    reservation.status = new
    reservation.save(update_fields=["status", "updated_at"])
    ReservationStatusHistory.objects.create(tenant=reservation.tenant, reservation=reservation, from_status=old,
                                            to_status=new, changed_by=by, note=note[:300])
    return reservation


@transaction.atomic
def create_reservation(*, request, tenant, customer, vehicle_id, start, end, extra_requests, return_branch_id,
                       accept_terms, created_by=None, source=Reservation.Source.ONLINE, idempotency_key="",
                       expected_total=None, notes="") -> tuple[Reservation, bool]:
    """Returns (reservation, created). The same idempotency key returns the original reservation."""
    if idempotency_key:
        existing = Reservation.objects.filter(customer=customer, idempotency_key=idempotency_key).first()
        if existing:
            if str(existing.vehicle_id) != str(vehicle_id) or existing.start_at != start:
                raise ReservationError(idempotency.CONFLICT)
            return existing, False
    if accept_terms is not True:
        raise ReservationError("You must accept the rental terms to continue.")
    if customer.role != Role.CUSTOMER or customer.tenant_id != tenant.pk:
        raise ReservationError("Invalid customer.")
    try:
        fleet.validate_period(start, end)
    except fleet.PeriodError as exc:
        raise ReservationError(str(exc))
    return_branch = Branch.objects.for_tenant(tenant).filter(pk=return_branch_id, is_active=True).first()
    if return_branch is None:
        raise ReservationError("Choose a valid return location.")
    open_holds = Reservation.objects.filter(customer=customer, status__in=HOLD_STATES,
                                            hold_expires_at__gt=timezone.now()).count()
    if open_holds >= settings.MAX_OPEN_HOLDS_PER_CUSTOMER:
        raise ReservationError("You have too many unpaid reservations. Complete or cancel one first.")
    driver = check_driver_eligibility(customer, end, tenant)

    hold_until = timezone.now() + timedelta(minutes=_settings(tenant).reservation_hold_minutes)
    try:
        block = fleet.create_block(tenant=tenant, vehicle_id=vehicle_id, start=start, end=end,
                                   kind=VehicleBlock.Kind.HOLD, expires_at=hold_until, created_by=created_by)
    except fleet.ConflictError as exc:
        raise ReservationError(str(exc))
    except Vehicle.DoesNotExist:
        raise ReservationError("Vehicle not found.")
    vehicle = Vehicle.objects.select_related("category", "branch").get(pk=vehicle_id, tenant=tenant)
    quote = build_quote(tenant=tenant, vehicle=vehicle, start=start, end=end, extra_requests=extra_requests)
    if expected_total is not None and str(expected_total) != quote["total"]:
        raise PriceChanged(quote)  # rolls the hold back; the client must show the new price
    try:
        reservation = Reservation.objects.create(
            tenant=tenant, reference=new_reference(tenant), customer=customer, vehicle=vehicle,
            pickup_branch=vehicle.branch, return_branch=return_branch, start_at=start, end_at=end,
            status=Reservation.Status.AWAITING_PAYMENT, source=source, currency=quote["currency"],
            total_amount=quote["total"], deposit_amount=quote["security_deposit"], pricing_snapshot=quote,
            hold_expires_at=hold_until, terms_version=settings.TERMS_VERSION, terms_accepted_at=timezone.now(),
            driver_snapshot=driver, created_by=created_by, idempotency_key=idempotency_key, notes=notes[:500])
    except IntegrityError:
        raise ReservationError("This request was already submitted.")
    VehicleBlock.objects.filter(pk=block.pk).update(reference_id=reservation.pk)
    ReservationStatusHistory.objects.create(tenant=tenant, reservation=reservation, from_status="",
                                            to_status=reservation.status, changed_by=created_by or customer,
                                            note=f"Created ({source})")
    audit.record("reservation.created", request=request, user=created_by or customer, tenant=tenant,
                 branch=vehicle.branch, resource=reservation,
                 metadata={"reference": reservation.reference, "total": quote["total"]})
    return reservation, True


def send_created_email(reservation: Reservation) -> None:
    c = reservation.customer
    send_templated(
        to=c.email, tenant=reservation.tenant, subject=f"Reservation {reservation.reference} received",
        heading="Your reservation is on hold",
        paragraphs=[f"Reference: {reservation.reference}", f"Vehicle: {reservation.vehicle.name}",
                    f"Total: {reservation.currency} {reservation.total_amount} "
                    f"(+ refundable deposit {reservation.deposit_amount})",
                    f"Complete payment before {reservation.hold_expires_at:%Y-%m-%d %H:%M} UTC or the vehicle is released."],
        dedupe_key=f"reservation-created:{reservation.pk}")


@transaction.atomic
def confirm_reservation(reservation: Reservation, *, by=None, note="Payment verified") -> Reservation:
    """Called ONLY by the payment layer after a gateway/cashier payment is verified (Phase 9)."""
    reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
    block = VehicleBlock.objects.filter(reference_id=reservation.pk, released_at__isnull=True).first()
    if reservation.status == S.CANCELLED or block is None:
        raise ReservationError("This reservation expired or was cancelled; the vehicle may have been released.")
    VehicleBlock.objects.filter(pk=block.pk).update(kind=VehicleBlock.Kind.RESERVATION, expires_at=None)
    Reservation.objects.filter(pk=reservation.pk).update(hold_expires_at=None)
    reservation.hold_expires_at = None
    transition(reservation, S.CONFIRMED, by=by, note=note)
    from apps.rentals.services import issue_agreement  # local import: avoids an import cycle

    issue_agreement(reservation)
    return reservation


def _release_blocks(reservation: Reservation) -> None:
    for block in VehicleBlock.objects.filter(reference_id=reservation.pk, released_at__isnull=True):
        fleet.release_block(block=block)


@transaction.atomic
def cancel_reservation(reservation: Reservation, *, by=None, reason="", request=None) -> Reservation:
    reservation = Reservation.objects.select_for_update().get(pk=reservation.pk)
    if reservation.status not in CANCELLABLE:
        raise ReservationError("This reservation can no longer be cancelled.")
    transition(reservation, S.CANCELLED, by=by, note=reason or "Cancelled")
    reservation.cancelled_at, reservation.cancel_reason = timezone.now(), reason[:300]
    reservation.save(update_fields=["cancelled_at", "cancel_reason", "updated_at"])
    _release_blocks(reservation)
    from apps.payments.services import refund_on_cancellation  # local import: avoids an import cycle

    refund_on_cancellation(reservation)
    audit.record("reservation.cancelled", request=request, user=by, tenant=reservation.tenant,
                 branch=reservation.pickup_branch, resource=reservation, metadata={"reason": reason[:300]})
    return reservation


def expire_unpaid() -> int:
    """Cancel unpaid reservations whose hold lapsed and free their vehicles. Safe to run concurrently."""
    n = 0
    due = Reservation.objects.filter(status__in=[S.AWAITING_PAYMENT, S.PENDING], hold_expires_at__lt=timezone.now())
    for pk in due.values_list("pk", flat=True):
        with transaction.atomic():
            r = Reservation.objects.select_for_update().filter(pk=pk, status__in=[S.AWAITING_PAYMENT, S.PENDING],
                                                               hold_expires_at__lt=timezone.now()).first()
            if r is None:  # paid or cancelled in the meantime
                continue
            transition(r, S.CANCELLED, note="Payment window expired")
            r.cancelled_at, r.cancel_reason = timezone.now(), "Payment window expired"
            r.save(update_fields=["cancelled_at", "cancel_reason", "updated_at"])
            _release_blocks(r)
            n += 1
    return n
