"""Agreements, handover, return and inspection. Every step is validated, transactional and audited."""
import hashlib
import json
import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.email import send_templated
from apps.fleet.models import Vehicle, VehicleBlock, VehicleTransfer
from apps.payments.models import Counter
from apps.payments.services import deposit_due, rental_due
from apps.reservations import services as reservation_services
from apps.reservations.models import Reservation

from .models import AgreementSignature, DamageRecord, RentalAgreement, ReturnInspection, VehicleHandover, VehicleReturn

R = Reservation.Status
CENT = Decimal("0.01")
EARLY_COLLECTION = timedelta(hours=24)


class RentalError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ agreements
def canonical_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _next_number(tenant) -> str:
    counter, _ = Counter.objects.select_for_update().get_or_create(tenant=tenant, name="agreement")
    counter.value += 1
    counter.save(update_fields=["value"])
    prefix = "".join(c for c in tenant.name.upper() if c.isalnum())[:3] or "AGR"
    return f"{prefix}-A-{timezone.now():%Y}-{counter.value:06d}"


def build_content(r: Reservation) -> dict:
    t, v, snap = r.tenant, r.vehicle, r.pricing_snapshot
    site = getattr(t, "site", None)
    policies = site.policies if site else {}
    return {
        "company": {"name": t.name, "address": t.address, "phone": t.contact_phone, "email": t.contact_email,
                    "registration_number": t.registration_number},
        "customer": {"name": r.customer.full_name, "email": r.customer.email, "phone": r.customer.phone,
                     "address": r.customer.address},
        "driver": r.driver_snapshot,
        "vehicle": {"name": v.name, "manufacturer": v.manufacturer, "model": v.model, "year": v.year,
                    "registration_number": v.registration_number, "vin": v.vin},
        "reservation": r.reference,
        "pickup_location": r.pickup_branch.name, "return_location": r.return_branch.name,
        "start_at": r.start_at.isoformat(), "end_at": r.end_at.isoformat(), "days": snap["days"],
        "currency": r.currency, "rental_price": str(r.total_amount), "security_deposit": str(r.deposit_amount),
        "price_lines": snap["lines"], "extras": snap.get("extras", []),
        "insurance": {"insurer": v.insurer, "policy_number": v.insurance_policy_number,
                      "expires": v.insurance_expiry.isoformat() if v.insurance_expiry else None},
        "mileage_allowance_km": (snap["included_km_per_day"] * snap["days"]) if snap.get("included_km_per_day") else None,
        "excess_mileage_charge_per_km": snap.get("mileage_charge_per_km"),
        "late_return_charge_per_day": snap.get("late_return_charge"),
        "fuel_policy": "Return the vehicle with the same fuel level as at collection; missing fuel is charged.",
        "damage_liability": policies.get("insurance") or "As described in the company insurance and damage policy.",
        "cancellation_terms": policies.get("cancellation") or "As described in the company cancellation policy.",
        "terms": policies.get("rental") or policies.get("terms") or "As published on the company website.",
        "terms_version": r.terms_version,
    }


def issue_agreement(reservation: Reservation) -> RentalAgreement:
    """Idempotent: one agreement per reservation, content frozen at issue time."""
    existing = RentalAgreement.objects.filter(reservation=reservation).first()
    if existing:
        return existing
    r = (Reservation.objects.select_related("tenant", "vehicle", "customer", "pickup_branch", "return_branch")
         .get(pk=reservation.pk))
    content = build_content(r)
    try:
        with transaction.atomic():
            agreement = RentalAgreement.objects.create(tenant=r.tenant, reservation=r, number=_next_number(r.tenant),
                                                       content=content, content_hash=canonical_hash(content))
    except IntegrityError:
        return RentalAgreement.objects.get(reservation=reservation)
    audit.record("agreement.issued", tenant=r.tenant, branch=r.pickup_branch, resource=agreement,
                 metadata={"reservation": r.reference})
    return agreement


