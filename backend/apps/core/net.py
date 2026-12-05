"""The caller's network address. X-Forwarded-For is believed only for as many proxies as we say we have."""
import ipaddress

from django.conf import settings


def client_ip(request) -> str | None:
    if request is None:
        return None
    candidate = request.META.get("REMOTE_ADDR")
    hops = settings.TRUSTED_PROXY_COUNT
    if hops:
        chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(chain) >= hops:
            candidate = chain[-hops]  # added by our outermost proxy; anything further left is client supplied
    try:
        return str(ipaddress.ip_address(candidate))
    except (ValueError, TypeError):
        return None
