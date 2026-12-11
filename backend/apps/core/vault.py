"""Encrypts secrets kept in the database, such as a company's payment credentials.

The key is derived from DJANGO_SECRET_KEY, separately from every other use of it, and never leaves the server.
Changing DJANGO_SECRET_KEY makes stored credentials unreadable: they must be entered again.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _cipher() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"vault:" + settings.SECRET_KEY.encode()).digest()))


def encrypt(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _cipher().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""
