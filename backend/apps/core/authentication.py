from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication


class TenantAwareJWTAuthentication(JWTAuthentication):
    """Suspending a company takes effect immediately, not when access tokens expire."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if user.tenant_id and not user.tenant.is_live:
            raise AuthenticationFailed("Company account is not active.", code="tenant_suspended")
        return user
