from rest_framework import serializers

from apps.accounts.models import BRANCH_RESTRICTED_ROLES, Role, User
from apps.accounts.rbac import PERMISSIONS
from apps.branches.models import Branch

from . import services
from .models import StaffProfile


class StaffSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    employment_id = serializers.CharField(source="staff_profile.employment_id", read_only=True)
    employment_date = serializers.DateField(source="staff_profile.employment_date", read_only=True)
    employment_status = serializers.CharField(source="staff_profile.employment_status", read_only=True)
    extra_permissions = serializers.ListField(source="staff_profile.extra_permissions", read_only=True)
    other_roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "phone", "role", "branch", "branch_name", "is_active",
                  "must_change_password", "employment_id", "employment_date", "employment_status",
                  "extra_permissions", "other_roles", "created_at"]
        read_only_fields = fields

    def get_other_roles(self, obj):
        return [{"role": r.role, "branch": str(r.branch_id) if r.branch_id else None,
                 "branch_name": r.branch.name if r.branch else None, "extra_permissions": r.extra_permissions}
                for r in sorted(obj.other_roles.all(), key=lambda r: r.role)]


class StaffWriteSerializer(serializers.Serializer):
    """Create/update input. `tenant` is never accepted; branch managers are pinned to their own branch."""

    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    role = serializers.ChoiceField(choices=sorted(services.STAFF_ROLES))
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.none(), required=False, allow_null=True)
    employment_id = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    employment_date = serializers.DateField(required=False, allow_null=True)
    employment_status = serializers.ChoiceField(choices=StaffProfile.EmploymentStatus.choices, required=False)
    extra_permissions = serializers.ListField(child=serializers.CharField(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        actor = self.context["request"].user
        self.fields["branch"].queryset = Branch.objects.for_tenant(actor.tenant).filter(is_active=True)

    @property
    def actor(self) -> User:
        return self.context["request"].user

    def validate_email(self, value):
        value = value.lower()
        qs = User.objects.filter(email=value, tenant=self.actor.tenant)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value

    def validate_role(self, value):
        if value not in services.assignable_roles(self.actor):
            raise serializers.ValidationError("You are not allowed to assign this role.")
        return value

    def validate_extra_permissions(self, value):
        if self.actor.role != Role.COMPANY_ADMIN:
            raise serializers.ValidationError("Only a company administrator can grant extra permissions.")
        unknown = set(value) - set(PERMISSIONS)
        if unknown:
            raise serializers.ValidationError(f"Unknown permissions: {sorted(unknown)}")
        return sorted(set(value))

    def validate(self, attrs):
        actor = self.actor
        if actor.role == Role.BRANCH_MANAGER:
            attrs["branch"] = actor.branch  # pinned: cannot place staff in another branch
        role = attrs.get("role", self.instance.role if self.instance else None)
        branch = attrs.get("branch", self.instance.branch if self.instance else None)
        if role in BRANCH_RESTRICTED_ROLES and branch is None:
            raise serializers.ValidationError({"branch": "This role must be assigned to a branch."})
        if role not in BRANCH_RESTRICTED_ROLES:
            attrs["branch"] = None  # company-wide roles have no branch
        eid = attrs.get("employment_id")
        if eid:
            clash = StaffProfile.objects.filter(tenant=actor.tenant, employment_id=eid)
            if self.instance:
                clash = clash.exclude(user=self.instance)
            if clash.exists():
                raise serializers.ValidationError({"employment_id": "This employment ID is already in use."})
        return attrs


class StaffUpdateSerializer(StaffWriteSerializer):
    """Partial update. Email is immutable here (changes go through the user's own verified flow)."""

    email = serializers.EmailField(read_only=True)
    full_name = serializers.CharField(max_length=150, required=False)
    role = serializers.ChoiceField(choices=sorted(services.STAFF_ROLES), required=False)


class RoleEntrySerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=sorted(services.STAFF_ROLES))
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.none(), required=False, allow_null=True,
                                                default=None)
    extra_permissions = serializers.ListField(child=serializers.CharField(), required=False, default=list)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.for_tenant(self.context["request"].user.tenant).filter(
            is_active=True)

    def validate_extra_permissions(self, value):
        unknown = set(value) - set(PERMISSIONS)
        if unknown:
            raise serializers.ValidationError(f"Unknown permissions: {sorted(unknown)}")
        return sorted(set(value))

    def validate(self, attrs):
        if attrs["role"] in BRANCH_RESTRICTED_ROLES and attrs["branch"] is None:
            raise serializers.ValidationError({"branch": "This role must be assigned to a branch."})
        if attrs["role"] not in BRANCH_RESTRICTED_ROLES:
            attrs["branch"] = None
        if attrs["role"] == Role.COMPANY_ADMIN:
            attrs["extra_permissions"] = []  # already holds every permission
        return attrs
