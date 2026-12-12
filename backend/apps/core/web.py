"""Serves the website's pages, with the title and description each one needs written into the HTML.

The pages are drawn by React, but search engines and link previews read the HTML first.
"""
import hashlib
import json
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.utils.html import escape
from django.views.decorators.http import require_safe

from apps.core import page_content, storage
from apps.tenants.models import POLICY_KEYS, PlatformSettings, Tenant

PAGE_CACHE_SECONDS = 60
SUMMARY = ("NTS Car Rental System gives car rental companies their own booking website and one system for vehicles, "
           "reservations, payments, customers and staff.")

CENTRAL = {
    "": ("Car rental booking and management software", SUMMARY),
    "features": ("Features", "Online booking, fleet management, payments, agreements, payroll and reports for car "
                             "rental companies."),
    "how-it-works": ("How it works", "How a rental company gets its own booking website and starts renting."),
    "pricing": ("Pricing", "Plans for car rental companies of every size."),
    "faq": ("Frequently asked questions", "Answers about using NTS Car Rental System for a car rental business."),
    "feedback": ("Feedback", "Tell NTS Car Rental System what you think of the platform."),
    "about": ("About us", SUMMARY),
    "contact": ("Contact us", "Send NTS Car Rental System a message about registering your car rental company."),
    "legal/terms": ("Terms of Use", "The terms for using NTS Car Rental System."),
    "legal/privacy": ("Privacy Policy", "How NTS Car Rental System handles personal information."),
}
# Real pages that search engines should not list.
PRIVATE = re.compile(r"^(login|forgot-password|change-password|platform(/.*)?|company(/.*)?|receipts/[^/]+|c/[^/]+"
                     r"|legal/(payment-refund|cookies|security|data-protection)"
                     r"|rentals/[^/]+/(login|register|verify-email|forgot-password|account(/.*)?))$")
TENANT_PAGES = {
    "": ("Car rental", "Rent a car online from {name}. Check availability, see prices and book."),
    "vehicles": ("Cars for rent", "Cars available to rent from {name}."),
    "about": ("About us", "About {name}."),
    "faq": ("Frequently asked questions", "Questions about renting from {name}."),
    "services": ("Services", "Services offered by {name}."),
    "events": ("Event and group hire", "Ask {name} about vehicles for events and groups."),
    "feedback": ("Feedback", "Tell {name} what you think of their service."),
    "contact": ("Contact us", "Contact {name} about renting a car."),
}


@dataclass
class Meta:
    title: str
    description: str = ""
    path: str | None = None  # set only for pages search engines should list
    status: int = 200
    data: dict | None = None  # structured data
    site_name: str = "NTS Car Rental System"  # a company's own pages carry the company's name, never the platform's
    image: str = ""


def describe(path: str) -> Meta:
    path = path.strip("/")
    base = settings.FRONTEND_BASE_URL
    if path in CENTRAL:
        title, description = CENTRAL[path]
        data = None
        if not path:
            data = {"@context": "https://schema.org", "@type": "Organization", "name": "NTS Car Rental System",
                    "url": f"{base}/", "logo": f"{base}/icon-512.png", "description": SUMMARY}
            contact = PlatformSettings.objects.values_list("contact_email", flat=True).first()
            if contact:
                data["email"] = contact
        return Meta(f"{title} | NTS Car Rental System", description, f"/{path}", data=data)
    if PRIVATE.match(path):
        company = re.match(r"rentals/([-\w]+)/", path)
        owner = company and Tenant.objects.filter(slug=company[1], status__in=Tenant.LIVE_STATUSES).first()
        return Meta(owner.name, site_name=owner.name) if owner else Meta("NTS Car Rental System")
    parts = path.split("/")
    if parts[0] == "rentals" and len(parts) >= 2 and re.fullmatch(r"[-a-zA-Z0-9_]+", parts[1]):
        found = _tenant(parts[1], "/".join(parts[2:]))
        if found:
            return found
    return Meta("Page not found | NTS Car Rental System", status=404)


def _tenant(slug: str, rest: str) -> Meta | None:
    tenant = Tenant.objects.filter(slug=slug, status__in=Tenant.LIVE_STATUSES).select_related("site").first()
    if tenant is None:
        return None
    site = getattr(tenant, "site", None)
    home = f"/rentals/{tenant.slug}"
    if rest in TENANT_PAGES:
        title, description = TENANT_PAGES[rest]
        description = description.format(name=tenant.name)
        data = None
        if not rest:
            title = (site and site.seo_title) or f"{tenant.name} | Car rental"
            description = (site and (site.seo_description or site.hero_subtitle)) or description
            data = {"@context": "https://schema.org", "@type": "AutoRental", "name": tenant.name,
                    "url": f"{settings.FRONTEND_BASE_URL}{home}"}
            for key, value in (("telephone", tenant.contact_phone), ("email", tenant.contact_email),
                               ("address", tenant.address)):
                if value:
                    data[key] = value
        else:
            title = f"{title} | {tenant.name}"
        return Meta(title, description, f"{home}/{rest}".rstrip("/"), data=data, site_name=tenant.name,
                    image=storage.public_url(tenant.logo))
    if re.fullmatch(r"vehicles/[0-9a-fA-F-]{36}", rest):
        return Meta(f"Vehicle | {tenant.name}", f"A car for rent from {tenant.name}.", f"{home}/{rest}",
                    site_name=tenant.name, image=storage.public_url(tenant.logo))
    if rest.startswith("policies/") and rest.split("/", 1)[1] in POLICY_KEYS:
        return Meta(f"Policy | {tenant.name}", f"A policy of {tenant.name}.", f"{home}/{rest}",
                    site_name=tenant.name, image=storage.public_url(tenant.logo))
    return None


