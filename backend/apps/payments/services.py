"""Payment processing. Money is only ever credited by `mark_succeeded`, which is idempotent and is reached only
from (a) a gateway webhook/reconcile that was independently re-verified with Monime, or (b) a cashier recording
an office payment. A customer's browser returning from the gateway never credits anything."""
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.email import send_templated
from apps.fleet.models import VehicleBlock
from apps.reservations import services as reservation_services
from apps.reservations.models import Reservation

from apps.core import idempotency
from . import gateway
from .models import CashierShift, Counter, Payment, Receipt, Refund

R = Reservation.Status
PAYABLE_STATES = {R.AWAITING_PAYMENT, R.PAYMENT_PROCESSING, R.PAYMENT_CONFIRMED, R.CONFIRMED, R.AWAITING_COLLECTION,
                  R.COLLECTED, R.ACTIVE, R.RETURN_PENDING, R.RETURNED, R.INSPECTION_COMPLETED, R.COMPLETED}
CENT = Decimal("0.01")


class PaymentError(ValueError):
    """User-facing rule violation (HTTP 400)."""


class GatewayUnavailable(Exception):
    """The payment provider cannot be used right now (HTTP 503)."""


def q(v) -> Decimal:
    return Decimal(v).quantize(CENT)


def rental_due(r: Reservation) -> Decimal:
    return max(r.total_amount + r.extra_charges - r.amount_paid, Decimal("0"))


def deposit_due(r: Reservation) -> Decimal:
    if r.status in (R.RETURNED, R.INSPECTION_COMPLETED, R.COMPLETED):
        return Decimal("0")
    return max(r.deposit_amount - r.deposit_paid, Decimal("0"))


def total_due(r: Reservation) -> Decimal:
    return rental_due(r) + deposit_due(r)


