"""Browser sessions: the refresh token lives only in an httpOnly cookie that scripts cannot read.

CSRF: the cookie is SameSite=Strict and every cookie-authenticated endpoint also requires the custom header
`X-Requested-With: rental-app`, which a cross-site form or image cannot send.
"""
from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from . import gate
from .models import User
from .serializers import UserSerializer

COOKIE_NAME = "rental_refresh"
COOKIE_PATH = "/api/v1/auth/"
CSRF_HEADER_VALUE = "rental-app"


def wants_cookie(request) -> bool:
    return request.headers.get("X-Session-Cookie") == "1"


def set_cookie(response, refresh: str) -> None:
    response.set_cookie(
        COOKIE_NAME, refresh, max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        path=COOKIE_PATH, httponly=True, secure=not settings.DEBUG, samesite="Strict")


def clear_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, samesite="Strict")


def _failed(code="no_session"):
    response = Response({"error": {"code": code, "message": "Please sign in again.", "details": None}},
                        status=status.HTTP_401_UNAUTHORIZED)
    clear_cookie(response)
    return response


class _CookieView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    def csrf_ok(self, request) -> bool:
        return request.headers.get("X-Requested-With") == CSRF_HEADER_VALUE


class SessionRefreshView(_CookieView):
    """Exchange the cookie for a new access token. The refresh token is rotated every time."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "session"

    def post(self, request):
        if not self.csrf_ok(request):
            return Response(status=status.HTTP_403_FORBIDDEN)
        raw = request.COOKIES.get(COOKIE_NAME)
        if not raw:
            return Response(status=status.HTTP_204_NO_CONTENT)  # simply not signed in
        try:
            token = RefreshToken(raw)  # rejects expired and blacklisted (already used) tokens
            user = User.objects.select_related("tenant").get(pk=token["user_id"])
        except (TokenError, User.DoesNotExist, KeyError):
            return _failed()
        if not user.is_active or (user.tenant_id and not user.tenant.may_sign_in(user)):
            return _failed()
        if user.is_platform_admin and not gate.allows(request):
            return _failed()
        token.blacklist()
        fresh = RefreshToken.for_user(user)
        response = Response({"access": str(fresh.access_token), "user": UserSerializer(user).data})
        set_cookie(response, str(fresh))
        return response


class SessionLogoutView(_CookieView):
    def post(self, request):
        if not self.csrf_ok(request):
            return Response(status=status.HTTP_403_FORBIDDEN)
        raw = request.COOKIES.get(COOKIE_NAME)
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass
        gate.revoke(gate.from_request(request))  # the secret address dies with the session
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_cookie(response)
        return response
