"""Audit helper. Callers must never pass passwords, tokens or payment secrets in metadata."""
import json

from django.core.serializers.json import DjangoJSONEncoder

from .models import AuditLog
from apps.core.net import client_ip  # also used by callers as audit.client_ip

FORBIDDEN_KEYS = {"password", "token", "secret", "access", "refresh", "pin", "authorization"}


def _scrub(value):
    """Redact secret-looking keys and coerce to JSON-safe types (UUID, datetime, Decimal...)."""
    if isinstance(value, dict):
        return {str(k): ("[redacted]" if str(k).lower() in FORBIDDEN_KEYS else _scrub(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def record(action, *, request=None, user=None, tenant=None, branch=None, resource=None,
           resource_type="", resource_id="", metadata=None, before=None, after=None):
    if user is None and request is not None and request.user.is_authenticated:
        user = request.user
    if resource is not None:
        resource_type = resource_type or resource.__class__.__name__
        resource_id = resource_id or str(resource.pk)
    return AuditLog.objects.create(
        user=user,
        tenant=tenant or getattr(user, "tenant", None),
        branch=branch,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=client_ip(request),
        metadata=_scrub(metadata or {}),
        before=_scrub(before) if before else None,
        after=_scrub(after) if after else None,
    )
