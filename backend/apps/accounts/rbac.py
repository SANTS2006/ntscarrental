"""Central role -> permission registry. Later modules call `has_perm(user, "<code>")` instead of checking roles.

Company administrators hold every tenant permission. Other staff get their role defaults plus any extra
permissions a company administrator grants them individually (StaffProfile.extra_permissions).
"""
from .models import Role

PERMISSIONS = {
    "staff.manage": "Register and manage staff",
    "branches.manage": "Manage branches",
    "vehicles.view": "View fleet",
    "vehicles.manage": "Create and edit vehicles, change status",
    "reservations.view": "View reservations",
    "reservations.manage": "Create and change reservations",
    "customers.manage": "Register and edit customers",
    "handover.process": "Process vehicle handovers and returns",
    "payments.view": "View payments",
    "payments.record": "Record payments and issue receipts",
    "expenses.manage": "Record and edit expenses",
    "reports.view": "View reports",
    "maintenance.manage": "Manage maintenance records",
    "payroll.manage": "Manage salaries and payroll",
    "pricing.manage": "Manage extras and pricing rules",
    "services.manage": "Manage services and QR catalogues",
    "refunds.manage": "Approve and process refunds",
    "deposits.manage": "Deduct from and release security deposits, resolve disputes",
    "support.manage": "Answer customers' support tickets",
    "reviews.manage": "Reply to and hide customer reviews",
    "withdrawals.manage": "Withdraw money paid to the system and view withdrawal records",
}

ROLE_DEFAULTS: dict[str, set[str]] = {
    Role.BRANCH_MANAGER: {"staff.manage", "vehicles.view", "vehicles.manage", "reservations.view",
                          "reservations.manage", "customers.manage", "handover.process", "payments.view",
                          "expenses.manage", "reports.view", "maintenance.manage", "refunds.manage", "deposits.manage", "services.manage",
                          "support.manage", "reviews.manage"},
    Role.RENTAL_AGENT: {"vehicles.view", "reservations.view", "reservations.manage", "customers.manage",
                        "handover.process", "support.manage"},
    Role.CASHIER: {"vehicles.view", "reservations.view", "reservations.manage", "customers.manage",
                   "payments.record"},
    Role.FLEET_OFFICER: {"vehicles.view", "vehicles.manage", "maintenance.manage"},
    Role.ACCOUNTANT: {"payments.view", "expenses.manage", "reports.view"},
    Role.MECHANIC: {"vehicles.view", "maintenance.manage"},
    Role.CUSTOMER: set(),
}


def permissions_for(user) -> set[str]:
    if user.role in (Role.PLATFORM_ADMIN, Role.COMPANY_ADMIN):
        return set(PERMISSIONS)
    extra = set()
    profile = getattr(user, "staff_profile", None)
    if profile is not None:
        extra = set(profile.extra_permissions) & set(PERMISSIONS)
    return ROLE_DEFAULTS.get(user.role, set()) | extra


def has_perm(user, code: str) -> bool:
    return bool(user and user.is_authenticated and user.is_active and code in permissions_for(user))