@transaction.atomic
def sign_agreement(*, request, agreement: RentalAgreement, user, typed_name: str, accept: bool, role: str):
    agreement = RentalAgreement.objects.select_for_update().get(pk=agreement.pk)
    if accept is not True:
        raise RentalError("You must tick the box to accept the agreement.")
    name = (typed_name or "").strip()
    if len(name) < 3:
        raise RentalError("Type your full name to sign.")
    if agreement.status == RentalAgreement.Status.VOID:
        raise RentalError("This agreement is void.")
    if canonical_hash(agreement.content) != agreement.content_hash:
        raise RentalError("The agreement content failed its integrity check. Contact the company.")
    if AgreementSignature.objects.filter(agreement=agreement, role=role).exists():
        raise RentalError("This agreement has already been signed.")
    signature = AgreementSignature.objects.create(
        tenant=agreement.tenant, agreement=agreement, signer=user, role=role, typed_name=name[:150],
        content_hash=agreement.content_hash, ip_address=audit.client_ip(request),
        user_agent=(request.headers.get("User-Agent", "") if request else "")[:300])
    if role == "customer":
        agreement.status = RentalAgreement.Status.SIGNED
        agreement.save(update_fields=["status", "updated_at"])
    audit.record("agreement.signed", request=request, user=user, tenant=agreement.tenant, resource=agreement,
                 metadata={"role": role, "hash": agreement.content_hash})
    return signature


# ------------------------------------------------------------------ handover
def _clean_damage(items) -> list:
    if items in (None, ""):
        return []
    if not isinstance(items, list) or len(items) > 50:
        raise RentalError("Damage must be a list of at most 50 entries.")
    out = []
    for i in items:
        if not isinstance(i, dict) or not str(i.get("area", "")).strip() or not str(i.get("description", "")).strip():
            raise RentalError("Each damage entry needs an area and a description.")
        out.append({"area": str(i["area"]).strip()[:80], "description": str(i["description"]).strip()[:300]})
    return out


@transaction.atomic
def perform_handover(*, request, actor, reservation: Reservation, data: dict) -> VehicleHandover:
    r = (Reservation.objects.select_for_update().select_related("tenant", "pickup_branch").get(pk=reservation.pk))
    vehicle = Vehicle.objects.select_for_update().get(pk=r.vehicle_id)
    now = timezone.now()
    if r.status not in (R.CONFIRMED, R.AWAITING_COLLECTION):
        raise RentalError("Only confirmed reservations can be handed over.")
    if now < r.start_at - EARLY_COLLECTION:
        raise RentalError("It is too early to hand over this vehicle.")
    if now >= r.end_at:
        raise RentalError("The rental period has already ended.")
    if rental_due(r) > 0 or deposit_due(r) > 0:
        raise RentalError(f"Payment incomplete: rental due {rental_due(r)}, deposit due {deposit_due(r)}.")
    agreement = RentalAgreement.objects.filter(reservation=r, status=RentalAgreement.Status.SIGNED).first()
    if agreement is None:
        raise RentalError("The customer has not signed the rental agreement.")
    if data["identity_verified"] is not True or data["licence_verified"] is not True:
        raise RentalError("Verify the customer's identity and driving licence first.")
    expiry = r.driver_snapshot.get("licence_expiry")
    if expiry and expiry < now.date().isoformat():
        raise RentalError("The driving licence on file has expired.")
    if vehicle.status in Vehicle.UNBOOKABLE:
        raise RentalError(f"The vehicle is {vehicle.get_status_display().lower()} and cannot be released.")
    if Reservation.objects.filter(vehicle=vehicle, status__in=[R.COLLECTED, R.ACTIVE, R.RETURN_PENDING]).exists():
        raise RentalError("This vehicle is still out on another rental.")
    if data["mileage_km"] < vehicle.mileage_km:
        raise RentalError(f"Mileage cannot be lower than the last recorded {vehicle.mileage_km} km.")
    handover = VehicleHandover.objects.create(
        tenant=r.tenant, reservation=r, performed_by=actor, identity_verified=True, licence_verified=True,
        mileage_km=data["mileage_km"], fuel_level=data["fuel_level"], existing_damage=_clean_damage(data["existing_damage"]),
        accessories=data["accessories"], notes=data["notes"], customer_ack_name=data["customer_ack_name"].strip())
    for d in handover.existing_damage:  # pre-existing damage: recorded once per vehicle, never charged to this renter
        if not DamageRecord.objects.filter(vehicle=vehicle, area__iexact=d["area"], description__iexact=d["description"],
                                           status=DamageRecord.Status.OPEN).exists():
            DamageRecord.objects.create(tenant=r.tenant, vehicle=vehicle, reservation=r, found_at="handover", **d)
    if r.status == R.CONFIRMED:
        reservation_services.transition(r, R.AWAITING_COLLECTION, by=actor, note="Customer arrived")
    reservation_services.transition(r, R.COLLECTED, by=actor, note="Vehicle handed over")
    reservation_services.transition(r, R.ACTIVE, by=actor, note="Rental started")
    VehicleBlock.objects.filter(reference_id=r.pk, released_at__isnull=True).update(kind=VehicleBlock.Kind.RENTAL)
    vehicle.status, vehicle.mileage_km = Vehicle.Status.RENTED, data["mileage_km"]
    vehicle.save(update_fields=["status", "mileage_km", "updated_at"])
    audit.record("vehicle.handed_over", request=request, user=actor, tenant=r.tenant, branch=r.pickup_branch,
                 resource=handover, metadata={"reservation": r.reference, "mileage": data["mileage_km"]})
    return handover


