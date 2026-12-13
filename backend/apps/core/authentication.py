from rest_framework.exceptions import AuthenticationFailed, NotFound, PermissionDenied

from apps.accounts import gate
from rest_framework_simplejwt.authentication import JWTAuthentication

# What a company administrator can still open while the company is suspended for an unpaid plan.
BILLING_PATHS = ("/api/v1/company/subscription", "/api/v1/auth/", "/api/v1/notifications/")


class TenantAwareJWTAuthentication(JWTAuthentication):
    """Suspending a company takes effect immediately, not when access tokens expire."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result and not gate.console_ok(request, result[0]):
            raise NotFound()  # a platform administrator's token works only under the secret address, anyone else's never does
        if result and result[0].tenant_id and result[0].tenant.billing_only and not request.path.startswith(BILLING_PATHS):
            raise PermissionDenied("Your plan is not paid. Open Billing to pay and continue.", code="billing_only")
        return result

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if user.tenant_id and not user.tenant.may_sign_in(user):
            raise AuthenticationFailed("Company account is not active.", code="tenant_suspended")
        return user