def allocate(r: Reservation, amount: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Rental first, then deposit. Returns (rental_part, deposit_part, excess)."""
    rental = min(amount, rental_due(r))
    deposit = min(amount - rental, deposit_due(r))
    return rental, deposit, amount - rental - deposit


def confirmation_threshold(r: Reservation) -> Decimal:
    pct = r.tenant.settings.booking_payment_percent
    return q((r.total_amount + r.deposit_amount) * pct / 100)


def new_payment_reference() -> str:
    return f"PAY-{timezone.now():%y%m%d}-{secrets.token_hex(4).upper()}"


def _validate_amount(r: Reservation, amount) -> Decimal:
    due = total_due(r)
    if due <= 0:
        raise PaymentError("Nothing is due on this reservation.")
    try:
        amount = q(amount) if amount is not None else due
    except Exception:
        raise PaymentError("Enter a valid amount.")
    if amount <= 0:
        raise PaymentError("The amount must be greater than zero.")
    if amount > due:
        raise PaymentError(f"The amount exceeds the balance due ({due}).")
    return amount


def _check_payable(r: Reservation) -> None:
    if r.status not in PAYABLE_STATES:
        raise PaymentError("This reservation cannot be paid (it may have expired or been cancelled).")
    if r.status in (R.AWAITING_PAYMENT, R.PAYMENT_PROCESSING) and r.hold_expires_at and r.hold_expires_at < timezone.now():
        raise PaymentError("This reservation expired. Please book again.")


def _extend_hold(r: Reservation) -> None:
    """Keep the vehicle held while the customer is on the gateway page, so a paid booking is never lost."""
    until = max(r.hold_expires_at or timezone.now(), timezone.now() + timedelta(minutes=settings.PAYMENT_GRACE_MINUTES))
    Reservation.objects.filter(pk=r.pk).update(hold_expires_at=until)
    VehicleBlock.objects.filter(reference_id=r.pk, released_at__isnull=True, kind=VehicleBlock.Kind.HOLD
                                ).update(expires_at=until)


# ------------------------------------------------------------------------------------------ online (Monime)
def initiate_online(*, request, reservation: Reservation, actor, amount=None) -> Payment:
    with gateway.tenant_credentials(reservation.tenant):  # the company's own Monime space when it has one
        return _initiate_online(request=request, reservation=reservation, actor=actor, amount=amount)


def _initiate_online(*, request, reservation: Reservation, actor, amount=None) -> Payment:
    if not gateway.is_configured():
        raise GatewayUnavailable("Online payments are not available right now.")
    with transaction.atomic():
        r = Reservation.objects.select_for_update().select_related("tenant__settings", "vehicle").get(pk=reservation.pk)
        _check_payable(r)
        amount = _validate_amount(r, amount)
        reuse = Payment.objects.filter(reservation=r, status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING],
                                       is_gateway=True, amount=amount).exclude(gateway_session_id="").first()
        if reuse:  # double click / retry: hand back the same checkout instead of creating another
            return reuse
        rental, deposit, _ = allocate(r, amount)
        payment = Payment.objects.create(
            tenant=r.tenant, reference=new_payment_reference(), reservation=r, customer=r.customer,
            method=Payment.Method.MONIME, is_gateway=True, currency=r.currency, amount=amount, rental_part=rental,
            deposit_part=deposit, recorded_by=actor if actor.pk != r.customer_id else None, branch=r.pickup_branch)
        _extend_hold(r)
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    account = f"{base}/rentals/{r.tenant.slug}/account"
    try:
        session = gateway.create_checkout_session(
            name=f"Booking {r.reference}", reference=payment.reference, amount=amount, currency=r.currency,
            description=f"{r.vehicle.name} rental {r.reference}", success_url=f"{account}?payment={payment.reference}",
            cancel_url=f"{account}?payment_cancelled={payment.reference}",
            metadata={"payment": payment.reference, "reservation": r.reference}, idempotency_key=payment.reference)
        redirect = session["redirectUrl"]
        session_id = session["id"]
    except (gateway.GatewayError, KeyError) as exc:
        Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.FAILED, failure_reason="gateway_error")
        audit.record("payment.initiation_failed", request=request, user=actor, tenant=r.tenant, resource=payment,
                     metadata={"error": str(exc)[:200]})
        raise GatewayUnavailable("Online payments are not available right now.") from exc
    with transaction.atomic():
        Payment.objects.filter(pk=payment.pk).update(gateway_session_id=session_id, redirect_url=redirect,
                                                     status=Payment.Status.PROCESSING)
        r2 = Reservation.objects.select_for_update().get(pk=r.pk)
        if r2.status == R.AWAITING_PAYMENT:
            reservation_services.transition(r2, R.PAYMENT_PROCESSING, by=actor, note=f"Payment {payment.reference} started")
    audit.record("payment.initiated", request=request, user=actor, tenant=r.tenant, branch=r.pickup_branch,
                 resource=payment, metadata={"amount": str(amount), "reservation": r.reference})
    payment.refresh_from_db()
    return payment


def _same_amount(stored: Decimal, given) -> bool:
    try:
        return stored == Decimal(str(given))
    except ArithmeticError:
        return False


# ------------------------------------------------------------------------------------------ offline (cashier)
def record_offline(*, request, reservation: Reservation, actor, amount, method, external_reference="", notes="",
                   idempotency_key="") -> tuple[Payment, bool]:
    if idempotency_key:
        existing = Payment.objects.filter(tenant=reservation.tenant, recorded_by=actor,
                                          idempotency_key=idempotency_key).first()
        if existing:
            if existing.reservation_id != reservation.pk or not _same_amount(existing.amount, amount):
                raise PaymentError(idempotency.CONFLICT)
            return existing, False
    with transaction.atomic():
        r = Reservation.objects.select_for_update().select_related("tenant__settings").get(pk=reservation.pk)
        _check_payable(r)
        amount = _validate_amount(r, amount)
        rental, deposit, _ = allocate(r, amount)
        shift = None
        if method == Payment.Method.CASH:  # cash goes into a drawer someone is accountable for
            from .shifts import open_shift_of

            shift = open_shift_of(actor)
            if shift is None and settings.REQUIRE_CASHIER_SHIFT and actor.role == "cashier":
                raise PaymentError("Open your cash shift before taking cash.")
            if shift is not None:
                CashierShift.objects.select_for_update().get(pk=shift.pk)  # cannot close while we record
        try:
            payment = Payment.objects.create(
                tenant=r.tenant, reference=new_payment_reference(), reservation=r, customer=r.customer, method=method,
                is_gateway=False, status=Payment.Status.PROCESSING, currency=r.currency, amount=amount,
                rental_part=rental, deposit_part=deposit, recorded_by=actor, branch=r.pickup_branch,
                external_reference=external_reference[:100], notes=notes[:300], idempotency_key=idempotency_key,
                shift=shift)
        except IntegrityError:
            raise PaymentError("This payment was already recorded.")
        _extend_hold(r)
    payment, created = complete_payment(payment.pk, request=request, actor=actor)
    return payment, created


# ------------------------------------------------------------------------------------------ completion
def _next_receipt_number(tenant) -> str:
    counter, _ = Counter.objects.select_for_update().get_or_create(tenant=tenant, name="receipt")
    counter.value += 1
    counter.save(update_fields=["value"])
    prefix = "".join(c for c in tenant.name.upper() if c.isalnum())[:3] or "RCT"
    return f"{prefix}-R-{timezone.now():%Y}-{counter.value:06d}"


def _receipt_content(p: Payment, r: Reservation) -> dict:
    t = r.tenant
    return {
        "company": {"name": t.name, "logo": t.logo, "address": t.address, "phone": t.contact_phone,
                    "email": t.contact_email},
        "branch": r.pickup_branch.name, "customer": {"name": r.customer.full_name, "email": r.customer.email},
        "reservation": r.reference, "vehicle": {"name": r.vehicle.name, "registration": r.vehicle.registration_number},
        "amount": str(p.amount), "currency": p.currency, "rental_part": str(p.rental_part),
        "deposit_part": str(p.deposit_part), "method": p.get_method_display(),
        "verified_by_gateway": p.is_gateway, "transaction_reference": p.reference,
        "external_reference": p.external_reference, "paid_at": p.paid_at.isoformat(),
        "remaining_balance": str(total_due(r)),
        "cashier": p.recorded_by.full_name if (p.recorded_by and not p.is_gateway) else None,
    }


def complete_payment(payment_id, *, request=None, actor=None) -> tuple[Payment, bool]:
    payment, created = mark_succeeded(payment_id, request=request, actor=actor)
    if created and hasattr(payment, "receipt"):
        send_receipt_email(payment.receipt)
    return payment, created


@transaction.atomic
def mark_succeeded(payment_id, *, request=None, actor=None) -> tuple[Payment, bool]:
    """Idempotent: a payment is credited exactly once however many webhooks/retries arrive."""
    p = Payment.objects.select_for_update().get(pk=payment_id)
    if p.status == Payment.Status.SUCCEEDED:
        return p, False
    r = (Reservation.objects.select_for_update().select_related("tenant__settings", "vehicle", "customer",
                                                                   "pickup_branch").get(pk=p.reservation_id))
    rental, deposit, excess = allocate(r, p.amount)
    late = r.status in (R.CANCELLED, R.REFUNDED) or r.status not in PAYABLE_STATES
    if late:  # money arrived for a reservation that no longer exists: keep the record, refund the customer
        rental, deposit, excess = Decimal("0"), Decimal("0"), p.amount
    p.status, p.paid_at = Payment.Status.SUCCEEDED, timezone.now()
    p.rental_part, p.deposit_part = rental, deposit
    p.save(update_fields=["status", "paid_at", "rental_part", "deposit_part", "updated_at"])
    if not late:
        r.amount_paid += rental
        r.deposit_paid += deposit
        r.save(update_fields=["amount_paid", "deposit_paid", "updated_at"])
        paid = r.amount_paid + r.deposit_paid
        if r.status in (R.AWAITING_PAYMENT, R.PAYMENT_PROCESSING):
            if paid >= confirmation_threshold(r):
                try:
                    reservation_services.confirm_reservation(r, by=actor, note=f"Payment {p.reference} verified")
                except reservation_services.ReservationError:
                    excess, late = p.amount, True  # hold was lost; refund everything below
                    r.amount_paid -= rental
                    r.deposit_paid -= deposit
                    r.save(update_fields=["amount_paid", "deposit_paid", "updated_at"])
                    Payment.objects.filter(pk=p.pk).update(rental_part=0, deposit_part=0)
            elif r.status == R.PAYMENT_PROCESSING:
                reservation_services.transition(r, R.AWAITING_PAYMENT, note="Partial payment received")
    r.refresh_from_db()
    p.refresh_from_db()
    if p.deposit_part > 0:
        from apps.rentals.deposits import record_collection  # local import: avoids an import cycle

        record_collection(p)
    if not Receipt.objects.filter(payment=p).exists() and (p.amount - excess) > 0:
        p.refresh_from_db()
        Receipt.objects.create(tenant=p.tenant, payment=p, number=_next_receipt_number(p.tenant),
                               content=_receipt_content(p, r))
    if excess > 0:
        Refund.objects.create(tenant=p.tenant, payment=p, amount=excess, system_generated=True,
                              reason="Payment received for an expired/cancelled reservation" if late
                              else "Overpayment")
    audit.record("payment.succeeded", request=request, user=actor, tenant=p.tenant, branch=r.pickup_branch,
                 resource=p, metadata={"amount": str(p.amount), "reservation": r.reference, "gateway": p.is_gateway})
    p.refresh_from_db()
    return p, True


def mark_failed(payment: Payment, reason: str) -> None:
    with transaction.atomic():
        p = Payment.objects.select_for_update().get(pk=payment.pk)
        if p.status == Payment.Status.SUCCEEDED:
            return  # never downgrade a verified payment
        p.status, p.failure_reason = Payment.Status.FAILED, reason[:200]
        p.save(update_fields=["status", "failure_reason", "updated_at"])
        r = Reservation.objects.select_for_update().get(pk=p.reservation_id)
        still_processing = Payment.objects.filter(reservation=r, status=Payment.Status.PROCESSING).exists()
        if r.status == R.PAYMENT_PROCESSING and not still_processing:
            reservation_services.transition(r, R.AWAITING_PAYMENT, note=f"Payment {p.reference} {reason}")
        audit.record("payment.failed", tenant=p.tenant, resource=p, metadata={"reason": reason[:200]})
    send_templated(to=p.customer.email, tenant=p.tenant, subject="Payment not completed",
                   heading="Your payment was not completed",
                   paragraphs=[f"Payment {p.reference} for reservation {r.reference} did not go through. "
                               "You can try again while your reservation is still held."],
                   dedupe_key=f"payment-failed:{p.pk}")


def apply_session(payment: Payment, session: dict, *, request=None) -> str:
    """Decide from an independently fetched Monime session. Returns the outcome label."""
    status = session.get("status")
    if session.get("reference") != payment.reference or session.get("id") != payment.gateway_session_id:
        return "mismatch"  # never trust a session that is not exactly ours
    if status == "completed":
        mark = complete_payment(payment.pk, request=request)
        return "succeeded" if mark[1] else "already_succeeded"
    if status in ("cancelled", "expired"):
        mark_failed(payment, status)
        return status
    return "pending"


def reconcile_pending(min_age_minutes: int = 5) -> int:
    """Safety net for lost webhooks: ask Monime about stale unfinished payments."""
    cutoff = timezone.now() - timedelta(minutes=min_age_minutes)
    n = 0
    for p in Payment.objects.filter(is_gateway=True, status=Payment.Status.PROCESSING, created_at__lt=cutoff
                                    ).exclude(gateway_session_id="")[:100]:
        try:
            with gateway.tenant_credentials(p.tenant):
                if not gateway.is_configured():
                    continue
                apply_session(p, gateway.get_checkout_session(p.gateway_session_id))
            n += 1
        except gateway.GatewayError:
            continue
    return n


def send_receipt_email(receipt: Receipt) -> None:
    c = receipt.content
    send_templated(
        to=c["customer"]["email"], tenant=receipt.tenant, subject=f"Receipt {receipt.number}",
        heading=f"Payment received: {c['currency']} {c['amount']}",
        paragraphs=[f"Receipt: {receipt.number}", f"Reservation: {c['reservation']}", f"Vehicle: {c['vehicle']['name']}",
                    f"Method: {c['method']}", f"Reference: {c['transaction_reference']}",
                    f"Remaining balance: {c['currency']} {c['remaining_balance']}"],
        dedupe_key=f"receipt:{receipt.pk}")
    Receipt.objects.filter(pk=receipt.pk).update(emailed_at=timezone.now())


# ------------------------------------------------------------------------------------------ refunds
def _refundable(p: Payment) -> Decimal:
    pending = sum((r.amount for r in p.refunds.filter(status__in=[Refund.Status.REQUESTED, Refund.Status.APPROVED])),
                  Decimal("0"))
    return p.amount - p.refunded_amount - pending


def request_refund(*, request, actor, payment: Payment, amount, reason: str, idempotency_key="") -> Refund:
    if idempotency_key:
        existing = Refund.objects.filter(tenant=payment.tenant, requested_by=actor, idempotency_key=idempotency_key).first()
        if existing:
            if existing.payment_id != payment.pk or not _same_amount(existing.amount, amount):
                raise PaymentError(idempotency.CONFLICT)
            return existing
    with transaction.atomic():
        p = Payment.objects.select_for_update().get(pk=payment.pk)
        if p.status != Payment.Status.SUCCEEDED:
            raise PaymentError("Only successful payments can be refunded.")
        amount = q(amount)
        from apps.rentals.deposits import refundable_for_reservation

        limit = min(_refundable(p), refundable_for_reservation(p))  # deducted deposit money cannot be refunded
        if amount <= 0 or amount > limit:
            raise PaymentError(f"The refund must be between 0.01 and {max(limit, 0)}.")
        if not reason.strip():
            raise PaymentError("Give a reason for the refund.")
        refund = Refund.objects.create(tenant=p.tenant, payment=p, amount=amount, reason=reason.strip()[:300],
                                       requested_by=actor, idempotency_key=idempotency_key)
    audit.record("refund.requested", request=request, user=actor, tenant=p.tenant, resource=refund,
                 metadata={"amount": str(amount)})
    return refund


def decide_refund(*, request, actor, refund: Refund, approve: bool) -> Refund:
    with transaction.atomic():
        rf = Refund.objects.select_for_update().get(pk=refund.pk)
        if rf.status != Refund.Status.REQUESTED:
            raise PaymentError("This refund has already been decided.")
        if approve and rf.requested_by_id == actor.pk and actor.role != "company_admin":
            raise PaymentError("A different person must approve your refund request.")
        rf.status = Refund.Status.APPROVED if approve else Refund.Status.REJECTED
        rf.decided_by = actor
        rf.save(update_fields=["status", "decided_by", "updated_at"])
    audit.record("refund.approved" if approve else "refund.rejected", request=request, user=actor, tenant=rf.tenant,
                 resource=rf)
    return rf


def process_refund(*, request, actor, refund: Refund, external_reference: str) -> Refund:
    """Records that the money was returned to the customer. Monime documents no refund API, so the payout itself
    (mobile money, bank, cash) is done outside the platform and its reference is recorded here."""
    if not external_reference.strip():
        raise PaymentError("Enter the reference of the payout that returned the money.")
    with transaction.atomic():
        rf = Refund.objects.select_for_update().get(pk=refund.pk)
        if rf.status != Refund.Status.APPROVED:
            raise PaymentError("Only approved refunds can be marked as processed.")
        p = Payment.objects.select_for_update().get(pk=rf.payment_id)
        r = Reservation.objects.select_for_update().get(pk=p.reservation_id)
        rf.status, rf.processed_by, rf.external_reference = Refund.Status.PROCESSED, actor, external_reference[:100]
        rf.save(update_fields=["status", "processed_by", "external_reference", "updated_at"])
        from apps.rentals import deposits

        # Money never applied to the booking (overpayment / late payment) is returned first and must not touch
        # the deposit or rental balances.
        unapplied = max(p.amount - p.rental_part - p.deposit_part - p.refunded_amount, Decimal("0"))
        applied = rf.amount - min(rf.amount, unapplied)
        p.refunded_amount += rf.amount
        p.save(update_fields=["refunded_amount", "updated_at"])
        take_deposit = min(applied, r.deposit_paid, max(deposits.balance(r), Decimal("0")))
        if take_deposit > 0:
            deposits.record_refund(r, p, take_deposit, rf.reason, actor)
        rf.rental_portion = max(min(applied - take_deposit, r.amount_paid), Decimal("0"))
        rf.save(update_fields=["rental_portion", "updated_at"])
        r.deposit_paid -= take_deposit
        r.amount_paid = max(r.amount_paid - (applied - take_deposit), Decimal("0"))
        r.save(update_fields=["amount_paid", "deposit_paid", "updated_at"])
        if r.status == R.CANCELLED and r.amount_paid == 0 and r.deposit_paid == 0:
            reservation_services.transition(r, R.REFUNDED, by=actor, note="Refund processed")
    audit.record("refund.processed", request=request, user=actor, tenant=rf.tenant, resource=rf,
                 metadata={"amount": str(rf.amount)})
    send_templated(to=p.customer.email, tenant=p.tenant, subject="Refund processed", heading="Your refund was sent",
                   paragraphs=[f"{p.currency} {rf.amount} was refunded for reservation {r.reference}.",
                               f"Reference: {rf.external_reference}"], dedupe_key=f"refund:{rf.pk}")
    return rf


def refund_on_cancellation(reservation: Reservation) -> None:
    """A paid reservation that is cancelled gets refund requests for what was paid (policy rules come later)."""
    for p in Payment.objects.filter(reservation=reservation, status=Payment.Status.SUCCEEDED):
        remaining = _refundable(p) if (p.rental_part + p.deposit_part) > 0 else Decimal("0")
        remaining = min(remaining, p.rental_part + p.deposit_part - p.refunded_amount)
        if remaining > 0:
            Refund.objects.create(tenant=p.tenant, payment=p, amount=remaining, system_generated=True,
                                  reason="Reservation cancelled")
