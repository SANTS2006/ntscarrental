"""The signed-in person's own two-factor settings. Every change needs the password again."""
import base64
import io

import qrcode
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.core.email import platform_name, send_templated

from . import totp
from .models import BackupCode


class TwoFactorView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "two_factor"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not totp.allowed(request.user):
            raise PermissionDenied("Two-factor sign-in is for staff and administrator accounts.")

    def require_password(self, request) -> None:
        if not request.user.check_password(str(request.data.get("password", ""))):
            raise ValidationError({"password": "That password is not correct."})

    def require_code(self, request) -> None:
        if not totp.verify(request.user, str(request.data.get("code", ""))):
            raise ValidationError({"code": "That code is not correct."})

    def tell(self, request, action: str, what: str) -> None:
        audit.record(action, request=request, resource=request.user)
        send_templated(to=request.user.email, tenant=request.user.tenant, subject=what, heading=what,
                       paragraphs=[f"{what} on your account.", "If this was not you, reset your password now."])


class TwoFactorStatusView(TwoFactorView):
    throttle_classes: list = []

    def get(self, request):
        return Response({"enabled": totp.enabled(request.user),
                         "backup_codes_left": BackupCode.objects.filter(user=request.user, used_at__isnull=True).count()})


class TwoFactorSetupView(TwoFactorView):
    def post(self, request):
        self.require_password(request)
        if totp.enabled(request.user):
            raise ValidationError({"detail": "Two-factor sign-in is already on. Turn it off first."})
        secret = totp.begin(request.user)
        address = totp.uri(secret, request.user.email, platform_name())
        picture = io.BytesIO()
        qrcode.make(address, box_size=6, border=3).save(picture)
        return Response({"secret": secret,
                         "qr": "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode()},
                        status=status.HTTP_201_CREATED)


class TwoFactorEnableView(TwoFactorView):
    def post(self, request):
        if totp.enabled(request.user):
            raise ValidationError({"detail": "Two-factor sign-in is already on."})
        if not totp.verify_app_code(request.user, str(request.data.get("code", "")).strip()):
            raise ValidationError({"code": "That code is not correct. Check your phone's clock and try the next one."})
        from django.utils import timezone

        request.user.two_factor.confirmed_at = timezone.now()
        request.user.two_factor.save(update_fields=["confirmed_at"])
        codes = totp.new_backup_codes(request.user)
        self.tell(request, "auth.two_factor_enabled", "Two-factor sign-in was turned on")
        return Response({"backup_codes": codes})


class TwoFactorDisableView(TwoFactorView):
    def post(self, request):
        self.require_password(request)
        self.require_code(request)
        totp.switch_off(request.user)
        self.tell(request, "auth.two_factor_disabled", "Two-factor sign-in was turned off")
        return Response(status=status.HTTP_204_NO_CONTENT)


class TwoFactorBackupCodesView(TwoFactorView):
    def post(self, request):
        self.require_password(request)
        if not totp.enabled(request.user):
            raise ValidationError({"detail": "Two-factor sign-in is off."})
        self.require_code(request)
        codes = totp.new_backup_codes(request.user)
        audit.record("auth.two_factor_backup_codes_replaced", request=request, resource=request.user)
        return Response({"backup_codes": codes})
