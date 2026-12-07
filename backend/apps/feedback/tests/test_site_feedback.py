import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.feedback.models import SiteFeedback
from apps.notifications.models import Notification
from apps.tenants.models import PlatformSettings, Tenant

PW = "Str0ng-Pass-Phrase!"
INBOX = "/api/v1/site-feedback/"
GOOD = {"name": "Ama", "email": "", "rating": 4, "message": "Easy to book, lovely cars."}


@pytest.fixture
def world(db):
    PlatformSettings.load()
    alpha = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active", contact_email="o@alpha.test")
    beta = Tenant.objects.create(name="Beta", slug="beta", country="SL", status="active")
    return {
        "root": User.objects.create_superuser("root@p.test", PW, full_name="Root"),
        "a": User.objects.create_user("a@a.test", PW, full_name="A", role=Role.COMPANY_ADMIN, tenant=alpha),
        "b": User.objects.create_user("b@b.test", PW, full_name="B", role=Role.COMPANY_ADMIN, tenant=beta),
        "acc": User.objects.create_user("c@a.test", PW, full_name="C", role=Role.ACCOUNTANT, tenant=alpha),
    }


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def send(url, **changes):
    return APIClient().post(url, {**GOOD, **changes}, format="json")


def test_company_feedback_reaches_its_admin_and_the_platform_but_not_other_companies(world, outbox):
    assert send("/api/v1/public/feedback/", message="About the platform").status_code == 201
    assert send("/api/v1/public/tenants/alpha/feedback/", message="About alpha").status_code == 201

    def messages(user, query=""):
        return sorted(m["message"] for m in client_for(user).get(INBOX + query).data["results"])

    assert messages(world["root"]) == ["About alpha", "About the platform"]
    assert messages(world["root"], "?site=platform") == ["About the platform"]
    assert messages(world["root"], "?site=companies") == ["About alpha"]
    assert messages(world["a"]) == ["About alpha"]
    assert messages(world["b"]) == []
    assert Notification.objects.filter(recipient=world["a"], link="/company/feedback").count() == 1
    sent = outbox.to("o@alpha.test")
    assert sent and "About alpha" not in sent[-1]["htmlContent"]


def test_rating_is_checked_and_robots_are_ignored(world):
    assert send("/api/v1/public/feedback/", rating=6).status_code == 400
    assert send("/api/v1/public/feedback/", rating=0).status_code == 400
    assert send("/api/v1/public/feedback/", message="hi").status_code == 400
    assert send("/api/v1/public/feedback/", company_website="x").status_code == 201
    assert SiteFeedback.objects.count() == 0


def test_only_the_owner_can_read_and_mark(world):
    send("/api/v1/public/tenants/alpha/feedback/")
    pk = SiteFeedback.objects.get().pk
    assert client_for(world["b"]).get(f"{INBOX}{pk}/").status_code == 404
    assert client_for(world["acc"]).get(INBOX).status_code == 403
    assert client_for(world["a"]).post(f"{INBOX}{pk}/read/").data["read_at"]
    assert client_for(world["root"]).post(f"{INBOX}{pk}/unread/").data["read_at"] is None
    assert APIClient().get(INBOX).status_code in (401, 403)


def test_company_manifest_and_search_pages(world):
    data = APIClient().get("/api/v1/public/tenants/alpha/manifest.webmanifest").json()
    assert data["name"] == "Alpha" and data["start_url"] == "/rentals/alpha" and len(data["icons"]) == 2
    assert APIClient().get("/api/v1/public/tenants/nope/manifest.webmanifest").status_code == 404
    sitemap = APIClient().get("/sitemap.xml").content.decode()
    assert "/feedback</loc>" in sitemap and "/rentals/alpha/feedback</loc>" in sitemap


def test_branded_email_uses_the_companys_own_details(world):
    from apps.core.email import render_branded

    alpha = Tenant.objects.get(slug="alpha")
    alpha.contact_phone, alpha.address = "+23277000000", "1 Main Road"
    html = render_branded(heading="Hello", paragraphs=["x"], tenant=alpha)
    assert "Alpha" in html and "+23277000000" in html and "1 Main Road" in html and "/rentals/alpha" in html
    name = PlatformSettings.load().platform_name
    assert name not in render_branded(heading="Hello", paragraphs=["x"], tenant=alpha)
    assert name in render_branded(heading="Hello", paragraphs=["x"])


def test_company_without_a_logo_gets_its_own_letter_icon_never_the_platforms(world):
    api = APIClient()
    r = api.get("/api/v1/public/tenants/alpha/icon-192.png")
    assert r.status_code == 200 and r["Content-Type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert api.get("/api/v1/public/tenants/alpha/icon-99.png").status_code == 404
    assert api.get("/api/v1/public/tenants/alpha/").json()["icon"] == "/api/v1/public/tenants/alpha/icon-180.png"
    icons = api.get("/api/v1/public/tenants/alpha/manifest.webmanifest").json()["icons"]
    assert all("/tenants/alpha/" in i["src"] for i in icons)


def test_company_pages_carry_the_companys_name_for_search_engines(world, settings, tmp_path):
    (tmp_path / "index.html").write_text("<html><head><title>x</title></head><body><div id=\"root\"></div></body></html>")
    settings.FRONTEND_DIST = tmp_path
    page = APIClient().get("/rentals/alpha/").content.decode()
    assert 'content="Alpha"' in page and 'og:site_name" content="NTS Car Rental System"' not in page
    assert "<title data-seo>Alpha</title>" in APIClient().get("/rentals/alpha/login").content.decode()