# ------------------------------------------------------------------ return
def calculate_charges(r: Reservation, handover: VehicleHandover, vehicle: Vehicle, *, returned_at, mileage_km,
                      fuel_level, other: list) -> list:
    """Server-side additional charges using the rates frozen in the booking snapshot."""
    ts = r.tenant.settings
    snap = r.pricing_snapshot
    charges = []

    late = returned_at - r.end_at - timedelta(minutes=ts.late_grace_minutes)
    late_rate = Decimal(snap.get("late_return_charge") or "0")
    if late > timedelta(0) and late_rate > 0:
        days = math.ceil((returned_at - r.end_at) / timedelta(days=1))
        charges.append({"type": "late", "label": f"Late return: {days} started day(s)", "amount": str(money(late_rate * days))})

    per_km = Decimal(snap.get("mileage_charge_per_km") or "0")
    allowance = snap.get("included_km_per_day")
    if allowance and per_km > 0:
        excess = (mileage_km - handover.mileage_km) - allowance * snap["days"]
        if excess > 0:
            charges.append({"type": "mileage", "label": f"Excess mileage: {excess} km", "amount": str(money(per_km * excess))})

    missing = handover.fuel_level - fuel_level
    if missing > 0 and vehicle.fuel_tank_litres and ts.fuel_price_per_litre > 0:
        litres = Decimal(vehicle.fuel_tank_litres) * missing / 8
        charges.append({"type": "fuel", "label": f"Missing fuel: {litres:.1f} L",
                        "amount": str(money(litres * ts.fuel_price_per_litre))})

    for item in other:
        label = str(item.get("label", "")).strip()
        try:
            amount = money(str(item.get("amount")))
        except Exception:
            raise RentalError("Each extra charge needs a valid amount.")
        if not label or amount <= 0 or amount > Decimal("100000000"):
            raise RentalError("Each extra charge needs a description and a positive amount.")
        charges.append({"type": "other", "label": label[:120], "amount": str(amount)})
    return charges


