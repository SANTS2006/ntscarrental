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


def _identity(tenant) -> dict:
    """Who the email is from: a company's own details, or the platform's. Only what has been filled in is used."""
    from apps.core import storage
    from apps.tenants.models import PlatformSettings

    if tenant:
        logo = storage.public_url(tenant.logo) if tenant.logo else ""
        return {"brand": tenant.name, "color": tenant.primary_color, "logo": logo, "email": tenant.contact_email,
                "phone": tenant.contact_phone, "address": tenant.address, "home": site_url(f"/rentals/{tenant.slug}")}
    ps = PlatformSettings.load()
    return {"brand": ps.platform_name, "color": settings.PLATFORM_BRAND_COLOR, "logo": site_url("/logo-160.webp"),
            "email": ps.contact_email, "phone": ps.contact_phone, "address": "", "home": site_url("/")}


def render_branded(*, heading: str, paragraphs: list[str], tenant=None, code: str = "", link: str = "",
                   link_label: str = "") -> str:
    """Branded HTML email. A company's emails carry its own name, logo, colour and contact details; the platform's
    carry the platform's. All dynamic text is escaped, and the layout uses tables so mail programs show it alike."""
    who = _identity(tenant)
    color, brand = escape(who["color"]), escape(who["brand"])
    body = "".join(f"<p style='margin:0 0 14px;line-height:1.55'>{escape(p)}</p>" for p in paragraphs)
    code_html = (
        f"<p style='font-size:28px;letter-spacing:6px;font-weight:700;color:{color};margin:18px 0'>{escape(code)}</p>"
        if code else ""
    )
    href = site_url(link) if link else who["home"]  # with nothing specific to open, the website the email is about
    label = link_label or ("Open" if link else "Visit our website")
    button = (
        f"<p style='margin:22px 0 8px'><a href='{escape(href)}' style='display:inline-block;background:{color};"
        f"color:#fff;padding:12px 24px;border-radius:8px;text-decoration:none;font-weight:700'>{escape(label)}</a></p>"
        f"<p style='margin:0;font-size:12px;color:#6b7280;word-break:break-all'>{escape(href)}</p>"
    )
    logo = (f"<img src='{escape(who['logo'])}' alt='' width='36' height='36' "
            f"style='vertical-align:middle;border-radius:8px;background:#fff;margin-right:10px'>" if who["logo"] else "")
    details = "<br>".join(escape(x) for x in (who["address"], who["phone"], who["email"]) if x)
    return (
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:#f3f4f6;padding:24px 0'>"
        "<tr><td align='center'>"
        "<table role='presentation' width='560' cellpadding='0' cellspacing='0' "
        "style='max-width:100%;background:#fff;border-radius:12px;overflow:hidden;font-family:Arial,sans-serif'>"
        f"<tr><td style='background:{color};color:#fff;padding:18px 24px;font-size:18px;font-weight:700'>{logo}{brand}</td></tr>"
        f"<tr><td style='padding:28px 24px;color:#111827;font-size:15px'><h2 style='margin:0 0 16px;font-size:21px'>{escape(heading)}</h2>"
        f"{body}{code_html}{button}</td></tr>"
        f"<tr><td style='padding:16px 24px;background:#f9fafb;color:#6b7280;font-size:12px;line-height:1.6;border-top:1px solid #e5e7eb'>"
        f"<strong style='color:#374151'>{brand}</strong>{'<br>' + details if details else ''}<br>"
        f"If you did not expect this email you can ignore it.</td></tr>"
        "</table></td></tr></table>"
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
