"""Plan and company lifecycle rules for the platform administrator.

Plans: price changes are written to PlanPriceHistory and never overwrite what happened before; invoices keep the
amount they were issued with, so a new price only reaches a company when its next invoice is made. A plan that has
ever been used is archived, never deleted. Companies: suspension and deletion are reversible, keep every record and
always say who did it and why.
"""
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.billing import limits
from apps.billing.models import SubscriptionInvoice

from .models import CompanyStatusHistory, PlanPriceHistory, SubscriptionPlan, Tenant

PRICE_FIELDS = ("price", "currency", "billing_period")


def subscribers(plan) -> int:
    return Tenant.objects.filter(plan=plan).exclude(status=Tenant.Status.DELETED).count()


def usage_counts(plan) -> dict:
    return {"subscribers": Tenant.objects.filter(plan=plan).count(),
            "invoices": SubscriptionInvoice.objects.filter(plan=plan).count()}


@transaction.atomic
def record_price_change(*, request, plan, before: dict, reason: str, effective: date | None):
    PlanPriceHistory.objects.create(
        plan=plan, previous_price=before["price"], new_price=plan.price, previous_currency=before["currency"],
        new_currency=plan.currency, previous_period=before["billing_period"], new_period=plan.billing_period,
        effective_date=effective or timezone.localdate(), reason=reason[:300], changed_by=request.user,
        subscribers_at_change=subscribers(plan))
    audit.record("plan.price_changed", request=request, resource=plan, before={k: str(v) for k, v in before.items()},
                 after={k: str(getattr(plan, k)) for k in PRICE_FIELDS}, metadata={"reason": reason[:300]})


def archive(*, request, plan):
    if plan.archived_at:
        raise ValidationError({"detail": "This plan is already archived."})
    plan.is_active, plan.archived_at = False, timezone.now()
    plan.save(update_fields=["is_active", "archived_at", "updated_at"])
    audit.record("plan.archived", request=request, resource=plan, metadata={"subscribers": subscribers(plan)})
    return plan


def restore(*, request, plan):
    if not plan.archived_at:
        raise ValidationError({"detail": "This plan is not archived."})
    plan.archived_at = None
    plan.save(update_fields=["archived_at", "updated_at"])  # stays inactive until it is switched on on purpose
    audit.record("plan.restored", request=request, resource=plan)
    return plan


def delete_plan(*, request, plan):
    used = usage_counts(plan)
    if used["subscribers"] or used["invoices"] or plan.price_history.exists():
        raise ValidationError({"detail": "This plan has subscribers, invoices or a price history, so it cannot be "
                                         "deleted. Archive it instead: nothing is lost and no one can pick it.",
                               "usage": used})
    audit.record("plan.deleted", request=request, resource=plan, metadata={"code": plan.code, "name": plan.name})
    plan.delete()


def migration_preview(old, new) -> dict:
    rows, blocked = [], 0
    for t in Tenant.objects.filter(plan=old).exclude(status=Tenant.Status.DELETED):
        too_big = limits.too_big_for(t, new)
        blocked += bool(too_big)
        rows.append({"id": str(t.pk), "name": t.name, "status": t.status, "blockers": too_big})
    return {"from": old.name, "to": new.name, "old_price": str(old.price), "new_price": str(new.price),
            "old_currency": old.currency, "new_currency": new.currency, "tenants": rows, "blocked": blocked,
            "limits": {"old": limits.of_plan(old), "new": limits.of_plan(new)}}


@transaction.atomic
def migrate(*, request, old, new):
    if old.pk == new.pk:
        raise ValidationError({"detail": "Choose a different plan to move companies to."})
    if new.archived_at or not new.is_active:
        raise ValidationError({"detail": "Companies can only be moved to an active plan."})
    preview = migration_preview(old, new)
    if preview["blocked"]:
        raise ValidationError({"detail": "Some companies have more than the new plan allows. Nothing was moved.",
                               "preview": preview})
    moved = Tenant.objects.select_for_update().filter(plan=old).exclude(status=Tenant.Status.DELETED)
    ids = list(moved.values_list("pk", flat=True))
    moved.update(plan=new)
    audit.record("plan.migrated", request=request, resource=old,
                 metadata={"from": old.code, "to": new.code, "companies": len(ids)})
    return len(ids)


def stats(plan) -> dict:
    paid = SubscriptionInvoice.objects.filter(plan=plan, status=SubscriptionInvoice.Status.PAID)
    by = Tenant.objects.filter(plan=plan).aggregate(
        total=Count("pk"), trial=Count("pk", filter=Q(status=Tenant.Status.TRIAL)),
        active=Count("pk", filter=Q(status=Tenant.Status.ACTIVE)),
        suspended=Count("pk", filter=Q(status=Tenant.Status.SUSPENDED)))
    return {**by, "paid_invoices": paid.count(), "revenue": str(paid.aggregate(t=Sum("amount"))["t"] or 0),
            "currency": plan.currency}


