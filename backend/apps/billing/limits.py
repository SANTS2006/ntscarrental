"""The limits of a company's subscription plan. No plan, or an empty limit, means unlimited.

A limit only stops something being added or switched back on: lowering a plan never removes what is there.
"""
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.tenants.models import Tenant

from .models import StoredFile

LABELS = {"vehicles": "vehicles", "branches": "branches", "staff": "staff accounts"}


def usage(tenant) -> dict:
    from apps.accounts.models import Role, User
    from apps.branches.models import Branch
    from apps.fleet.models import Vehicle

    return {
        "vehicles": Vehicle.objects.filter(tenant=tenant).exclude(status=Vehicle.Status.INACTIVE).count(),
        "branches": Branch.objects.filter(tenant=tenant, is_active=True).count(),
        "staff": User.objects.filter(tenant=tenant, is_active=True)
                             .exclude(role__in=[Role.CUSTOMER, Role.PLATFORM_ADMIN]).count(),
        "storage_bytes": StoredFile.objects.filter(tenant=tenant).aggregate(n=Sum("size"))["n"] or 0,
    }


def of_plan(plan) -> dict:
    return {key: getattr(plan, f"max_{key}", None) if plan else None for key in LABELS} | {
        "storage_mb": plan.storage_mb if plan else None}


def require_room(tenant, what: str) -> None:
    """Call inside a transaction, before adding one. The company row is locked so two requests cannot both fit."""
    locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
    limit = of_plan(locked.plan)[what]
    if limit is not None and usage(locked)[what] >= limit:
        raise ValidationError({"detail": f"Your plan allows {limit} {LABELS[what]}. Upgrade your plan to add more."})


def storage_exceeded(tenant, extra: int) -> bool:
    plan = Tenant.objects.get(pk=tenant.pk).plan
    if plan is None or plan.storage_mb is None:
        return False
    return usage(tenant)["storage_bytes"] + extra > plan.storage_mb * 1024 * 1024


def too_big_for(tenant, plan) -> list[str]:
    """What the company already has that would not fit in `plan`."""
    have, allowed = usage(tenant), of_plan(plan)
    return [f"{have[k]} {label} (the plan allows {allowed[k]})" for k, label in LABELS.items()
            if allowed[k] is not None and have[k] > allowed[k]]
