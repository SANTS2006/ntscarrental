"""Serving the website from Django, cross-site protection, email links and the built-in scheduler."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.core import scheduler
from apps.core.email import render_branded
from apps.tenants.models import PlatformSettings, Tenant

pytestmark = pytest.mark.django_db
INDEX = '<!doctype html><html lang="en"><head><title>x</title><meta name="description" content="old" /></head><body></body></html>'


@pytest.fixture
def tenant():
    return Tenant.objects.create(name="Acme Rentals", slug="acme", country="SL", status="active")


@pytest.fixture
def built(settings, tmp_path):
    (tmp_path / "index.html").write_text(INDEX, encoding="utf-8")
    settings.FRONTEND_DIST = tmp_path
    settings.FRONTEND_BASE_URL = "https://ntscarrental.onrender.com"


def test_public_page_gets_search_tags_and_security_headers(client, built):
    r = client.get("/pricing")
    html = r.content.decode()
    assert r.status_code == 200
    assert "Pricing | NTS Car Rental System</title>" in html and "<title>x</title>" not in html and 'content="old"' not in html
    assert 'href="https://ntscarrental.onrender.com/pricing"' in html
    assert "frame-ancestors 'none'" in r["Content-Security-Policy"]
    assert "wss://ntscarrental.onrender.com" in r["Content-Security-Policy"]


def test_private_and_unknown_pages(client, built):
    assert client.get("/platform/messages").status_code == 404  # the console exists only under its secret prefix
    r = client.get("/login")
    assert r.status_code == 200 and r["X-Robots-Tag"] == "noindex" and "noindex,nofollow" in r.content.decode()
    assert client.get("/no-such-page").status_code == 404
    assert client.get("/rentals/nobody").status_code == 404


def test_company_page_cannot_break_out_of_structured_data(client, built, tenant):
    tenant.name = "Acme </script><script>alert(1)</script>"
    tenant.save(update_fields=["name"])
    html = client.get(f"/rentals/{tenant.slug}").content.decode()
    assert "<script>alert(1)" not in html and "AutoRental" in html


def test_robots_and_sitemap(client, built):
    assert "Sitemap: https://ntscarrental.onrender.com/sitemap.xml" in client.get("/robots.txt").content.decode()
    assert "https://ntscarrental.onrender.com/legal/privacy" in client.get("/sitemap.xml").content.decode()


def test_other_websites_cannot_post():
    cache.clear()
    api = APIClient()
    PlatformSettings.load()
    body = {"name": "Ann", "email": "ann@example.com", "subject": "Hello", "message": "A long enough message."}
    bad = api.post("/api/v1/public/contact/", body, format="json", HTTP_ORIGIN="https://evil.example")
    assert bad.status_code == 403 and bad.json()["error"]["code"] == "cross_origin"
    assert api.post("/api/v1/public/contact/", body, format="json", HTTP_ORIGIN="http://testserver").status_code == 201
    allowed = api.get("/api/v1/public/platform/", HTTP_ORIGIN="https://evil.example")
    assert "Access-Control-Allow-Origin" not in allowed


def test_email_links_use_the_public_address(settings):
    settings.FRONTEND_BASE_URL = "https://ntscarrental.onrender.com"
    html = render_branded(heading="Reset", paragraphs=["x"], link="/forgot-password?step=code")
    assert "https://ntscarrental.onrender.com/forgot-password?step=code" in html and "localhost" not in html


def test_scheduler_runs_each_job_once_per_interval():
    cache.clear()
    first = scheduler.run_due()
    assert "expire-unpaid-reservations" in first and "database-backup" not in first  # backups are not configured
    assert scheduler.run_due() == []


def test_google_sign_in_is_allowed_only_when_configured(settings):
    from apps.core.middleware import page_policy

    settings.GOOGLE_OAUTH_CLIENT_ID = ""
    assert "google" not in page_policy()
    settings.GOOGLE_OAUTH_CLIENT_ID = "abc.apps.googleusercontent.com"
    policy = page_policy()
    assert "script-src 'self' https://accounts.google.com/gsi/client;" in policy
    assert "frame-src https://accounts.google.com/gsi/" in policy


def test_public_pages_carry_their_words_and_are_cached(client, settings, built, tenant):
    from apps.tenants.models import TenantSite

    TenantSite.objects.update_or_create(tenant=tenant, defaults={
        "hero_title": "Cars <b>for</b> everyone", "faqs": [{"q": "Deposit?", "a": "Yes."}]})
    page = settings.FRONTEND_DIST / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("<body>", '<body><div id="root"></div>'), encoding="utf-8")
    faq = client.get("/faq")
    assert "<h2>Does each company get its own website?</h2>" in faq.content.decode()
    assert faq["Cache-Control"] == "public, max-age=60"
    home = client.get(f"/rentals/{tenant.slug}").content.decode()
    assert "Cars &lt;b&gt;for&lt;/b&gt; everyone" in home and "<b>for</b>" not in home
    assert "<h2>Deposit?</h2>" in client.get(f"/rentals/{tenant.slug}/faq").content.decode()
    private = client.get("/login")
    assert "<main" not in private.content.decode() and private["Cache-Control"] == "no-cache"


def test_only_anonymous_public_details_may_be_cached(client, tenant):
    url = f"/api/v1/public/tenants/{tenant.slug}/"
    r = client.get(url)
    assert r["Cache-Control"] == "public, max-age=30" and "Authorization" in r["Vary"]
    assert client.get(url, HTTP_AUTHORIZATION="Bearer x")["Cache-Control"] == "no-store"
    assert client.get(f"/api/v1/public/tenants/{tenant.slug}/vehicles/")["Cache-Control"] == "no-store"