@transaction.atomic
def perform_return(*, request, actor, reservation: Reservation, data: dict) -> VehicleReturn:
    r = (Reservation.objects.select_for_update().select_related("tenant__settings", "return_branch", "customer")
         .get(pk=reservation.pk))
    vehicle = Vehicle.objects.select_for_update().get(pk=r.vehicle_id)
    if r.status not in (R.ACTIVE, R.RETURN_PENDING):
        raise RentalError("Only active rentals can be returned.")
    handover = VehicleHandover.objects.get(reservation=r)
    if data["mileage_km"] < handover.mileage_km:
        raise RentalError(f"Mileage cannot be lower than at collection ({handover.mileage_km} km).")
    returned_at = timezone.now()
    charges = calculate_charges(r, handover, vehicle, returned_at=returned_at, mileage_km=data["mileage_km"],
                                fuel_level=data["fuel_level"], other=data["other_charges"])
    total = sum((Decimal(c["amount"]) for c in charges), Decimal("0"))
    record = VehicleReturn.objects.create(
        tenant=r.tenant, reservation=r, performed_by=actor, returned_at=returned_at, mileage_km=data["mileage_km"],
        fuel_level=data["fuel_level"], exterior_notes=data["exterior_notes"], interior_notes=data["interior_notes"],
        new_damage=_clean_damage(data["new_damage"]), charges=charges, total_charges=total)
    for d in record.new_damage:
        DamageRecord.objects.create(tenant=r.tenant, vehicle=vehicle, reservation=r, found_at="return", **d)
    if r.status == R.ACTIVE:
        reservation_services.transition(r, R.RETURN_PENDING, by=actor, note="Vehicle arrived")
    reservation_services.transition(r, R.RETURNED, by=actor, note="Vehicle returned")
    r.extra_charges = total  # booking snapshot stays untouched; charges are tracked separately
    r.save(update_fields=["extra_charges", "updated_at"])
    for block in VehicleBlock.objects.filter(reference_id=r.pk, released_at__isnull=True):
        VehicleBlock.objects.filter(pk=block.pk).update(released_at=returned_at)
    vehicle.status, vehicle.mileage_km = Vehicle.Status.AWAITING_INSPECTION, data["mileage_km"]
    if vehicle.branch_id != r.return_branch_id:  # one-way rental: the car is now physically elsewhere
        VehicleTransfer.objects.create(tenant=r.tenant, vehicle=vehicle, from_branch=vehicle.branch,
                                       to_branch=r.return_branch, transferred_by=actor,
                                       note=f"One-way return {r.reference}")
        vehicle.branch = r.return_branch
    vehicle.save(update_fields=["status", "mileage_km", "branch", "updated_at"])
    audit.record("vehicle.returned", request=request, user=actor, tenant=r.tenant, branch=r.return_branch,
                 resource=record, metadata={"reservation": r.reference, "charges": str(total)})
    if total > 0:
        transaction.on_commit(lambda: send_templated(
            to=r.customer.email, tenant=r.tenant, subject=f"Additional charges for {r.reference}",
            heading="Additional rental charges", dedupe_key=f"return-charges:{record.pk}",
            paragraphs=[f"{c['label']}: {r.currency} {c['amount']}" for c in charges]
            + [f"Total: {r.currency} {total}"]))
    return record


@transaction.atomic
def complete_inspection(*, request, actor, reservation: Reservation, passed: bool, notes: str) -> ReturnInspection:
    r = Reservation.objects.select_for_update().get(pk=reservation.pk)
    if r.status != R.RETURNED:
        raise RentalError("Only returned vehicles can be inspected.")
    if not passed and not notes.strip():
        raise RentalError("Describe why the inspection failed.")
    inspection = ReturnInspection.objects.create(tenant=r.tenant, reservation=r, performed_by=actor, passed=passed,
                                                 notes=notes.strip())
    reservation_services.transition(r, R.INSPECTION_COMPLETED, by=actor, note="Inspection recorded")
    reservation_services.transition(r, R.COMPLETED, by=actor, note="Rental completed")
    vehicle = Vehicle.objects.select_for_update().get(pk=r.vehicle_id)
    if vehicle.status == Vehicle.Status.AWAITING_INSPECTION:
        vehicle.status = Vehicle.Status.AVAILABLE if passed else Vehicle.Status.DAMAGED
        vehicle.save(update_fields=["status", "updated_at"])
    audit.record("rental.inspection_completed", request=request, user=actor, tenant=r.tenant, resource=inspection,
                 metadata={"passed": passed})
    return inspection
