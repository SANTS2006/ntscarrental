"""Subscription invoices. An invoice is paid only by (a) a Monime checkout re-fetched from Monime and found
completed, or (b) the platform administrator recording money received. A browser returning from the checkout
page pays nothing."""
import calendar
import secrets
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.accounts.roles import holding
from apps.audit import services as audit
from apps.core.email import platform_name, send_templated
from apps.payments import gateway
from apps.tenants.models import SubscriptionPlan, Tenant

from . import limits
from .models import SubscriptionCheckout, SubscriptionInvoice

Invoice = SubscriptionInvoice
RENEW_AHEAD_DAYS = 7
MONTHS = {SubscriptionPlan.Period.MONTHLY: 1, SubscriptionPlan.Period.ANNUAL: 12}


class BillingError(ValueError):
    """User-facing rule violation (HTTP 400)."""


class Unavailable(Exception):
    """Online payment cannot be started right now."""


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def self_service(plan) -> bool:
    """Plans a company can buy by itself; free, trial and custom plans are arranged by the platform."""
    return bool(plan and plan.is_active and plan.price > 0 and plan.billing_period in MONTHS)


def paid_through(tenant) -> date | None:
    """Last day paid for on the company's current plan."""
    if tenant.plan_id is None:
        return None
    latest = (Invoice.objects.filter(tenant=tenant, status=Invoice.Status.PAID, plan_id=tenant.plan_id)
              .order_by("-period_end").first())
    return latest.period_end if latest else None


def state(tenant) -> str:
    """none (no plan), free (nothing to pay), paid, or unpaid."""
    plan = tenant.plan
    if plan is None:
        return "none"
    if plan.price <= 0:
        return "free"
    until = paid_through(tenant)
    return "paid" if until and until >= timezone.localdate() else "unpaid"


@transaction.atomic
def open_invoice(*, tenant: Tenant, plan, months: int, amount=None, notes: str = "", actor=None, request=None,
                 due: date | None = None) -> Invoice:
    """The company's one open invoice for this plan and length, replacing any other open one."""
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    amount = plan.price if amount is None else amount
    if amount <= 0:
        raise BillingError("There is nothing to pay for this plan.")
    current = Invoice.objects.filter(tenant=tenant, status=Invoice.Status.OPEN).first()
    if current:
        if (current.plan_id, current.months, current.amount, current.currency) == (plan.pk, months, amount, plan.currency):
            return current
        current.status = Invoice.Status.VOID
        current.save(update_fields=["status", "updated_at"])
    today = timezone.localdate()
    invoice = Invoice.objects.create(
        number=f"SUB-{today:%y%m%d}-{secrets.token_hex(4).upper()}", tenant=tenant, plan=plan, plan_name=plan.name,
        months=months, amount=amount, currency=plan.currency, due_date=due or today, notes=notes[:300])
    audit.record("subscription.invoiced", request=request, user=actor, tenant=tenant, resource=invoice,
                 metadata={"number": invoice.number, "amount": str(amount), "plan": plan.code})
    return invoice


