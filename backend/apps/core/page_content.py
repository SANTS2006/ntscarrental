"""The words of the public pages, written as plain HTML inside the page.

Search engines and visitors without JavaScript get real content; the app replaces it when it starts. The central
website's words come from the same files the app uses (frontend/src/content); a company's come from the database.
Everything is escaped: company-written text can never become markup.
"""
import json
from functools import lru_cache

from django.conf import settings
from django.utils.html import escape

from apps.tenants.models import POLICY_KEYS

MAX_VEHICLES = 60


def tag(name: str, text) -> str:
    return f"<{name}>{escape(text)}</{name}>" if text else ""


def paragraphs(text: str) -> str:
    return "".join(tag("p", line.strip()) for line in (text or "").splitlines() if line.strip())


def items(rows) -> str:
    return f"<ul>{''.join(f'<li>{row}</li>' for row in rows)}</ul>" if rows else ""


def link(href: str, text: str) -> str:
    return f'<a href="{escape(href)}">{escape(text)}</a>'


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def content_file(name: str) -> dict:
    return _load(str(settings.BASE_DIR.parent / "frontend" / "src" / "content" / name))


def central(path: str, title: str, description: str) -> str:
    site, legal = content_file("site.json"), content_file("legal.json")
    out = [tag("h1", title), tag("p", description)]
    if path in ("", "features"):
        out += [tag("h2", f["title"]) + tag("p", f["text"]) for f in site.get("features", [])]
    if path in ("", "how-it-works"):
        out += [tag("h2", head) + tag("p", text) for head, text in site.get("steps", [])]
    if path == "faq":
        out += [tag("h2", q) + tag("p", a) for q, a in site.get("faq", [])]
    if path == "pricing":
        from apps.tenants.models import SubscriptionPlan

        out.append(items([escape(f"{p.name}: {p.currency} {p.price}, {p.get_billing_period_display().lower()}")
                          for p in SubscriptionPlan.objects.filter(is_active=True)]))
    if path.startswith("legal/"):
        doc = legal.get(path.split("/", 1)[1])
        if doc:
            out.append(tag("p", doc["intro"]))
            for section in doc["sections"]:
                out.append(tag("h2", section["heading"]))
                out += [tag("p", line) for line in section.get("text", [])]
                out.append(items([escape(item) for item in section.get("list", [])]))
    out.append(items([link(f"/{p}", label) for p, label in
                      (("", "Home"), ("features", "Features"), ("pricing", "Pricing"), ("faq", "FAQ"),
                       ("contact", "Contact"), ("legal/terms", "Terms of Use"), ("legal/privacy", "Privacy Policy"))]))
    return "".join(out)


def _vehicle_rows(tenant, base: str):
    from apps.fleet import services as fleet

    currency = getattr(getattr(tenant, "settings", None), "currency", "")
    return [f"{link(f'{base}/vehicles/{v.pk}', f'{v.name} ({v.year})')} "
            f"{escape(f'{v.category.name}, {v.branch.city}: {currency} {v.daily_rate} per day')}"
            for v in fleet.search_available(tenant).order_by("daily_rate", "name")[:MAX_VEHICLES]]


def company(tenant, rest: str, title: str) -> str:
    site = getattr(tenant, "site", None)
    base = f"/rentals/{tenant.slug}"
    out = [tag("p", tenant.name)]
    if not rest:
        out += [tag("h1", (site and site.hero_title) or f"Rent a car with {tenant.name}"),
                tag("p", site and (site.hero_subtitle or site.tagline)), paragraphs(site.about_text if site else ""),
                items(_vehicle_rows(tenant, base))]
    elif rest == "vehicles":
        out += [tag("h1", "Cars for rent"), items(_vehicle_rows(tenant, base))]
    elif rest.startswith("vehicles/"):
        from apps.fleet import services as fleet

        v = fleet.search_available(tenant).filter(pk=rest.split("/", 1)[1]).first()
        if v:
            out += [tag("h1", f"{v.name} ({v.year})"), paragraphs(v.description),
                    items([escape(x) for x in (f"{v.seats} seats", v.get_transmission_display(),
                                               v.get_fuel_type_display(), f"Pickup in {v.branch.city}")])]
    elif rest == "about":
        out += [tag("h1", f"About {tenant.name}"), paragraphs(site.about_text if site else "")]
    elif rest == "faq":
        out.append(tag("h1", "Frequently asked questions"))
        out += [tag("h2", f.get("q")) + paragraphs(f.get("a", "")) for f in (site.faqs if site else [])]
    elif rest.startswith("policies/"):
        key = rest.split("/", 1)[1]
        if key in POLICY_KEYS and site:
            out += [tag("h1", f"{key.title()} policy"), paragraphs(site.policies.get(key, ""))]
    else:
        out.append(tag("h1", title))
    if rest == "contact":
        out.append(items([escape(x) for x in (tenant.contact_phone, tenant.contact_email, tenant.address) if x]))
    out.append(items([link(f"{base}{p}", label) for p, label in
                      (("", "Home"), ("/vehicles", "Vehicles"), ("/about", "About"), ("/faq", "FAQ"),
                       ("/contact", "Contact"))]))
    return "".join(out)


def for_path(path: str, title: str, description: str) -> str:
    """The HTML for a listed (public) page, or "" for anything else."""
    from apps.tenants.models import Tenant

    path = path.strip("/")
    parts = path.split("/")
    if parts[0] != "rentals":
        return central(path, title.split(" | ")[0], description)
    tenant = Tenant.objects.filter(slug=parts[1], status__in=Tenant.LIVE_STATUSES
                                   ).select_related("site", "settings").first()
    return company(tenant, "/".join(parts[2:]), title.split(" | ")[0]) if tenant else ""
