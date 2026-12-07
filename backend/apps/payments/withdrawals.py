"""Withdrawals: money a company takes out of what customers paid to the system.

Available balance = rental money from successful payments, minus rental money already refunded, minus completed
withdrawals. Security deposits are held for customers, never ordinary income, so they are not withdrawable.
The system only records a payout made outside it; it never moves money.
"""
import secrets
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit
from apps.core import idempotency
from apps.tenants.models import Tenant

from .models import Payment, Refund, Withdrawal
from .services import PaymentError, q

ZERO = Decimal("0.00")


def _sum(qs, field) -> Decimal:
    return qs.aggregate(t=Sum(field))["t"] or ZERO


def balance_summary(tenant) -> dict:
    currency = tenant.settings.currency
    paid = _sum(Payment.objects.filter(tenant=tenant, status=Payment.Status.SUCCEEDED, currency=currency),
                "rental_part")
    refunded = _sum(Refund.objects.filter(tenant=tenant, status=Refund.Status.PROCESSED, payment__currency=currency),
                    "rental_portion")
    withdrawn = _sum(Withdrawal.objects.filter(tenant=tenant, status=Withdrawal.Status.COMPLETED), "amount")
    deposits = _sum(Payment.objects.filter(tenant=tenant, status=Payment.Status.SUCCEEDED, currency=currency),
                    "deposit_part")
    return {"currency": currency, "total_paid": paid, "refunded": refunded, "withdrawn": withdrawn,
            "available": q(paid - refunded - withdrawn), "deposits_held_note": deposits}


def _reference() -> str:
    return f"WD-{timezone.now():%Y%m%d}-{secrets.token_hex(3).upper()}"


def make_withdrawal(*, request, actor, amount, method, destination, external_reference="", purpose="",
                    idempotency_key="") -> tuple[Withdrawal, bool]:
    tenant = actor.tenant
    try:
        amount = q(Decimal(str(amount)))
    except (InvalidOperation, ValueError, TypeError):
        raise PaymentError("Enter a valid amount.")
    if amount <= 0:
        raise PaymentError("The amount must be more than zero.")
    if method not in Withdrawal.Method.values:
        raise PaymentError("Choose how the money was paid out.")
    destination = str(destination).strip()
    if not destination:
        raise PaymentError("Say where the money went (account, phone number or who received it).")
    if idempotency_key:
        existing = Withdrawal.objects.filter(tenant=tenant, made_by=actor, idempotency_key=idempotency_key).first()
        if existing:
            if existing.amount != amount:
                raise PaymentError(idempotency.CONFLICT)
            return existing, False
    with transaction.atomic():
        Tenant.objects.select_for_update().get(pk=tenant.pk)  # serialises withdrawals of one company
        summary = balance_summary(tenant)
        if amount > summary["available"]:
            raise PaymentError(f"Only {summary['currency']} {summary['available']} is available to withdraw.")
        try:
            w = Withdrawal.objects.create(
                tenant=tenant, reference=_reference(), currency=summary["currency"], amount=amount,
                balance_before=summary["available"], balance_after=summary["available"] - amount, method=method,
                destination=destination[:150], external_reference=str(external_reference)[:100],
                purpose=str(purpose)[:300], made_by=actor, idempotency_key=idempotency_key)
        except IntegrityError:
            raise PaymentError(idempotency.CONFLICT)
        audit.record("withdrawal.made", request=request, user=actor, tenant=tenant, resource=w,
                     metadata={"reference": w.reference, "amount": str(amount), "currency": w.currency,
                               "method": method})
    return w, True


def reverse_withdrawal(*, request, actor, withdrawal: Withdrawal, reason: str) -> Withdrawal:
    if not reason.strip():
        raise PaymentError("Give a reason for reversing this withdrawal.")
    with transaction.atomic():
        w = Withdrawal.objects.select_for_update().get(pk=withdrawal.pk, tenant=actor.tenant)
        if w.status != Withdrawal.Status.COMPLETED:
            raise PaymentError("This withdrawal was already reversed.")
        w.status = Withdrawal.Status.REVERSED
        w.reversed_by, w.reversed_at, w.reversal_reason = actor, timezone.now(), reason.strip()[:300]
        w.save(update_fields=["status", "reversed_by", "reversed_at", "reversal_reason", "updated_at"])
        audit.record("withdrawal.reversed", request=request, user=actor, tenant=w.tenant, resource=w,
                     metadata={"reference": w.reference, "amount": str(w.amount), "reason": w.reversal_reason})
    return w
