"""Security-deposit ledger. Entries are immutable; corrections are made with new entries."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum

from apps.audit import services as audit
from apps.core.email import send_templated
from apps.payments.models import Payment, Refund
from apps.reservations.models import Reservation

from .models import DamageRecord, DepositDispute, DepositEntry, InspectionPhoto

R = Reservation.Status
T = DepositEntry.Type
DEDUCTIBLE_STATES = {R.RETURNED, R.INSPECTION_COMPLETED, R.COMPLETED}
ZERO = Decimal("0")


class DepositError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def _sum(reservation, **filters) -> Decimal:
    total = DepositEntry.objects.filter(reservation=reservation, **filters).aggregate(s=Sum("amount"))["s"] or ZERO
    return Decimal(total).quantize(Decimal("0.01"))


def totals(reservation) -> dict:
    collected, deducted = _sum(reservation, entry_type=T.COLLECTED), _sum(reservation, entry_type=T.DEDUCTION)
    refunded, reversed_ = _sum(reservation, entry_type=T.REFUND), _sum(reservation, entry_type=T.REVERSAL)
    return {"collected": collected, "deducted": deducted - reversed_, "refunded": refunded,
            "balance": collected - deducted + reversed_ - refunded}


def balance(reservation) -> Decimal:
    return totals(reservation)["balance"]


def _pending_refunds(reservation, **extra) -> Decimal:
    return Refund.objects.filter(payment__reservation=reservation, status__in=["requested", "approved"], **extra
                                 ).aggregate(s=Sum("amount"))["s"] or ZERO


def available(reservation) -> Decimal:
    """Deposit that can still be deducted or released (pending deposit refunds are already spoken for)."""
    return (balance(reservation) - _pending_refunds(reservation, kind=Refund.Kind.DEPOSIT)).quantize(Decimal("0.01"))


def refundable_for_reservation(payment: Payment) -> Decimal:
    """Upper bound for a manual refund: money still held for the booking plus never-applied money."""
    r = Reservation.objects.get(pk=payment.reservation_id)
    settled_by_deposit = _sum(r, entry_type=T.DEDUCTION, applied_to_charges=True)
    unapplied = max(payment.amount - payment.rental_part - payment.deposit_part - payment.refunded_amount, ZERO)
    held = max(r.amount_paid - settled_by_deposit, ZERO) + max(balance(r), ZERO)
    return held + unapplied - _pending_refunds(r)


def record_collection(payment: Payment) -> None:
    """Called when a payment succeeds. Idempotent."""
    if payment.deposit_part <= 0 or DepositEntry.objects.filter(payment=payment, entry_type=T.COLLECTED).exists():
        return
    DepositEntry.objects.create(tenant=payment.tenant, reservation=payment.reservation, entry_type=T.COLLECTED,
                                amount=payment.deposit_part, reason=f"Collected with payment {payment.reference}",
                                payment=payment, recorded_by=payment.recorded_by)


def record_refund(reservation, payment, amount: Decimal, reason: str, actor) -> None:
    DepositEntry.objects.create(tenant=reservation.tenant, reservation=reservation, entry_type=T.REFUND, amount=amount,
                                reason=reason[:300], payment=payment, recorded_by=actor)


def _lock(reservation) -> Reservation:
    return Reservation.objects.select_for_update().select_related("customer", "tenant").get(pk=reservation.pk)


def deduct(*, request, actor, reservation, amount: Decimal, reason: str, evidence=None, damage_id=None,
           apply_to_charges=False) -> DepositEntry:
    with transaction.atomic():
        r = _lock(reservation)
        if r.status not in DEDUCTIBLE_STATES:
            raise DepositError("Deductions are made after the vehicle has been returned.")
        if not reason.strip():
            raise DepositError("Give the reason for the deduction.")
        if amount <= 0 or amount > available(r):
            raise DepositError(f"The deduction must be between 0.01 and {max(available(r), ZERO)}.")
        evidence = [str(e) for e in (evidence or [])]
        found = InspectionPhoto.objects.filter(reservation=r, pk__in=evidence).count() if evidence else 0
        if found != len(set(evidence)):
            raise DepositError("Evidence photos must belong to this rental.")
        damage = None
        if damage_id:
            damage = DamageRecord.objects.filter(pk=damage_id, reservation=r, found_at="return").first()
            if damage is None:
                raise DepositError("Only damage found at the return of this rental can be charged.")
        if apply_to_charges:
            due = r.total_amount + r.extra_charges - r.amount_paid
            if amount > due:
                raise DepositError(f"Only {max(due, ZERO)} of charges is outstanding.")
        elif not evidence and damage is None:
            raise DepositError("A deduction needs supporting evidence: a photo or a damage record.")
        entry = DepositEntry.objects.create(
            tenant=r.tenant, reservation=r, entry_type=T.DEDUCTION, amount=amount, reason=reason.strip()[:300],
            evidence=evidence, damage=damage, applied_to_charges=apply_to_charges, recorded_by=actor)
        if apply_to_charges:
            r.amount_paid += amount
            r.save(update_fields=["amount_paid", "updated_at"])
        audit.record("deposit.deducted", request=request, user=actor, tenant=r.tenant, branch=r.return_branch,
                     resource=entry, metadata={"reservation": r.reference, "amount": str(amount)})
    send_templated(to=r.customer.email, tenant=r.tenant, subject=f"Deposit deduction for {r.reference}",
                   heading="A deduction was made from your security deposit", dedupe_key=f"deduction:{entry.pk}",
                   paragraphs=[f"Amount: {r.currency} {entry.amount}", f"Reason: {entry.reason}",
                               "You can dispute this from your account."])
    return entry


@transaction.atomic
def release(*, request, actor, reservation, amount: Decimal, reason: str) -> list[Refund]:
    """Queue refund(s) of the deposit through the normal approve -> process refund workflow."""
    r = _lock(reservation)
    if r.status not in DEDUCTIBLE_STATES | {R.CANCELLED}:
        raise DepositError("The deposit can be released after the vehicle is returned.")
    if amount <= 0 or amount > available(r):
        raise DepositError(f"The refund must be between 0.01 and {max(available(r), ZERO)}.")
    refunds, left = [], amount
    for p in Payment.objects.select_for_update().filter(reservation=r, status="succeeded", deposit_part__gt=0
                                                        ).order_by("created_at"):
        used = p.refunds.exclude(status="rejected").aggregate(s=Sum("amount"))["s"] or ZERO
        take = min(left, p.amount - used)
        if take <= 0:
            continue
        refunds.append(Refund.objects.create(tenant=r.tenant, payment=p, kind=Refund.Kind.DEPOSIT, amount=take,
                                             reason=(reason.strip() or "Security deposit release")[:300],
                                             requested_by=actor))
        left -= take
        if left == 0:
            break
    if left > 0:
        raise DepositError("The deposit cannot be matched to refundable payments.")
    audit.record("deposit.release_requested", request=request, user=actor, tenant=r.tenant, resource=r,
                 metadata={"amount": str(amount)})
    return refunds


def raise_dispute(*, request, customer, entry: DepositEntry, message: str) -> DepositDispute:
    if entry.entry_type != T.DEDUCTION or hasattr(entry, "reversed_by"):
        raise DepositError("Only active deductions can be disputed.")
    if len(message.strip()) < 10:
        raise DepositError("Explain why you disagree (at least 10 characters).")
    try:
        with transaction.atomic():
            dispute = DepositDispute.objects.create(tenant=entry.tenant, entry=entry, customer=customer,
                                                    message=message.strip()[:1000])
    except IntegrityError:
        raise DepositError("There is already an open dispute for this deduction.")
    audit.record("deposit.dispute_raised", request=request, user=customer, tenant=entry.tenant, resource=dispute)
    return dispute


def resolve_dispute(*, request, actor, dispute: DepositDispute, uphold: bool, resolution: str) -> DepositDispute:
    with transaction.atomic():
        d = DepositDispute.objects.select_for_update().select_related("entry").get(pk=dispute.pk)
        if d.status != DepositDispute.Status.OPEN:
            raise DepositError("This dispute is already resolved.")
        if not resolution.strip():
            raise DepositError("Record the reason for your decision.")
        r = _lock(d.entry.reservation)
        d.status = DepositDispute.Status.UPHELD if uphold else DepositDispute.Status.REJECTED
        d.resolution, d.resolved_by = resolution.strip()[:1000], actor
        d.save(update_fields=["status", "resolution", "resolved_by", "updated_at"])
        if uphold:
            e = d.entry
            DepositEntry.objects.create(tenant=r.tenant, reservation=r, entry_type=T.REVERSAL, amount=e.amount,
                                        reason=f"Dispute upheld: {resolution.strip()}"[:300], reverses=e,
                                        recorded_by=actor)
            if e.applied_to_charges:
                r.amount_paid = max(r.amount_paid - e.amount, ZERO)
                r.save(update_fields=["amount_paid", "updated_at"])
        audit.record("deposit.dispute_resolved", request=request, user=actor, tenant=r.tenant, resource=d,
                     metadata={"upheld": uphold})
    send_templated(to=r.customer.email, tenant=r.tenant, subject=f"Your deposit dispute for {r.reference}",
                   heading="Dispute decision", dedupe_key=f"dispute:{d.pk}",
                   paragraphs=["Upheld: the deduction was reversed." if uphold else "The deduction stands.", d.resolution])
    return d
