"""The platform's own money: subscription payments received, less what the platform has withdrawn.

A company's rental money and withdrawals live in apps.payments and are never mixed with this.
"""
import secrets
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit
from apps.core import idempotency
from apps.tenants.models import PlatformSettings

from .models import PlatformWithdrawal, SubscriptionInvoice

CENT = Decimal("0.01")
METHODS = ("bank", "mobile_money", "cash", "other")


class RevenueError(ValueError):
    """User-facing rule violation (HTTP 400)."""


def _sum(qs) -> Decimal:
    return qs.aggregate(t=Sum("amount"))["t"] or Decimal("0.00")


def balance() -> dict:
    currency = PlatformSettings.load().default_currency
    received = _sum(SubscriptionInvoice.objects.filter(status=SubscriptionInvoice.Status.PAID, currency=currency))
    done = _sum(PlatformWithdrawal.objects.filter(status=PlatformWithdrawal.Status.COMPLETED, currency=currency))
    return {"currency": currency, "received": received, "withdrawn": done, "available": received - done}


def withdraw(*, request, actor, amount, method, destination, external_reference="", purpose="", idempotency_key=""):
    try:
        amount = Decimal(str(amount)).quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        raise RevenueError("Enter a valid amount.")
    if amount <= 0:
        raise RevenueError("The amount must be more than zero.")
    if method not in METHODS:
        raise RevenueError("Choose how the money was paid out.")
    if not str(destination).strip():
        raise RevenueError("Say where the money went.")
    if idempotency_key:
        old = PlatformWithdrawal.objects.filter(made_by=actor, idempotency_key=idempotency_key).first()
        if old:
            if old.amount != amount:
                raise RevenueError(idempotency.CONFLICT)
            return old, False
    with transaction.atomic():
        PlatformSettings.objects.select_for_update().get(pk=PlatformSettings.load().pk)  # one withdrawal at a time
        b = balance()
        if amount > b["available"]:
            raise RevenueError(f"Only {b['currency']} {b['available']} is available to withdraw.")
        try:
            w = PlatformWithdrawal.objects.create(
                reference=f"PWD-{timezone.now():%Y%m%d}-{secrets.token_hex(3).upper()}", currency=b["currency"],
                amount=amount, balance_before=b["available"], balance_after=b["available"] - amount, method=method,
                destination=str(destination).strip()[:150], external_reference=str(external_reference)[:100],
                purpose=str(purpose)[:300], made_by=actor, idempotency_key=idempotency_key)
        except IntegrityError:
            raise RevenueError(idempotency.CONFLICT)
        audit.record("platform.withdrawal.made", request=request, user=actor, resource=w,
                     metadata={"reference": w.reference, "amount": str(amount), "currency": w.currency})
    return w, True


def reverse(*, request, actor, withdrawal, reason):
    if not str(reason).strip():
        raise RevenueError("Give a reason for reversing this withdrawal.")
    with transaction.atomic():
        w = PlatformWithdrawal.objects.select_for_update().get(pk=withdrawal.pk)
        if w.status != PlatformWithdrawal.Status.COMPLETED:
            raise RevenueError("This withdrawal was already reversed.")
        w.status, w.reversed_by, w.reversed_at = PlatformWithdrawal.Status.REVERSED, actor, timezone.now()
        w.reversal_reason = str(reason).strip()[:300]
        w.save(update_fields=["status", "reversed_by", "reversed_at", "reversal_reason", "updated_at"])
        audit.record("platform.withdrawal.reversed", request=request, user=actor, resource=w,
                     metadata={"reference": w.reference, "amount": str(w.amount), "reason": w.reversal_reason})
    return w
