"""Staff who hold more than one role.

`User.role` and `User.branch` (with the staff profile's extra permissions) are always the role IN USE, so every
permission check in the system already sees that role and nothing else. The roles a person holds but is not using
wait in RoleAssignment and grant nothing. Switching swaps one for the other.
"""
import copy

from django.db import transaction
from django.db.models import Q

from apps.audit import services as audit

from .models import BRANCH_RESTRICTED_ROLES, Role, RoleAssignment, User


def holding(*roles) -> Q:
    """Users who hold any of these roles, in use or not. Use with `.distinct()`."""
    return Q(role__in=roles) | Q(other_roles__role__in=roles)


def holds(user, role: str) -> bool:
    return user.role == role or RoleAssignment.objects.filter(user=user, role=role).exists()


def _extras(user) -> list[str]:
    profile = getattr(user, "staff_profile", None)
    return list(profile.extra_permissions) if profile is not None else []


def held(user) -> list[dict]:
    """Every role the person holds, the one in use first."""
    if user.role in (Role.CUSTOMER, Role.PLATFORM_ADMIN):
        return []
    rows = list(user.other_roles.select_related("branch").order_by("role"))
    current = [{"role": user.role, "branch": user.branch, "extra_permissions": _extras(user), "active": True}]
    return current + [{"role": r.role, "branch": r.branch, "extra_permissions": r.extra_permissions,
                       "active": False} for r in rows]


def as_each(user):
    """The user, then a throwaway copy of them as each other role they hold.

    Only for work the system does on their behalf, such as emailing a report they asked for. Never save a copy and
    never use one to authorise a request.
    """
    yield user
    for row in user.other_roles.select_related("branch"):
        view = copy.copy(user)
        view._state = copy.copy(user._state)
        view._state.fields_cache = dict(user._state.fields_cache)
        view.role, view.branch = row.role, row.branch
        profile = getattr(user, "staff_profile", None)
        if profile is not None:
            stand_in = copy.copy(profile)
            stand_in.extra_permissions = row.extra_permissions
            view._state.fields_cache["staff_profile"] = stand_in
        yield view


def _use(user, role: str, branch, extra_permissions: list) -> None:
    from apps.staff.models import StaffProfile

    user.role, user.branch = role, branch
    user.save(update_fields=["role", "branch", "updated_at"])
    profile, _ = StaffProfile.objects.get_or_create(user=user, defaults={"tenant": user.tenant})
    profile.extra_permissions = extra_permissions
    profile.save(update_fields=["extra_permissions", "updated_at"])
    user.staff_profile = profile


@transaction.atomic
def switch(user_id, role: str, *, request) -> User | None:
    """Start using another held role. None when the person does not hold it."""
    user = User.objects.select_for_update().get(pk=user_id)
    if role == user.role:
        return user
    row = RoleAssignment.objects.filter(user=user, role=role).select_related("branch").first()
    if row is None or user.tenant is None:
        return None
    before = user.role
    RoleAssignment.objects.update_or_create(
        user=user, role=user.role, defaults={"branch": user.branch, "extra_permissions": _extras(user)})
    row.delete()
    _use(user, row.role, row.branch, row.extra_permissions)
    audit.record("auth.role_switched", request=request, user=user, tenant=user.tenant, branch=user.branch,
                 resource=user, metadata={"from": before, "to": role})
    return user


@transaction.atomic
def replace(user_id, entries: list[dict]) -> User:
    """Set every role a person holds. The role in use stays in use if it is still listed, else the first one is."""
    user = User.objects.select_for_update().get(pk=user_id)
    current = next((e for e in entries if e["role"] == user.role), entries[0])
    RoleAssignment.objects.filter(user=user).delete()
    for entry in entries:
        if entry is not current:
            branch = entry["branch"] if entry["role"] in BRANCH_RESTRICTED_ROLES else None
            RoleAssignment.objects.create(user=user, role=entry["role"], branch=branch,
                                          extra_permissions=entry["extra_permissions"])
    _use(user, current["role"], current["branch"], current["extra_permissions"])
    return user
