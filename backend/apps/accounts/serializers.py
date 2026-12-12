from django.contrib.auth import password_validation
from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core import storage

from . import gate, totp
from .lookup import accounts_for
from .models import User

# Identical for every failure mode: prevents account enumeration.
GENERIC_LOGIN_ERROR = "Invalid email or password."


class UserSerializer(serializers.ModelSerializer):
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True, default=None)
    permissions = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    billing_only = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "phone", "role", "tenant", "tenant_slug", "branch",
                  "is_email_verified", "must_change_password", "permissions", "can_manage_backups", "avatar_url", "roles",
                  "billing_only"]
        read_only_fields = fields

    def get_billing_only(self, obj):
        return bool(obj.tenant_id and obj.tenant.billing_only)

    def get_roles(self, obj):
        from .roles import held

        return [{"role": r["role"], "branch_name": r["branch"].name if r["branch"] else None, "active": r["active"]}
                for r in held(obj)]

    def get_avatar_url(self, obj):
        return storage.avatar_url(obj.profile_picture)

    def get_permissions(self, obj):
        from .rbac import permissions_for  # UI hints only; the server enforces every permission itself
        return sorted(permissions_for(obj))


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    otp = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=20)

    def validate(self, attrs):
        # On a company website only that company's account (or the platform's) can open, never another company's.
        site = getattr(self.context.get("request"), "public_tenant", None)
        candidates = accounts_for(attrs["email"], site)
        if not candidates:
            make_password(attrs["password"])  # an unknown email takes as long as a wrong password
        matches = [u for u in candidates if u.check_password(attrs["password"]) and u.is_active
                   and (u.tenant_id is None or u.tenant.may_sign_in(u))
                   and not (u.must_change_password and u.temp_password_expired)]
        gated = gate.allows(self.context.get("request"))
        matches = [u for u in matches if u.tenant_id is not None or gated]  # the console signs in only under its secret address
        platform = [u for u in matches if u.tenant_id is None]
        matches = platform or matches
        if not matches:
            raise serializers.ValidationError(GENERIC_LOGIN_ERROR)
        if len(matches) > 1:  # the same password at several companies: ask which one, after the password is right
            attrs["companies"] = [{"slug": u.tenant.slug, "name": u.tenant.name} for u in matches]
        else:
            user = attrs["user"] = matches[0]
            if totp.enabled(user):  # asked only once the password is right, so it reveals nothing to others
                code = attrs.get("otp", "").strip()
                if not code:
                    attrs["otp_missing"] = True
                elif not totp.verify(user, code):
                    attrs["otp_wrong"] = True
        return attrs

    @staticmethod
    def tokens_for(user):
        refresh = RefreshToken.for_user(user)
        return {"refresh": str(refresh), "access": str(refresh.access_token)}


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["full_name", "phone", "address", "country"]

    def validate_country(self, value):
        if value and (len(value) != 2 or not value.isalpha()):
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()


class RegisterSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)
    address = serializers.CharField(required=False, allow_blank=True, default="")
    country = serializers.CharField(max_length=2, min_length=2)
    accept_terms = serializers.BooleanField()

    def validate_accept_terms(self, value):
        if value is not True:
            raise serializers.ValidationError("You must accept the terms and privacy policy.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        password_validation.validate_password(attrs["password"])
        attrs["email"] = attrs["email"].lower()
        return attrs


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()


class CodeSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField(min_length=6, max_length=6)


class PasswordResetConfirmSerializer(CodeSerializer):
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_new_password(self, value):
        password_validation.validate_password(value)
        return value


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_current_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        if attrs["new_password"] == attrs["current_password"]:
            raise serializers.ValidationError({"new_password": "New password must differ from the current one."})
        password_validation.validate_password(attrs["new_password"], user)
        return attrs
