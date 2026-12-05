"""Resolves the *public* tenant for unauthenticated website APIs.

Authenticated tenant identity always comes from the user's record, never from a header.
"""
from urllib.parse import urlsplit

from django.conf import settings
from django.http import JsonResponse

from apps.tenants.models import Tenant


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
    return ("default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; "
            "script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
            f"img-src 'self' data: blob: https://res.cloudinary.com; connect-src 'self'{socket}")


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        path = request.path
        if path.startswith("/api/v1/"):
            # JSON and downloads only: nothing here should ever load or run anything.
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            if not path.startswith("/api/v1/public/"):
                response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
            response.headers.setdefault("X-Robots-Tag", "noindex")
        elif not path.startswith(("/api/", "/admin/")):  # the optional API docs and admin need inline scripts
            response.headers.setdefault("Content-Security-Policy", page_policy())
            if response.get("Content-Type", "").startswith("text/html"):
                response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return response
