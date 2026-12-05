from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts import services as account_services
from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.core.email import send_templated
from apps.tenants.services import login_url

from .models import StaffProfile

# Roles a company administrator may assign / a branch manager may assign.
STAFF_ROLES = {Role.COMPANY_ADMIN, Role.BRANCH_MANAGER, Role.RENTAL_AGENT, Role.CASHIER, Role.FLEET_OFFICER,
               Role.ACCOUNTANT, Role.MECHANIC}
BRANCH_MANAGER_MAY_ASSIGN = {Role.RENTAL_AGENT, Role.CASHIER, Role.FLEET_OFFICER, Role.MECHANIC}


def assignable_roles(actor: User) -> set[str]:
    return STAFF_ROLES if actor.role == Role.COMPANY_ADMIN else BRANCH_MANAGER_MAY_ASSIGN


def _apply_temp_password(user: User) -> str:
    temp = account_services.generate_temp_password()
    user.set_password(temp)
    user.must_change_password = True
    user.temp_password_expires_at = timezone.now() + timedelta(hours=settings.TEMP_PASSWORD_TTL_HOURS)
    return temp


def send_staff_invitation(user: User, temp_password: str, *, reset: bool = False) -> None:
    tenant = user.tenant
    send_templated(
        to=user.email, tenant=tenant,
        subject=f"Your {tenant.name} staff account" if not reset else f"{tenant.name}: new temporary password",
        heading=f"Welcome to {tenant.name}" if not reset else "Your password was reset",
        paragraphs=[
            f"Hello {user.full_name}, an account has been created for you as {user.get_role_display()}."
            if not reset else "An administrator issued you a new temporary password.",
            f"Sign in here: {login_url(tenant)}",
            f"Email: {user.email}",
            f"Temporary password: {temp_password}",
            f"It expires in {settings.TEMP_PASSWORD_TTL_HOURS} hours and you must choose a new password at first sign-in.",
        ],
        link=f"/rentals/{tenant.slug}/login", link_label="Sign in",
    )


@transaction.atomic
def create_staff(*, actor: User, request, data: dict) -> tuple[User, str]:
    user = User(email=data["email"].lower(), full_name=data["full_name"], phone=data.get("phone", ""),
                role=data["role"], tenant=actor.tenant, branch=data.get("branch"), is_email_verified=True)
    temp = _apply_temp_password(user)
    user.save()
    StaffProfile.objects.create(
        user=user, tenant=actor.tenant, employment_id=data.get("employment_id", ""),
        employment_date=data.get("employment_date"),
        employment_status=data.get("employment_status", StaffProfile.EmploymentStatus.ACTIVE),
        extra_permissions=data.get("extra_permissions", []),
    )
    audit.record("staff.created", request=request, tenant=actor.tenant, branch=user.branch, resource=user,
                 metadata={"role": user.role})
    return user, temp


@transaction.atomic
def set_active(*, request, user: User, active: bool) -> User:
    user.is_active = active
    user.save(update_fields=["is_active", "updated_at"])
    if not active:
        account_services.revoke_all_sessions(user)
    audit.record("staff.reactivated" if active else "staff.deactivated", request=request, tenant=user.tenant,
                 branch=user.branch, resource=user)
    return user


@transaction.atomic
def reset_temp_password(*, request, user: User) -> str:
    temp = _apply_temp_password(user)
    user.save(update_fields=["password", "must_change_password", "temp_password_expires_at", "updated_at"])
    account_services.revoke_all_sessions(user)
    audit.record("staff.password_reset_issued", request=request, tenant=user.tenant, branch=user.branch,
                 resource=user)
    return temp
