from rest_framework import serializers

from apps.accounts.models import Role
from apps.accounts.roles import holds

from .models import Branch


class BranchSerializer(serializers.ModelSerializer):
    staff_count = serializers.IntegerField(read_only=True, default=0)
    manager_name = serializers.CharField(source="manager.full_name", read_only=True, default=None)

    class Meta:
        model = Branch
        # `tenant` is deliberately not exposed: clients can never set it (mass-assignment safe).
        fields = ["id", "name", "code", "address", "country", "city", "phone", "email", "manager", "manager_name",
                  "operating_hours", "is_active", "staff_count", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_manager(self, manager):
        tenant = self.context["request"].user.tenant
        if manager is not None and (manager.tenant_id != getattr(tenant, "id", None)
                                    or not holds(manager, Role.BRANCH_MANAGER)):
            raise serializers.ValidationError("Manager must be a branch manager of this company.")
        return manager

    def validate_code(self, value):
        tenant = self.context["request"].user.tenant
        qs = Branch.objects.for_tenant(tenant).filter(code__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A branch with this code already exists.")
        return value.upper()
