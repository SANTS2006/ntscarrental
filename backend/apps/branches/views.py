from django.db import transaction
from django.db.models import Count, Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import Role, User
from apps.accounts.roles import holding
from apps.audit import services as audit
from apps.billing import limits
from apps.core.permissions import CustomerEmailVerified, HasRole, PasswordChangeNotRequired, TenantScopedMixin

from .models import Branch
from .serializers import BranchSerializer

WRITE_ROLES = {Role.COMPANY_ADMIN, Role.PLATFORM_ADMIN}


class BranchViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Company admins manage all branches; branch managers can only read their own."""

    queryset = Branch.objects.select_related("manager").annotate(
        staff_count=Count("staff", filter=Q(staff__is_active=True)))
    serializer_class = BranchSerializer
    branch_field = "id"  # a Branch *is* the branch boundary
    permission_classes = [IsAuthenticated, PasswordChangeNotRequired, CustomerEmailVerified, HasRole]
    allowed_roles = {Role.COMPANY_ADMIN, Role.BRANCH_MANAGER, Role.ACCOUNTANT}
    filterset_fields = ["is_active", "city"]
    http_method_names = ["get", "post", "patch", "head", "options"]  # no hard delete: deactivate instead

    def _require_admin(self):
        if self.request.user.role not in WRITE_ROLES:
            raise PermissionDenied("Only company administrators can change branches.")

    @action(detail=True, methods=["post"], url_path="assign-manager")
    def assign_manager(self, request, pk=None):
        """Make an existing branch manager the manager of this branch (moving them here if needed)."""
        self._require_admin()
        branch = self.get_object()
        candidates = User.objects.filter(holding(Role.BRANCH_MANAGER), tenant=request.user.tenant,
                                         is_active=True).distinct()
        manager = get_object_or_404(candidates, pk=request.data.get("user"))
        with transaction.atomic():
            Branch.objects.filter(tenant=request.user.tenant, manager=manager).exclude(pk=branch.pk).update(manager=None)
            if manager.role != Role.BRANCH_MANAGER:  # held but not in use: move that role, not the one in use
                manager.other_roles.filter(role=Role.BRANCH_MANAGER).update(branch=branch)
            elif manager.branch_id != branch.pk:
                manager.branch = branch
                manager.save(update_fields=["branch", "updated_at"])
            branch.manager = manager
            branch.save(update_fields=["manager", "updated_at"])
            audit.record("branch.manager_assigned", request=request, resource=branch, branch=branch,
                         metadata={"manager": str(manager.pk)})
        return Response(self.get_serializer(self.get_queryset().get(pk=branch.pk)).data)

    def perform_create(self, serializer):
        self._require_admin()
        with transaction.atomic():
            if self.request.user.tenant and serializer.validated_data.get("is_active", True):
                limits.require_room(self.request.user.tenant, "branches")
            super().perform_create(serializer)
        audit.record("branch.created", request=self.request, resource=serializer.instance,
                     branch=serializer.instance)

    def perform_update(self, serializer):
        self._require_admin()
        before = dict(BranchSerializer(serializer.instance, context=self.get_serializer_context()).data)
        with transaction.atomic():
            if serializer.validated_data.get("is_active") and not serializer.instance.is_active:
                limits.require_room(serializer.instance.tenant, "branches")
            serializer.save()
        audit.record("branch.updated", request=self.request, resource=serializer.instance,
                     branch=serializer.instance, before=before, after=dict(serializer.data))
