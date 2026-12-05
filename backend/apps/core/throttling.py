from rest_framework.throttling import UserRateThrottle


class SensitiveWriteThrottle(UserRateThrottle):
    """A tighter limit on changes to staff, companies, refunds and salaries. Reading is not affected."""

    scope = "admin_write"

    def allow_request(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return super().allow_request(request, view)
