"""Business logic for verification codes, registration, Google sign-in and session revocation."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.audit import services as audit
from apps.core.email import send_templated

from .models import ConsentRecord, EmailCode, Role, User

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I to avoid transcription errors
CODE_LENGTH = 6


class CodeError(Exception):
    """Raised with a user-safe message when a code cannot be accepted."""


def _hash_code(code: str, purpose: str, user_id) -> str:
    msg = f"{purpose}:{user_id}:{code.upper()}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def issue_code(user: User, purpose: str, new_email: str = "") -> str | None:
    """Create a fresh code, invalidating older ones. Returns None while inside the resend cooldown."""
    now = timezone.now()
    cooldown = timedelta(seconds=settings.VERIFICATION_RESEND_COOLDOWN_SECONDS)
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)  # serialise concurrent resends
        recent = EmailCode.objects.filter(user=user, purpose=purpose, created_at__gt=now - cooldown).exists()
        if recent:
            return None
        EmailCode.objects.filter(user=user, purpose=purpose, consumed_at__isnull=True).update(consumed_at=now)
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        EmailCode.objects.create(
            user=user, purpose=purpose, new_email=new_email.lower(),
            code_hash=_hash_code(code, purpose, user.pk),
            expires_at=now + timedelta(minutes=settings.VERIFICATION_CODE_TTL_MINUTES),
        )
    return code


def consume_code(user: User, purpose: str, code: str) -> EmailCode:
    """Validate and burn a code (single use, expiring, attempt-limited)."""
    now = timezone.now()
    failure = None
    with transaction.atomic():
        rec = (EmailCode.objects.select_for_update()
               .filter(user=user, purpose=purpose, consumed_at__isnull=True).order_by("-created_at").first())
        if rec is None or rec.expires_at < now:
            failure = "Invalid or expired code."
        elif rec.attempts >= settings.VERIFICATION_MAX_ATTEMPTS:
            failure = "Too many attempts. Request a new code."
        elif not hmac.compare_digest(rec.code_hash, _hash_code(code.strip(), purpose, user.pk)):
            rec.attempts += 1  # must be committed, so raise only AFTER leaving the atomic block
            rec.save(update_fields=["attempts"])
            failure = "Invalid or expired code."
        else:
            rec.consumed_at = now
            rec.save(update_fields=["consumed_at"])
            return rec
    raise CodeError(failure)


def consume_code_for(users: list, purpose: str, code: str) -> User:
    """Try the code against each account an email could mean, and return the one it belongs to."""
    failure = CodeError("Invalid or expired code.")
    for user in users:
        try:
            consume_code(user, purpose, code)
            return user
        except CodeError as exc:
            failure = exc
    raise failure


def send_verification_email(user: User) -> None:
    code = issue_code(user, EmailCode.Purpose.VERIFY_EMAIL)
    if code is None:
        return
    send_templated(
        to=user.email, subject="Verify your email", heading="Verify your email address",
        paragraphs=[f"Hi {user.full_name}, enter this code to verify your email. "
                    f"It expires in {settings.VERIFICATION_CODE_TTL_MINUTES} minutes and can be used once."],
        tenant=user.tenant, code=code,
        link=f"{site_pages(user)}/verify-email", link_label="Enter your code",
    )


def site_pages(user: User) -> str:
    """Where this person's sign-in pages are: their company's website, or the platform's."""
    return f"/rentals/{user.tenant.slug}" if user.tenant_id else ""


def reset_link(user: User) -> str:
    return f"{site_pages(user)}/forgot-password"


def send_password_reset_email(user: User) -> None:
    code = issue_code(user, EmailCode.Purpose.PASSWORD_RESET)
    if code is None:
        return
    send_templated(
        to=user.email, subject="Reset your password", heading="Password reset code",
        paragraphs=["Use this code to reset your password. If you did not request it, ignore this email."],
        tenant=user.tenant, code=code,
        link=f"{reset_link(user)}?step=code", link_label="Reset your password",
    )


def record_consent(user: User, request=None) -> None:
    ConsentRecord.objects.create(
        user=user, tenant=user.tenant, document="terms_and_privacy", version=settings.TERMS_VERSION,
        ip_address=audit.client_ip(request),
    )


def revoke_all_sessions(user: User) -> None:
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def note_login_ip(user: User, request) -> None:
    """Suspicious-login detection: alert when a login comes from an IP not seen on the previous login."""
    ip = audit.client_ip(request)
    previous = user.last_login_ip
    if ip and previous and ip != previous:
        audit.record("auth.new_ip_login", request=request, user=user, metadata={"ip": ip, "previous": previous})
        send_templated(
            to=user.email, subject="New sign-in to your account", heading="New sign-in detected",
            paragraphs=[f"Your account was just signed in from a new network address ({ip}). "
                        "If this was not you, reset your password immediately."],
            tenant=user.tenant, link=reset_link(user), link_label="Reset your password",
        )
    if ip and ip != previous:
        User.objects.filter(pk=user.pk).update(last_login_ip=ip)


# --- brute-force lockout (per email, shared across workers through the cache/Redis) ---
def _lock_key(email: str) -> str:
    return "login-fail:" + hashlib.sha256(email.lower().encode()).hexdigest()


def is_locked_out(email: str) -> bool:
    return cache.get(_lock_key(email), 0) >= settings.LOGIN_LOCKOUT_ATTEMPTS


def register_failed_login(email: str) -> None:
    key = _lock_key(email)
    cache.add(key, 0, settings.LOGIN_LOCKOUT_MINUTES * 60)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, settings.LOGIN_LOCKOUT_MINUTES * 60)


def clear_failed_logins(email: str) -> None:
    cache.delete(_lock_key(email))


def verify_google_token(raw_token: str) -> dict:
    """Validate a Google ID token (signature, audience, expiry). Isolated so tests can stub it."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    if not settings.GOOGLE_OAUTH_CLIENT_ID:
        raise ValueError("Google sign-in is not configured.")
    return id_token.verify_oauth2_token(raw_token, google_requests.Request(), settings.GOOGLE_OAUTH_CLIENT_ID)


def create_customer(*, tenant, email, password, full_name, phone="", address="", country="", google_sub=None,
                    verified=False, request=None, record_terms=True) -> User:
    with transaction.atomic():
        user = User.objects.create_user(
            email, password, full_name=full_name, phone=phone, address=address, country=country.upper(),
            role=Role.CUSTOMER, tenant=tenant, is_email_verified=verified, google_sub=google_sub,
        )
        if record_terms:  # staff-registered walk-ins have not accepted terms yet
            record_consent(user, request)
        audit.record("customer.registered", request=request, user=user, tenant=tenant, resource=user)
    return user


def generate_temp_password(length: int = 12) -> str:
    """Random, unguessable temporary password (letters+digits, guaranteed mixed case and a digit)."""
    upper, lower, digits = "ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789"
    chars = [secrets.choice(upper), secrets.choice(lower), secrets.choice(digits)]
    chars += [secrets.choice(upper + lower + digits) for _ in range(length - 3)]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)
