"""Two-factor sign-in with an authenticator app (RFC 6238: SHA-1, 6 digits, 30 seconds) and one-use backup codes.

The shared secret is stored encrypted with a key derived from DJANGO_SECRET_KEY, so a copy of the database alone
cannot produce codes. Changing that key therefore switches two-factor sign-in off for nobody but breaks it for
everybody: reset it with `manage.py reset_two_factor <email>`.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from .models import BackupCode, Role, TwoFactor

STEP, DIGITS, WINDOW = 30, 6, 1
BACKUP_CODES = 10


def allowed(user) -> bool:
    """Staff and administrators. Customers sign in with a password or Google."""
    return user.role != Role.CUSTOMER


def enabled(user) -> bool:
    return TwoFactor.objects.filter(user=user, confirmed_at__isnull=False).exists()


def _cipher() -> Fernet:
    key = hashlib.sha256(b"two-factor:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def uri(secret: str, account: str, issuer: str) -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")


def begin(user) -> str:
    """Store a new unconfirmed secret and return it. Does nothing to sign-in until a code confirms it."""
    secret = new_secret()
    TwoFactor.objects.update_or_create(
        user=user, defaults={"secret": _cipher().encrypt(secret.encode()).decode(), "confirmed_at": None,
                             "last_step": 0})
    return secret


@transaction.atomic
def verify_app_code(user, code: str, *, now: float | None = None) -> bool:
    """True once per code: a code that was already used (or an older one) is refused."""
    record = TwoFactor.objects.select_for_update().filter(user=user).first()
    if record is None or not (code.isdigit() and len(code) == DIGITS):
        return False
    try:
        secret = _cipher().decrypt(record.secret.encode()).decode()
    except InvalidToken:
        return False
    current = int((now if now is not None else time.time()) // STEP)
    for step in range(current - WINDOW, current + WINDOW + 1):
        if step > record.last_step and hmac.compare_digest(code_at(secret, step), code):
            record.last_step = step
            record.save(update_fields=["last_step"])
            return True
    return False


def _normalise(code: str) -> str:
    return code.replace("-", "").replace(" ", "").lower()


def use_backup_code(user, code: str) -> bool:
    code = _normalise(code)
    if len(code) != 10:
        return False
    for item in BackupCode.objects.filter(user=user, used_at__isnull=True):
        if check_password(code, item.code_hash):
            return bool(BackupCode.objects.filter(pk=item.pk, used_at__isnull=True).update(used_at=timezone.now()))
    return False


def verify(user, code: str) -> bool:
    code = code.strip()
    return verify_app_code(user, _normalise(code)) or use_backup_code(user, code)


def new_backup_codes(user) -> list[str]:
    """Replace all backup codes. Only their hashes are kept, so they are shown this once."""
    codes = [secrets.token_hex(5) for _ in range(BACKUP_CODES)]
    with transaction.atomic():
        BackupCode.objects.filter(user=user).delete()
        BackupCode.objects.bulk_create([BackupCode(user=user, code_hash=make_password(c)) for c in codes])
    return [f"{c[:5]}-{c[5:]}" for c in codes]


@transaction.atomic
def switch_off(user) -> None:
    TwoFactor.objects.filter(user=user).delete()
    BackupCode.objects.filter(user=user).delete()