def head_tags(meta: Meta) -> str:
    # data-seo marks what the app replaces with its own tags once it is running.
    def tag(element: str, **attrs) -> str:
        joined = " ".join(f'{key.rstrip("_")}="{escape(value)}"' for key, value in attrs.items())
        return f"<{element} data-seo {joined}>"

    if meta.path is None:
        return tag("meta", name="robots", content="noindex,nofollow")
    base = settings.FRONTEND_BASE_URL
    url = f"{base}{meta.path}"
    image = meta.image or (f"{base}/og-image.jpg" if meta.site_name == "NTS Car Rental System" else "")
    tags = [
        tag("meta", name="description", content=meta.description),
        tag("link", rel="canonical", href=url),
        tag("meta", property="og:type", content="website"),
        tag("meta", property="og:site_name", content=meta.site_name),
        tag("meta", property="og:title", content=meta.title),
        tag("meta", property="og:description", content=meta.description),
        tag("meta", property="og:url", content=url),
        *([tag("meta", property="og:image", content=image), tag("meta", name="twitter:image", content=image)] if image else []),
        tag("meta", name="twitter:card", content="summary_large_image"),
        tag("meta", name="twitter:title", content=meta.title),
        tag("meta", name="twitter:description", content=meta.description),
    ]
    if meta.data:
        # "<" is escaped so that text typed by a company can never close the script element.
        text = json.dumps(meta.data).replace("<", "\\u003c")
        tags.append(f'<script data-seo type="application/ld+json">{text}</script>')
    return "\n    ".join(tags)


@require_safe
def page(request, path: str = ""):
    """A website page. The platform console's pages exist only under a live secret prefix; anywhere else they are 404."""
    from apps.accounts import gate

    first, _, rest = path.partition("/")
    if gate.SHAPE.match(first):
        if not gate.is_valid(first):
            return _not_found()
        response = _page(request, rest)  # served exactly like the same page without the prefix, but never stored or shared
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response
    if first == "platform":
        return _not_found()
    return _page(request, path)


def _not_found():
    response = HttpResponse("Not found.", status=404, content_type="text/plain")
    response["Cache-Control"] = "no-store"
    return response


def _page(request, path: str):
    index = settings.FRONTEND_DIST / "index.html"
    if not index.is_file():
        return HttpResponse("The website has not been built. Run `npm run build` in the frontend folder.",
                            status=404, content_type="text/plain")
    # A listed page is kept for a minute so that a busy page does not ask the database each time. The build's
    # timestamp is part of the key, so a new deployment never serves the old page.
    key = "page:" + hashlib.sha256(f"{index.stat().st_mtime_ns}:{path.strip('/')}".encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return _response(cached, listed=True)
    meta = describe(path)
    html = index.read_text(encoding="utf-8")
    html = re.sub(r"<title>.*?</title>\s*", "", html, count=1, flags=re.S)
    html = re.sub(r'<meta name="description"[^>]*>\s*', "", html, count=1)
    head = f"<title data-seo>{escape(meta.title)}</title>\n    {head_tags(meta)}\n  </head>"
    html = html.replace("</head>", head, 1)
    listed = meta.path is not None and meta.status == 200
    if listed:
        body = page_content.for_path(meta.path, meta.title, meta.description)
        html = html.replace('<div id="root"></div>', f'<div id="root"><main class="wrap py-16">{body}</main></div>', 1)
        cache.set(key, html, PAGE_CACHE_SECONDS)
    return _response(html, listed=listed, status=meta.status)


def _response(html: str, *, listed: bool, status: int = 200) -> HttpResponse:
    response = HttpResponse(html, status=status)
    response["Cache-Control"] = f"public, max-age={PAGE_CACHE_SECONDS}" if listed else "no-cache"
    if not listed:
        response["X-Robots-Tag"] = "noindex"
    return response


@require_safe
def robots_txt(request):
    lines = ["User-agent: *", "Allow: /", "Allow: /api/v1/public/"]
    # The public API stays open so that search engines can draw the public pages.
    lines += [f"Disallow: {p}" for p in ("/api/", "/login", "/forgot-password", "/platform", "/company",
                                         "/change-password", "/c/", "/receipts/", "/rentals/*/login",
                                         "/rentals/*/register", "/rentals/*/verify-email",
                                         "/rentals/*/forgot-password", "/rentals/*/account")]
    lines.append(f"Sitemap: {settings.FRONTEND_BASE_URL}/sitemap.xml")
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")
