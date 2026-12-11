"""Monime gateway adapter (https://docs.monime.io, API release caph.2025-08-23).

VERIFIED against the docs: base URL, Bearer token + Monime-Space-Id headers, Idempotency-Key on creation,
POST /v1/checkout-sessions, GET /v1/checkout-sessions/{id}, session statuses
(pending/completed/cancelled/expired), webhook signature scheme (see `verify_signature`).

NOT documented (so handled defensively, never guessed):
  * whether `price.value` is in major or minor units -> MONIME_AMOUNT_UNIT must be set explicitly
    ("minor" or "major"); until it is, initiating a payment is refused.
  * exact line-item shape (docs examples disagree on price/unitPrice) -> we send the quickstart shape.
  * refunds: Monime documents no refund endpoint, so refunds are recorded and settled manually.
Anything marked here must be confirmed with a real sandbox payment before going live.
"""
import base64
import hashlib
import hmac
import contextlib
import contextvars
import time
from decimal import Decimal

import requests
from django.conf import settings

TIMEOUT = 20
MAX_AGE_SECONDS = 300  # documented replay window
MAX_FUTURE_SECONDS = 60


# A company's own Monime space for the duration of one operation; outside it the platform's settings apply.
_override: contextvars.ContextVar = contextvars.ContextVar("monime_override", default=None)


@contextlib.contextmanager
def tenant_credentials(tenant):
    """Use `tenant`'s own Monime credentials when it has saved them, else the platform's (older companies)."""
    from apps.core import vault

    cfg = getattr(tenant, "monime", None) if tenant is not None else None
    creds = None
    if cfg is not None:
        creds = {"token": vault.decrypt(cfg.access_token_enc), "space": cfg.space_id,
                 "secret": vault.decrypt(cfg.webhook_secret_enc) if cfg.webhook_secret_enc else "", "unit": cfg.amount_unit}
    token = _override.set(creds)
    try:
        yield
    finally:
        _override.reset(token)


def _cfg() -> dict:
    return _override.get() or {"token": settings.MONIME_ACCESS_TOKEN, "space": settings.MONIME_SPACE_ID,
                               "secret": settings.MONIME_WEBHOOK_SECRET, "unit": settings.MONIME_AMOUNT_UNIT}


class GatewayError(Exception):
    """Gateway unavailable, misconfigured or rejected the request (message is safe to log, not to show)."""


def is_configured() -> bool:
    c = _cfg()
    return bool(c["token"] and c["space"] and c["unit"] in ("minor", "major"))


def to_gateway_value(amount: Decimal) -> int:
    unit = _cfg()["unit"]
    if unit == "minor":
        return int((amount * 100).to_integral_value())
    if unit == "major":
        if amount != amount.to_integral_value():
            raise GatewayError("Fractional amounts are not supported when MONIME_AMOUNT_UNIT=major.")
        return int(amount)
    raise GatewayError("MONIME_AMOUNT_UNIT is not configured.")


def _headers(idempotency_key: str | None = None) -> dict:
    c = _cfg()
    h = {"Authorization": f"Bearer {c['token']}", "Monime-Space-Id": c["space"],
         "Content-Type": "application/json", "Monime-Version": settings.MONIME_VERSION}
    if idempotency_key:
        h["Idempotency-Key"] = idempotency_key
    return h


def _request(method: str, path: str, **kw) -> dict:
    if not is_configured():
        raise GatewayError("Monime is not configured.")
    try:
        resp = requests.request(method, f"{settings.MONIME_BASE_URL}{path}", timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise GatewayError(f"Monime request failed: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise GatewayError(f"Monime returned HTTP {resp.status_code}")
    try:
        body = resp.json()
    except ValueError as exc:
        raise GatewayError("Monime returned invalid JSON") from exc
    if not body.get("success", False) or "result" not in body:
        raise GatewayError("Monime reported failure")
    return body["result"]


def create_checkout_session(*, name: str, reference: str, amount: Decimal, currency: str, description: str,
                            success_url: str, cancel_url: str, metadata: dict, idempotency_key: str) -> dict:
    payload = {
        "name": name[:150], "reference": reference, "description": description[:1000],
        "lineItems": [{"type": "custom", "name": name[:150], "quantity": 1,
                       "price": {"currency": currency, "value": to_gateway_value(amount)}}],
        "successUrl": success_url[:255], "cancelUrl": cancel_url[:255], "metadata": metadata,
    }
    return _request("POST", "/v1/checkout-sessions", json=payload, headers=_headers(idempotency_key))


def get_checkout_session(session_id: str) -> dict:
    return _request("GET", f"/v1/checkout-sessions/{session_id}", headers=_headers())


def verify_signature(raw_body: bytes, header: str, *, now: float | None = None, secret: str | None = None) -> bool:
    """`monime-signature: t=<unix>,v1=<base64>`; v1 = base64(HMAC-SHA256(secret, f"{t}_{raw_body}")).

    Rejects bad format, stale (>300 s) or future (>60 s) timestamps, and any mismatch (constant-time compare).
    """
    secret = _cfg()["secret"] if secret is None else secret
    if not secret or not header:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    t, v1 = parts.get("t"), parts.get("v1")
    if not t or not v1 or not t.isdigit():
        return False
    age = (now if now is not None else time.time()) - int(t)
    if age > MAX_AGE_SECONDS or age < -MAX_FUTURE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), t.encode() + b"_" + raw_body, hashlib.sha256).digest()
    try:
        given = base64.b64decode(v1, validate=True)
    except ValueError:
        return False
    return hmac.compare_digest(expected, given)
