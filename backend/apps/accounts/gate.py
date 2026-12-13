"""The platform console's secret address prefix.

A visitor who clicks the hidden spot on the website five times asks the server for a new secret. The console, and
every API call it makes, only answers under that secret. Signing out revokes it. The secret is an extra barrier:
it never replaces signing in, and holding it proves nothing about who someone is.
"""
import hashlib
import hmac
import re
import secrets
import string
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import PlatformGate

HEADER = "X-Platform-Gate"
SHAPE = re.compile(r"^[A-Za-z0-9]{32}$")
ALPHABET = string.ascii_letters + string.digits
LENGTH = 32


class TooManyOpen(Exception):
    pass


def _digest(value: str) -> str:
    return hmac.new(b"platform-gate:" + settings.SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()


def generate() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def open_gate(requester: str = "") -> str:
    """Create a new secret and return it. It is not stored anywhere in readable form, so this is the only time."""
    now = timezone.now()
    with transaction.atomic():
        PlatformGate.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
        if PlatformGate.objects.filter(revoked_at__isnull=True, expires_at__gt=now).count() >= settings.PLATFORM_GATE_MAX_OPEN:
            raise TooManyOpen
        for _ in range(5):
            secret = generate()
            try:
                with transaction.atomic():
                    PlatformGate.objects.create(secret_hash=_digest(secret), expires_at=now + timedelta(minutes=settings.PLATFORM_GATE_MINUTES),
                                                requested_from=_digest(requester)[:64] if requester else "")
                return secret
            except IntegrityError:
                continue
    raise TooManyOpen


def is_valid(secret: str | None) -> bool:
    if not secret or not SHAPE.match(secret):
        return False
    return PlatformGate.objects.filter(secret_hash=_digest(secret), revoked_at__isnull=True, expires_at__gt=timezone.now()).exists()


def from_request(request) -> str | None:
    return request.headers.get(HEADER) if request is not None else None


def allows(request) -> bool:
    if not settings.PLATFORM_GATE_REQUIRED:  # only ever switched off by the automated tests of other features
        return True
    return is_valid(from_request(request))


def console_ok(request, user) -> bool:
    """Who may sign in where: the platform administrator only through the secret address, everyone else only
    through their own company pages, never through the console's."""
    if user.is_platform_admin:
        return allows(request)
    return not from_request(request)


def revoke(secret: str | None) -> None:
    if secret and SHAPE.match(secret):
        PlatformGate.objects.filter(secret_hash=_digest(secret), revoked_at__isnull=True).update(revoked_at=timezone.now())
