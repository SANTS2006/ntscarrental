"""Centralised permission classes and the tenant/branch scoping mixin."""
from rest_framework import permissions


class PasswordChangeNotRequired(permissions.BasePermission):
    """Blocks everything (except views that opt out) until a temp password is replaced."""

    message = "Password change required before accessing this resource."

    def has_permission(self, request, view):
        if getattr(view, "allow_password_change_pending", False):
            return True
        user = request.user
        return not (user and user.is_authenticated and user.must_change_password)


class CustomerEmailVerified(permissions.BasePermission):
    """Customers must verify their email before using protected functionality."""

    message = "Email verification required."

    def has_permission(self, request, view):
        if getattr(view, "allow_unverified", False):
            return True
        user = request.user
        if not (user and user.is_authenticated):
            return True  # authentication is enforced by IsAuthenticated
        return user.role != "customer" or user.is_email_verified


class IsPlatformAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.is_platform_admin)


class HasRole(permissions.BasePermission):
    """Use via view attribute `allowed_roles = {Role.X, ...}`. Platform admins pass through."""

    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated):
            return False
        if u.is_platform_admin:
            return True
        return u.role in getattr(view, "allowed_roles", set())


class TenantScopedMixin:
    """Backend-enforced tenant + branch isolation for viewsets.

    * Tenant users only ever see rows of their own tenant.
    * Branch-restricted roles (branch manager, agent, cashier...) only see their branch
      when the model declares `branch_field`.
    * Object lookups use the scoped queryset, so foreign IDs return 404 (no IDOR).
    * `tenant` is never accepted from the client; it is set from the user.
    """

    branch_field = "branch"  # set to None for models without a branch

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_platform_admin:
            return qs  # global read access; writes are refused in perform_create (no tenant to own the row)
        qs = qs.for_tenant(user.tenant)
        if self.branch_field and user.is_branch_restricted:
            lookup = {self.branch_field: user.branch_id} if user.branch_id else None
            return qs.filter(**lookup) if lookup else qs.none()
        return qs

    def perform_create(self, serializer):
        user = self.request.user
        if user.tenant is None:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Platform administrators cannot create company records.")
        extra = {"tenant": user.tenant}
        if self.branch_field and user.is_branch_restricted:
            extra[self.branch_field] = user.branch
        serializer.save(**extra)


class PermissionRequired(permissions.BasePermission):
    """Granular RBAC. The view declares `permission_map = {action: code}` and/or `required_permission = code`."""

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view):
        from apps.accounts.rbac import has_perm

        code = getattr(view, "permission_map", {}).get(getattr(view, "action", None)) or getattr(
            view, "required_permission", None)
        return bool(code) and has_perm(request.user, code)


# Plan features the platform administrator can switch on or off per plan. A plan that does not mention a feature
# keeps it on, so existing plans lose nothing.
PLAN_FEATURES = {"payroll": "Payroll and payslips", "reports": "Reports and exports"}


def plan_feature(key: str):
    class _Feature(permissions.BasePermission):
        message = "Your plan does not include this feature. Upgrade your plan to use it."

        def has_permission(self, request, view):
            user = request.user
            tenant = getattr(user, "tenant", None) if user and user.is_authenticated else None
            if tenant is None or tenant.plan is None:
                return True
            return tenant.plan.features.get(key, True) is not False

    _Feature.__name__ = f"PlanFeature_{key}"
    return _Feature


# Fine-grained platform permissions. A platform administrator whose `platform_permissions` is empty (None) has all of
# them; setting a list restricts that person, e.g. to a support or finance role.
PLATFORM_PERMISSIONS = {
    "companies.manage": "Register and edit companies, suspend and activate them",
    "companies.delete": "Delete and restore companies",
    "plans.manage": "Create and edit plans, archive and restore them",
    "plans.pricing": "Change plan prices, delete plans and move companies between plans",
    "finance.view": "See subscription payments and analytics",
    "finance.withdraw": "Withdraw platform subscription revenue",
    "monime.manage": "Set a company's payment account",
    "data.manage": "View and correct company vehicles, branches and services",
    "audit.view": "Read the audit log",
}
PLATFORM_ROLE_TEMPLATES = {
    "support": ["companies.manage", "finance.view", "audit.view"],
    "finance": ["finance.view", "finance.withdraw", "audit.view"],
}


def has_platform_perm(user, code: str) -> bool:
    if not (user and user.is_authenticated and user.is_platform_admin):
        return False
    return user.platform_permissions is None or code in user.platform_permissions


def platform_perm(code: str):
    class _Perm(permissions.BasePermission):
        message = "Your platform role does not allow this."

        def has_permission(self, request, view):
            return has_platform_perm(request.user, code)

    _Perm.__name__ = f"PlatformPerm_{code}"
    return _Perm
