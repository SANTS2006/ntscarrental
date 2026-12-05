"""Cashier shifts: opening float, cash in/out, closing count and variance. Closed shifts never change."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit

from .models import CashierShift, Payment, Refund, ShiftEntry

CENT = Decimal("0.01")


class ShiftError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def _d(value) -> Decimal:
    return Decimal(value or 0).quantize(CENT)


def open_shift_of(user) -> CashierShift | None:
    return CashierShift.objects.filter(cashier=user, closed_at__isnull=True).first()


def summary(shift: CashierShift) -> dict:
    cash = shift.payments.filter(status=Payment.Status.SUCCEEDED, method=Payment.Method.CASH
                                 ).aggregate(s=Sum("amount"))["s"]
    by_type = {row["entry_type"]: row["s"] for row in
               ShiftEntry.objects.filter(shift=shift).values("entry_type").annotate(s=Sum("amount"))}
    received, added = _d(cash), _d(by_type.get(ShiftEntry.Type.ADD))
    removed, refunded = _d(by_type.get(ShiftEntry.Type.REMOVE)), _d(by_type.get(ShiftEntry.Type.REFUND))
    expected = _d(shift.opening_balance) + received + added - removed - refunded
    return {"opening_balance": str(_d(shift.opening_balance)), "cash_received": str(received),
            "adjustments_in": str(added), "adjustments_out": str(removed), "cash_refunds": str(refunded),
            "expected_cash": str(expected),
            "payments_count": shift.payments.filter(status=Payment.Status.SUCCEEDED).count()}


def open_shift(*, request, cashier, opening_balance: Decimal) -> CashierShift:
    if cashier.branch_id is None:
        raise ShiftError("You must be assigned to a branch to open a cash shift.")
    if opening_balance < 0:
        raise ShiftError("The opening balance cannot be negative.")
    try:
        with transaction.atomic():
            shift = CashierShift.objects.create(tenant=cashier.tenant, cashier=cashier, branch=cashier.branch,
                                                opening_balance=opening_balance, opened_at=timezone.now())
    except IntegrityError:
        raise ShiftError("You already have an open shift.")
    audit.record("shift.opened", request=request, user=cashier, branch=shift.branch, resource=shift,
                 metadata={"opening_balance": str(opening_balance)})
    return shift


@transaction.atomic
def close_shift(*, request, shift: CashierShift, actual_cash: Decimal, notes: str) -> CashierShift:
    shift = CashierShift.objects.select_for_update().get(pk=shift.pk)
    if shift.closed_at:
        raise ShiftError("This shift is already closed.")
    if actual_cash < 0:
        raise ShiftError("The counted cash cannot be negative.")
    expected = Decimal(summary(shift)["expected_cash"])
    variance = _d(actual_cash) - expected
    if variance != 0 and not notes.strip():
        raise ShiftError(f"The count differs from the expected {expected} by {variance}. Explain the difference.")
    shift.closed_at, shift.actual_cash = timezone.now(), _d(actual_cash)
    shift.expected_cash, shift.variance, shift.notes = expected, variance, notes.strip()[:500]
    shift.save(update_fields=["closed_at", "actual_cash", "expected_cash", "variance", "notes", "updated_at"])
    audit.record("shift.closed", request=request, branch=shift.branch, resource=shift,
                 metadata={"expected": str(expected), "actual": str(shift.actual_cash), "variance": str(variance)})
    return shift


@transaction.atomic
def add_entry(*, request, actor, shift: CashierShift, entry_type: str, amount, reason: str,
              refund: Refund | None = None) -> ShiftEntry:
    """Authorised cash movement in someone else's drawer."""
    shift = CashierShift.objects.select_for_update().get(pk=shift.pk)
    if shift.closed_at:
        raise ShiftError("This shift is closed.")
    if actor.pk == shift.cashier_id:
        raise ShiftError("Someone else must authorise changes to your own drawer.")
    if not reason.strip():
        raise ShiftError("Give a reason.")
    if entry_type == ShiftEntry.Type.REFUND:
        if refund is None or refund.status != Refund.Status.PROCESSED or refund.payment.method != Payment.Method.CASH:
            raise ShiftError("Choose a processed refund of a cash payment.")
        if ShiftEntry.objects.filter(refund=refund).exists():
            raise ShiftError("This refund is already recorded against a drawer.")
        amount = refund.amount
    if amount is None or amount <= 0:
        raise ShiftError("Enter a positive amount.")
    entry = ShiftEntry.objects.create(tenant=shift.tenant, shift=shift, entry_type=entry_type, amount=amount,
                                      reason=reason.strip()[:300], authorised_by=actor, refund=refund)
    audit.record("shift.entry_added", request=request, user=actor, branch=shift.branch, resource=entry,
                 metadata={"type": entry_type, "amount": str(amount)})
    return entry