def proration(tenant, plan) -> dict:
    """What switching to `plan` now costs. Unused paid time on the current plan is credited, by the day, against
    the new plan; a plan that costs no more than that credit starts when the paid time ends, not before."""
    from decimal import ROUND_HALF_UP, Decimal

    full = plan.price
    today = timezone.localdate()
    last = (Invoice.objects.filter(tenant=tenant, status=Invoice.Status.PAID, plan_id=tenant.plan_id)
            .order_by("-period_end").first()) if tenant.plan_id and tenant.plan_id != plan.pk else None
    if not last or not last.period_end or last.period_end < today or last.currency != plan.currency:
        return {"credit": Decimal("0.00"), "amount": full, "full_price": full, "switch_after": None, "days_left": 0}
    days_total = (last.period_end - last.period_start).days + 1
    days_left = (last.period_end - today).days + 1
    credit = (last.amount * Decimal(days_left) / Decimal(days_total)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    amount = full - credit
    return {"credit": credit, "amount": amount if amount > 0 else Decimal("0.00"), "full_price": full,
            "switch_after": last.period_end if amount <= 0 else None, "days_left": days_left}


def start_checkout(*, request, tenant: Tenant, plan) -> SubscriptionCheckout:
    if not self_service(plan):
        raise BillingError("This plan cannot be bought online. Contact the platform.")
    too_big = limits.too_big_for(tenant, plan)
    if too_big:
        raise BillingError("This plan is too small for what you have now: " + "; ".join(too_big) + ".")
    if not gateway.is_configured():
        raise Unavailable("Online payments are not available right now. Contact the platform to pay another way.")
    cost = proration(tenant, plan)
    if cost["amount"] <= 0:
        raise BillingError(f"Your current plan is paid until {cost['switch_after']:%d %B %Y}, which is worth more than "
                           f"the {plan.name} plan. Choose it when that time ends: nothing is lost until then.")
    note = f"Credit for unused time on your previous plan: {plan.currency} {cost['credit']}." if cost["credit"] else ""
    invoice = open_invoice(tenant=tenant, plan=plan, months=MONTHS[plan.billing_period], actor=request.user,
                           request=request, amount=cost["amount"], notes=note)
    waiting = invoice.checkouts.filter(status=SubscriptionCheckout.Status.PENDING).exclude(redirect_url="").first()
    if waiting:  # double click or retry: the same checkout, never a second one
        return waiting
    checkout = SubscriptionCheckout.objects.create(invoice=invoice,
                                                   reference=f"{invoice.number}-{secrets.token_hex(2).upper()}")
    back = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/company/billing"
    try:
        session = gateway.create_checkout_session(
            name=f"{platform_name()} {plan.name} plan", reference=checkout.reference, amount=invoice.amount,
            currency=invoice.currency, description=f"Subscription invoice {invoice.number}",
            success_url=f"{back}?checkout=returned", cancel_url=f"{back}?checkout=cancelled",
            metadata={"invoice": invoice.number}, idempotency_key=checkout.reference)
        checkout.session_id, checkout.redirect_url = session["id"], session["redirectUrl"]
    except (gateway.GatewayError, KeyError) as exc:
        checkout.status = SubscriptionCheckout.Status.FAILED
        checkout.save(update_fields=["status", "updated_at"])
        audit.record("subscription.checkout_failed", request=request, tenant=tenant, resource=invoice,
                     metadata={"error": str(exc)[:200]})
        raise Unavailable("Online payments are not available right now.") from exc
    checkout.save(update_fields=["session_id", "redirect_url", "updated_at"])
    return checkout


def mark_paid(invoice_id, *, method: str, external_reference: str = "", actor=None, request=None) -> tuple[Invoice, bool]:
    """Idempotent: an invoice buys its time exactly once however often this is called."""
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
        if invoice.status == Invoice.Status.PAID:
            return invoice, False
        tenant = Tenant.objects.select_for_update().get(pk=invoice.tenant_id)
        today = timezone.localdate()
        until = paid_through(tenant) if tenant.plan_id == invoice.plan_id else None
        start = until + timedelta(days=1) if until and until >= today else today
        invoice.status, invoice.paid_at, invoice.method = Invoice.Status.PAID, timezone.now(), method
        invoice.external_reference, invoice.recorded_by = external_reference[:100], actor
        invoice.period_start = start
        invoice.period_end = add_months(start, invoice.months) - timedelta(days=1)
        invoice.save()
        tenant.plan = invoice.plan
        if tenant.status == Tenant.Status.TRIAL:  # a manual suspension is never lifted by a payment
            tenant.status = Tenant.Status.ACTIVE
        tenant.save(update_fields=["plan", "status", "updated_at"])
        audit.record("subscription.paid", request=request, user=actor, tenant=tenant, resource=invoice,
                     metadata={"number": invoice.number, "amount": str(invoice.amount), "method": method})
        from apps.tenants import lifecycle

        lifecycle.reactivate_after_payment(tenant)  # only a suspension caused by the unpaid plan is lifted
    _email_admins(invoice, subject=f"Payment received for invoice {invoice.number}", heading="Your plan is paid",
                  lines=[f"{invoice.currency} {invoice.amount} for the {invoice.plan_name} plan.",
                         f"Paid from {invoice.period_start:%d %B %Y} to {invoice.period_end:%d %B %Y}."],
                  key=f"sub-paid:{invoice.pk}")
    return invoice, True


def apply_session(checkout: SubscriptionCheckout, session: dict, *, request=None) -> str:
    if session.get("reference") != checkout.reference or session.get("id") != checkout.session_id:
        return "mismatch"
    status = session.get("status")
    if status == "completed":
        _, first = mark_paid(checkout.invoice_id, method=Invoice.Method.MONIME,
                             external_reference=checkout.reference, request=request)
        SubscriptionCheckout.objects.filter(pk=checkout.pk).update(status=SubscriptionCheckout.Status.COMPLETED)
        return "succeeded" if first else "already_succeeded"
    if status in ("cancelled", "expired"):
        SubscriptionCheckout.objects.filter(pk=checkout.pk, status=SubscriptionCheckout.Status.PENDING).update(
            status=SubscriptionCheckout.Status.FAILED)
        return status
    return "pending"


def reconcile_pending(min_age_minutes: int = 5) -> int:
    """Safety net for lost webhooks."""
    if not gateway.is_configured():
        return 0
    cutoff = timezone.now() - timedelta(minutes=min_age_minutes)
    n = 0
    for checkout in SubscriptionCheckout.objects.filter(
            status=SubscriptionCheckout.Status.PENDING, created_at__lt=cutoff).exclude(session_id="")[:100]:
        try:
            apply_session(checkout, gateway.get_checkout_session(checkout.session_id))
            n += 1
        except gateway.GatewayError:
            continue
    return n


def _email_admins(invoice: Invoice, *, subject: str, heading: str, lines: list[str], key: str) -> None:
    for user in User.objects.filter(holding(Role.COMPANY_ADMIN), tenant_id=invoice.tenant_id, is_active=True).distinct():
        send_templated(to=user.email, subject=subject, heading=heading, paragraphs=lines,
                       dedupe_key=f"{key}:{user.pk}", link="/company/billing", link_label="Open billing")


def send_renewals() -> int:
    """Raise the next invoice a week before a paid period ends. Suspending an unpaid company is a separate hourly job (tenants.lifecycle.suspend_unpaid)."""
    today = timezone.localdate()
    n = 0
    for tenant in Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES, plan__isnull=False).select_related("plan"):
        until = paid_through(tenant)
        if not self_service(tenant.plan) or until is None or until > today + timedelta(days=RENEW_AHEAD_DAYS):
            continue
        if Invoice.objects.filter(tenant=tenant, status=Invoice.Status.OPEN).exists():
            continue
        invoice = open_invoice(tenant=tenant, plan=tenant.plan, months=MONTHS[tenant.plan.billing_period],
                               due=max(until + timedelta(days=1), today))
        _email_admins(invoice, subject=f"Your plan renews: invoice {invoice.number}", heading="Time to renew your plan",
                      lines=[f"{invoice.currency} {invoice.amount} for the {invoice.plan_name} plan.",
                             f"Your paid time ends on {until:%d %B %Y}."], key=f"sub-renewal:{invoice.pk}")
        n += 1
    return n