# ------------------------------------------------------------------------------------------------- companies
@transaction.atomic
def change_company_status(*, request, tenant, status: str, reason: str = ""):
    tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
    before = tenant.status
    reason = reason.strip()
    if status in (Tenant.Status.SUSPENDED, Tenant.Status.DELETED) and not reason:
        raise ValidationError({"reason": "Give a reason."})
    allowed = {
        Tenant.Status.SUSPENDED: {Tenant.Status.TRIAL, Tenant.Status.ACTIVE},
        Tenant.Status.ACTIVE: {Tenant.Status.SUSPENDED, Tenant.Status.TRIAL},
        Tenant.Status.DELETED: {Tenant.Status.TRIAL, Tenant.Status.ACTIVE, Tenant.Status.SUSPENDED},
    }
    if status == "restore":
        if before != Tenant.Status.DELETED:
            raise ValidationError({"detail": "Only a deleted company can be restored."})
        status = Tenant.Status.SUSPENDED  # comes back suspended: activate it once it has been checked
    elif before not in allowed.get(status, set()):
        raise ValidationError({"detail": f"A {before} company cannot be made {status}."})
    if status == Tenant.Status.ACTIVE and before == Tenant.Status.SUSPENDED:
        status = _resume_status(tenant)  # a manual activation never overrides an unpaid or expired subscription
    tenant.status, tenant.status_reason, tenant.status_changed_at = status, reason[:300], timezone.now()
    tenant.suspension_kind = "manual" if status == Tenant.Status.SUSPENDED else ""
    tenant.save(update_fields=["status", "status_reason", "status_changed_at", "suspension_kind", "updated_at"])
    CompanyStatusHistory.objects.create(tenant=tenant, previous_status=before, new_status=status, reason=reason[:300],
                                        changed_by=request.user)
    audit.record(f"tenant.{status}", request=request, tenant=tenant, resource=tenant,
                 before={"status": before}, after={"status": status}, metadata={"reason": reason[:300]})
    return tenant


TRIAL_DAYS_DEFAULT = 14
GRACE_DAYS = 3  # after a paid period ends, before the company is suspended


def trial_ends(tenant):
    days = tenant.plan.trial_days if tenant.plan and tenant.plan.trial_days else TRIAL_DAYS_DEFAULT
    return tenant.created_at + timedelta(days=days)


def _has_paid(tenant) -> bool:
    return SubscriptionInvoice.objects.filter(tenant=tenant, status=SubscriptionInvoice.Status.PAID).exists()


def _resume_status(tenant) -> str:
    """The status a suspended company may go back to, or an error when the plan is not paid."""
    from apps.billing import services as billing

    if not tenant.plan or tenant.plan.price <= 0:
        return Tenant.Status.ACTIVE
    if not _has_paid(tenant):
        if timezone.now() <= trial_ends(tenant):
            return Tenant.Status.TRIAL
        raise ValidationError({"detail": "The free trial has ended and the plan is not paid, so this company cannot "
                                         "be activated yet. It is reactivated when the plan is paid."})
    if billing.state(tenant) == "unpaid":
        raise ValidationError({"detail": "The plan is not paid up, so this company cannot be activated yet. It is "
                                         "reactivated when the plan is paid."})
    return Tenant.Status.ACTIVE


@transaction.atomic
def _auto_change(tenant, status: str, reason: str, kind: str):
    tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
    before = tenant.status
    tenant.status, tenant.status_reason, tenant.status_changed_at = status, reason, timezone.now()
    tenant.suspension_kind = kind
    tenant.save(update_fields=["status", "status_reason", "status_changed_at", "suspension_kind", "updated_at"])
    CompanyStatusHistory.objects.create(tenant=tenant, previous_status=before, new_status=status, reason=reason)
    audit.record(f"tenant.{status}", tenant=tenant, resource=tenant, before={"status": before},
                 after={"status": status}, metadata={"reason": reason, "automatic": True})


def reactivate_after_payment(tenant):
    """Called when an invoice is paid: lifts only a suspension that was caused by the unpaid plan."""
    if tenant.status == Tenant.Status.SUSPENDED and tenant.suspension_kind == "subscription":
        _auto_change(tenant, Tenant.Status.ACTIVE, "Plan paid", "")


def suspend_unpaid() -> int:
    """Daily job, safe to repeat: suspends companies whose trial ended unpaid or whose paid time ran out."""
    from apps.billing import services as billing

    now, today, n = timezone.now(), timezone.localdate(), 0
    for t in Tenant.objects.filter(status__in=Tenant.LIVE_STATUSES, plan__isnull=False).select_related("plan"):
        if not billing.self_service(t.plan):
            continue  # free, custom and withdrawn plans are arranged by the platform
        if not _has_paid(t):
            due = t.status == Tenant.Status.TRIAL and now > trial_ends(t)
            reason = "Free trial ended without payment"
        else:
            until = billing.paid_through(t)
            due = until is not None and until + timedelta(days=GRACE_DAYS) < today
            reason = "Subscription not paid"
        if due:
            _auto_change(t, Tenant.Status.SUSPENDED, reason, "subscription")
            n += 1
    return n
