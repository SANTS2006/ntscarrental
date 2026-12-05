"""Reading the audit trail. Nothing here can change it."""
from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework import serializers, viewsets, mixins
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import Role
from apps.core.permissions import PasswordChangeNotRequired

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor = serializers.SerializerMethodField()
    company = serializers.CharField(source="tenant.name", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = ["id", "created_at", "action", "actor", "company", "resource_type", "resource_id", "ip_address",
                  "metadata", "before", "after"]
        read_only_fields = fields

    def get_actor(self, obj):
        if obj.user is None:
            return None
        if self._hidden(obj):
            return {"name": "Platform administrator", "email": ""}
        return {"name": obj.user.full_name, "email": obj.user.email}

    def _hidden(self, obj) -> bool:
        """A company never sees who on the platform acted on it, or from where."""
        viewer = self.context["request"].user
        return obj.user is not None and obj.user.role == Role.PLATFORM_ADMIN and viewer.role != Role.PLATFORM_ADMIN

    def to_representation(self, obj):
        data = super().to_representation(obj)
        if self._hidden(obj):
            data["ip_address"] = None
        return data


class AuditLogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """The platform administrator sees everything; a company administrator only their own company's records.

    Filters: `search` (action or person), `from` and `to` (dates), and `tenant` for the platform administrator.
    """

    permission_classes = [IsAuthenticated, PasswordChangeNotRequired]
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        user, params = self.request.user, self.request.query_params
        qs = AuditLog.objects.select_related("user", "tenant").order_by("-created_at")
        if user.role == Role.COMPANY_ADMIN and user.tenant_id:
            qs = qs.filter(tenant_id=user.tenant_id)
        elif user.role != Role.PLATFORM_ADMIN:
            raise PermissionDenied("Only administrators can read the audit log.")
        elif params.get("tenant"):
            try:
                qs = qs.filter(tenant_id=serializers.UUIDField().to_internal_value(params["tenant"]))
            except serializers.ValidationError:
                raise ValidationError({"tenant": "Not a company id."})
        term = params.get("search", "").strip()[:100]
        if term:
            people = Q(user__email__icontains=term) | Q(user__full_name__icontains=term)
            if user.role != Role.PLATFORM_ADMIN:
                people &= ~Q(user__role=Role.PLATFORM_ADMIN)
            qs = qs.filter(Q(action__icontains=term) | people)
        for name, lookup in (("from", "created_at__date__gte"), ("to", "created_at__date__lte")):
            if params.get(name):
                try:
                    day = parse_date(params[name])
                except ValueError:
                    day = None
                if day is None:
                    raise ValidationError({name: "Use a date such as 2026-01-31."})
                qs = qs.filter(**{lookup: day})
        return qs
