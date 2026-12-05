from django.db import transaction
from rest_framework.throttling import UserRateThrottle
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.throttling import SensitiveWriteThrottle
from apps.accounts import roles as held_roles, services as account_services, totp
from apps.accounts.models import Role, User
from apps.accounts.rbac import PERMISSIONS, ROLE_DEFAULTS
from apps.audit import services as audit
from apps.billing import limits
from apps.core.permissions import CustomerEmailVerified, HasRole, PasswordChangeNotRequired
from apps.core.email import send_templated  # noqa: F401  (kept for patch points in tests)

from . import services
from .models import StaffProfile
from .serializers import RoleEntrySerializer, StaffSerializer, StaffUpdateSerializer, StaffWriteSerializer

NON_STAFF_ROLES = {Role.CUSTOMER, Role.PLATFORM_ADMIN}


class StaffViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                   mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Staff of the caller's company. Branch managers see and manage only their own branch's staff."""
    throttle_classes = [UserRateThrottle, SensitiveWriteThrottle]

    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, HasRole]
    allowed_roles = {Role.COMPANY_ADMIN, Role.BRANCH_MANAGER}
    serializer_class = StaffSerializer
    filterset_fields = ["role", "branch", "is_active"]
    http_method_names = ["get", "post", "patch", "put", "head", "options"]  # no hard delete: deactivate

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            raise MethodNotAllowed("PUT")  # PUT is only for the roles action
        return self.partial_update(request, *args, **kwargs)

    def get_queryset(self):
        actor = self.request.user
        if actor.tenant is None:
            raise PermissionDenied("Platform administrators do not manage company staff here.")
        qs = (User.objects.filter(tenant=actor.tenant).exclude(role__in=NON_STAFF_ROLES)
              .select_related("branch", "staff_profile").prefetch_related("other_roles__branch").order_by("full_name"))
        if actor.role == Role.BRANCH_MANAGER:
            qs = qs.filter(branch=actor.branch_id) if actor.branch_id else qs.none()
        return qs

    @action(detail=False, methods=["get"])
    def roles(self, request):
        """What each staff role may do, for the staff screens. Enforcement stays in rbac.has_perm."""
        return Response({
            "permissions": PERMISSIONS,
            "role_defaults": {role: sorted(codes) for role, codes in ROLE_DEFAULTS.items()
                              if role not in NON_STAFF_ROLES},
        })

    # -- guards -------------------------------------------------------------------------------------------
    def _guard_target(self, target: User):
        actor = self.request.user
        if actor.role == Role.BRANCH_MANAGER and target.role not in services.BRANCH_MANAGER_MAY_ASSIGN:
            raise PermissionDenied("You cannot manage this user.")
        # Their other roles may outrank a branch manager, so only an administrator may touch the account at all.
        if actor.role == Role.BRANCH_MANAGER and target.other_roles.exists():
            raise PermissionDenied("Only a company administrator can manage someone with more than one role.")
        if target.pk == actor.pk:
            raise PermissionDenied("You cannot change your own account here.")

    # -- actions ------------------------------------------------------------------------------------------
    def create(self, request):
        serializer = StaffWriteSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            limits.require_room(request.user.tenant, "staff")
            user, temp = services.create_staff(actor=request.user, request=request, data=serializer.validated_data)
        services.send_staff_invitation(user, temp)  # outside the transaction; body is never logged
        user = self.get_queryset().get(pk=user.pk)
        return Response(StaffSerializer(user).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        target = self.get_object()
        self._guard_target(target)
        serializer = StaffUpdateSerializer(target, data=request.data, partial=True,
                                           context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        before = dict(StaffSerializer(target).data)
        if request.user.role == Role.BRANCH_MANAGER and ("role" in data or "extra_permissions" in data):
            raise PermissionDenied("Only a company administrator can change roles or permissions.")
        for field in ("full_name", "phone", "role", "branch"):
            if field in data:
                setattr(target, field, data[field])
        target.save()
        target.other_roles.filter(role=target.role).delete()  # now in use, so no longer waiting
        profile, _ = StaffProfile.objects.get_or_create(user=target, defaults={"tenant": target.tenant})
        for field in ("employment_id", "employment_date", "employment_status", "extra_permissions"):
            if field in data:
                setattr(profile, field, data[field])
        profile.save()
        if profile.employment_status == StaffProfile.EmploymentStatus.TERMINATED and target.is_active:
            services.set_active(request=request, user=target, active=False)  # termination ends access
        fresh = self.get_queryset().get(pk=target.pk)
        audit.record("staff.updated", request=request, tenant=target.tenant, branch=fresh.branch, resource=fresh,
                     before=before, after=dict(StaffSerializer(fresh).data))
        return Response(StaffSerializer(fresh).data)

    @action(detail=True, methods=["put"], url_path="roles")
    def set_roles(self, request, pk=None):
        """Every role this person may switch between. Company administrators only."""
        actor = request.user
        if actor.role != Role.COMPANY_ADMIN:
            raise PermissionDenied("Only a company administrator can change roles.")
        target = self.get_object()
        entries = RoleEntrySerializer(data=request.data.get("roles"), many=True, allow_empty=False,
                                      context=self.get_serializer_context())
        if not isinstance(request.data.get("roles"), list):
            raise ValidationError({"roles": "Send the list of roles."})
        entries.is_valid(raise_exception=True)
        chosen = entries.validated_data
        names = [e["role"] for e in chosen]
        if len(set(names)) != len(names):
            raise ValidationError({"roles": "List each role once."})
        if target.pk == actor.pk and Role.COMPANY_ADMIN not in names:
            raise ValidationError({"roles": "You cannot remove your own administrator role."})
        before = [r["role"] for r in held_roles.held(target)]
        held_roles.replace(target.pk, chosen)
        fresh = self.get_queryset().get(pk=target.pk)
        audit.record("staff.roles_changed", request=request, tenant=fresh.tenant, resource=fresh,
                     before={"roles": sorted(before)}, after={"roles": sorted(names)})
        return Response(StaffSerializer(fresh).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        target = self.get_object()
        self._guard_target(target)
        services.set_active(request=request, user=target, active=False)
        return Response(StaffSerializer(self.get_queryset().get(pk=target.pk)).data)

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        target = self.get_object()
        self._guard_target(target)
        if getattr(target.staff_profile, "employment_status", None) == StaffProfile.EmploymentStatus.TERMINATED:
            raise ValidationError({"detail": "Change the employment status before reactivating."})
        with transaction.atomic():
            if not target.is_active:
                limits.require_room(target.tenant, "staff")
            services.set_active(request=request, user=target, active=True)
        return Response(StaffSerializer(self.get_queryset().get(pk=target.pk)).data)

    @action(detail=True, methods=["post"], url_path="reset-two-factor")
    def reset_two_factor(self, request, pk=None):
        """For a staff member who lost their phone and backup codes. Company administrators only."""
        if request.user.role != Role.COMPANY_ADMIN:
            raise PermissionDenied("Only a company administrator can do this.")
        target = self.get_object()
        self._guard_target(target)
        totp.switch_off(target)
        account_services.revoke_all_sessions(target)
        audit.record("auth.two_factor_reset", request=request, tenant=target.tenant, resource=target)
        return Response({"detail": "Two-factor sign-in is off for this person. They can set it up again."})

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        target = self.get_object()
        self._guard_target(target)
        temp = services.reset_temp_password(request=request, user=target)
        services.send_staff_invitation(target, temp, reset=True)
        return Response({"detail": "A new temporary password was emailed to the user."})
