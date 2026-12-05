"""Brevo transactional email, delivered asynchronously via Celery.

Email bodies may contain one-time codes, so they are never logged.
"""
import logging

import requests
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.utils.html import escape

logger = logging.getLogger(__name__)
BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def platform_name() -> str:
    from apps.tenants.models import PlatformSettings  # local import: core loads before tenants

    return PlatformSettings.load().platform_name


def site_url(path: str = "") -> str:
    """The public address of a page. Every link in an email goes through here."""
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}{path}"


def render_branded(*, heading: str, paragraphs: list[str], tenant=None, code: str = "", link: str = "",
                   link_label: str = "") -> str:
    """Minimal branded HTML. All dynamic text is escaped."""
    color = tenant.primary_color if tenant else settings.PLATFORM_BRAND_COLOR
    brand = tenant.name if tenant else platform_name()
    body = "".join(f"<p style='margin:0 0 14px'>{escape(p)}</p>" for p in paragraphs)
    code_html = (
        f"<p style='font-size:28px;letter-spacing:6px;font-weight:700;color:{escape(color)}'>{escape(code)}</p>"
        if code else ""
    )
    # With nothing specific to open, point at the website the email is about.
    href = site_url(link or (f"/rentals/{tenant.slug}" if tenant else "/"))
    label = link_label or ("Open" if link else "Visit our website")
    button = (
        f"<p style='margin:22px 0 8px'><a href='{escape(href)}' style='display:inline-block;background:{escape(color)};"
        f"color:#fff;padding:11px 22px;border-radius:8px;text-decoration:none;font-weight:700'>{escape(label)}</a></p>"
        f"<p style='margin:0;font-size:12px;color:#6b7280;word-break:break-all'>{escape(href)}</p>"
    )
    return (
        f"<div style='font-family:Arial,sans-serif;max-width:560px;margin:auto;border:1px solid #e5e7eb'>"
        f"<div style='background:{escape(color)};color:#fff;padding:18px 24px;font-size:18px'>{escape(brand)}</div>"
        f"<div style='padding:24px;color:#111827'><h2 style='margin-top:0'>{escape(heading)}</h2>{body}{code_html}{button}</div>"
        f"<div style='padding:12px 24px;color:#6b7280;font-size:12px'>Sent by {escape(brand)}. "
        f"If you did not expect this email you can ignore it.</div></div>"
    )


def _post_to_brevo(payload: dict) -> None:
    resp = requests.post(
        BREVO_URL, json=payload, timeout=15,
        headers={"api-key": settings.BREVO_API_KEY, "accept": "application/json"},
    )
    resp.raise_for_status()


@shared_task(bind=True, autoretry_for=(requests.RequestException,), retry_backoff=True, max_retries=5)
def send_email_task(self, *, to: str, subject: str, html: str, sender_name: str, dedupe_key: str = "",
                    attachments: list | None = None) -> str:
    if not settings.BREVO_API_KEY:
        logger.error("Email NOT sent (BREVO_API_KEY not configured): subject=%r", subject)
        return "skipped"
    if dedupe_key and cache.get(f"email-sent:{dedupe_key}"):
        return "duplicate"  # a retry after a successful send must not send twice
    payload = {
        "sender": {"name": sender_name, "email": settings.BREVO_SENDER_EMAIL},
        "to": [{"email": to}],
        "subject": subject,
        "htmlContent": html,
    }
    if attachments:
        payload["attachment"] = attachments  # [{"name": ..., "content": base64}]
    _post_to_brevo(payload)
    if dedupe_key:
        cache.set(f"email-sent:{dedupe_key}", 1, 86400)
    return "sent"


def send_templated(*, to: str, subject: str, heading: str, paragraphs: list[str], tenant=None,
                   code: str = "", dedupe_key: str = "", attachments: list | None = None, link: str = "",
                   link_label: str = "") -> None:
    html = render_branded(heading=heading, paragraphs=paragraphs, tenant=tenant, code=code, link=link,
                          link_label=link_label)
    sender = tenant.name if tenant else platform_name()
    send_email_task.delay(to=to, subject=subject, html=html, sender_name=sender, dedupe_key=dedupe_key,
                          attachments=attachments)
