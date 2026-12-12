"""Resolves the *public* tenant for unauthenticated website APIs.

Authenticated tenant identity always comes from the user's record, never from a header.
"""
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.utils.cache import patch_vary_headers
from rest_framework.exceptions import APIException

from apps.tenants.models import PlatformSettings, Tenant

MAINTENANCE_CACHE_KEY = "platform:maintenance"
# Still answered while the platform is under maintenance: health checks, signing in (so the platform
# administrator can turn it off), the platform's public details and the payment provider's notifications,
# which must never be lost.
MAINTENANCE_OPEN = tuple(f"/api/v1/{p}" for p in (
    "health/", "public/platform/", "payments/webhooks/", "auth/login/", "auth/session/", "auth/refresh/",
    "auth/logout", "auth/me/", "auth/password-reset/", "auth/change-password/", "auth/two-factor/"))


def maintenance_on() -> bool:
    value = cache.get(MAINTENANCE_CACHE_KEY)
    if value is None:
        value = PlatformSettings.objects.filter(maintenance_mode=True).exists()
        cache.set(MAINTENANCE_CACHE_KEY, value, 30)
    return value


class MaintenanceMiddleware:
    """While maintenance mode is on, only the platform administrator can use the API."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if (path.startswith("/api/v1/") and not path.startswith(MAINTENANCE_OPEN) and maintenance_on()
                and not self.platform_admin(request)):
            response = JsonResponse({"error": {"code": "maintenance", "details": None, "message":
                                    "The service is under maintenance. Please try again shortly."}}, status=503)
            response["Retry-After"] = "600"
            return response
        return self.get_response(request)

    @staticmethod
    def platform_admin(request) -> bool:
        from rest_framework_simplejwt.authentication import JWTAuthentication

        from apps.accounts.models import Role

        try:
            found = JWTAuthentication().authenticate(request)
        except APIException:
            return False
        return bool(found and found[0].role == Role.PLATFORM_ADMIN)


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        slug = request.headers.get("X-Tenant-Slug", "").strip().lower()
        request.public_tenant = None
        if slug:
            request.public_tenant = Tenant.objects.filter(slug=slug, status__in=Tenant.LIVE_STATUSES).first()
        return self.get_response(request)


class RequestSizeLimitMiddleware:
    """Refuse oversized uploads before they are read. (The reverse proxy should enforce a limit as well.)"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > settings.MAX_REQUEST_BYTES:
            return JsonResponse({"error": {"code": "too_large", "message": "The request is too large.",
                                           "details": None}}, status=413)
        return self.get_response(request)


class SameOriginMiddleware:
    """Refuse requests that change something when a browser says they come from another website.

    Browsers always send Origin on these. Programs such as the payment provider's webhook send none.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin")
        if (origin and request.method not in ("GET", "HEAD", "OPTIONS") and request.path.startswith("/api/")
                and not self.allowed(request, origin)):
            return JsonResponse({"error": {"code": "cross_origin", "message": "Requests from other websites are "
                                           "not accepted.", "details": None}}, status=403)
        return self.get_response(request)

    @staticmethod
    def allowed(request, origin: str) -> bool:
        if origin == f"{request.scheme}://{request.get_host()}" or origin in settings.CORS_ALLOWED_ORIGINS:
            return True
        # Development: the React dev server forwards requests from its own port.
        return settings.DEBUG and urlsplit(origin).hostname in ("localhost", "127.0.0.1")


def page_policy() -> str:
    """What the website's own pages may load and talk to."""
    site = urlsplit(settings.FRONTEND_BASE_URL)
    socket = f" {'wss' if site.scheme == 'https' else 'ws'}://{site.netloc}" if site.netloc else ""
    # Google's sign-in button, and only Google's own paths for it, when it is switched on.
    gsi = "https://accounts.google.com/gsi/" if settings.GOOGLE_OAUTH_CLIENT_ID else ""
    script, style, extra, frame = (f" {gsi}client", f" {gsi}style", f" {gsi}", f"; frame-src {gsi}") if gsi else ("",) * 4
    return ("default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; "
            f"script-src 'self'{script}; style-src 'self' 'unsafe-inline'{style}; font-src 'self' data:; "
            f"img-src 'self' data: blob: https://res.cloudinary.com; connect-src 'self'{socket}{extra}{frame}")


# Public details that change rarely. Availability, quotes and everything signed-in are never cached.
SHAREABLE = re.compile(r"^/api/v1/public/(platform|plans|tenants/[-\w]+(/(categories|branches|reviews))?)/$")
PUBLIC_API_SECONDS = 30


class PlatformGateMiddleware:
    """The platform console API answers only under a live secret prefix; anything else gets a plain 404."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/v1/platform/"):
            from apps.accounts import gate

            if not gate.allows(request):
                response = JsonResponse({"detail": "Not found."}, status=404)
                response["Cache-Control"] = "no-store"
                return response
        return self.get_response(request)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def shareable(request, response) -> bool:
        return (request.method in ("GET", "HEAD") and response.status_code == 200
                and "Authorization" not in request.headers and bool(SHAREABLE.match(request.path)))

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        path = request.path
        if path.startswith("/api/v1/"):
            # JSON and downloads only: nothing here should ever load or run anything.
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            if self.shareable(request, response):
                response.headers.setdefault("Cache-Control", f"public, max-age={PUBLIC_API_SECONDS}")
                patch_vary_headers(response, ["Authorization"])
            else:
                response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
            response.headers.setdefault("X-Robots-Tag", "noindex")
        elif not path.startswith(("/api/", "/admin/")):  # the optional API docs and admin need inline scripts
            response.headers.setdefault("Content-Security-Policy", page_policy())
            if response.get("Content-Type", "").startswith("text/html"):
                response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return response
