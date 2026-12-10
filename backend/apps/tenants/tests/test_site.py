import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.branches.models import Branch
from apps.tenants.models import SubscriptionPlan, Tenant, TenantSite

PW = "Str0ng-Pass-Phrase!"
URL = "/api/v1/company/site/"


def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def world(db):
    a = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active")
    b = Tenant.objects.create(name="Beta", slug="beta", country="SL", status="active")
    br = Branch.objects.create(tenant=a, name="HQ", code="HQ", country="SL", city="Freetown")
    return {
        "a": a, "b": b,
        "admin_a": User.objects.create_user("a@a.test", PW, full_name="A", role=Role.COMPANY_ADMIN, tenant=a),
        "admin_b": User.objects.create_user("b@b.test", PW, full_name="B", role=Role.COMPANY_ADMIN, tenant=b),
        "mgr_a": User.objects.create_user("m@a.test", PW, full_name="M", role=Role.BRANCH_MANAGER, tenant=a, branch=br),
        "root": User.objects.create_user("r@p.test", PW, full_name="R", role=Role.PLATFORM_ADMIN),
    }


def test_admin_updates_own_branding_and_site(world):
    r = client(world["admin_a"]).patch(URL, {
        "branding": {"primary_color": "#ff0000", "name": "Alpha Rentals"},
        "site": {"hero_title": "Drive more", "faqs": [{"q": "Deposit?", "a": "Yes."}],
                 "policies": {"terms": "Our terms"}, "whatsapp_number": "+23277111222"},
    }, format="json")
    assert r.status_code == 200, r.data
    world["a"].refresh_from_db()
    assert world["a"].primary_color == "#ff0000" and world["a"].name == "Alpha Rentals"
    assert TenantSite.objects.get(tenant=world["a"]).hero_title == "Drive more"
    assert AuditLog.objects.filter(action="tenant.site_updated", tenant=world["a"]).exists()


def test_edit_only_affects_own_company(world):
    client(world["admin_a"]).patch(URL, {"branding": {"name": "Changed"}}, format="json")
    world["b"].refresh_from_db()
    assert world["b"].name == "Beta"
    assert client(world["admin_b"]).get(URL).data["branding"]["name"] == "Beta"


def test_slug_and_status_cannot_be_changed_here(world):
    client(world["admin_a"]).patch(URL, {"branding": {"slug": "hijack", "status": "suspended"}}, format="json")
    world["a"].refresh_from_db()
    assert (world["a"].slug, world["a"].status) == ("alpha", "active")


@pytest.mark.parametrize("who", ["mgr_a", "root"])
def test_other_roles_cannot_edit(world, who):
    c = client(world[who])
    assert c.get(URL).status_code == 403
    assert c.patch(URL, {"branding": {"name": "x"}}, format="json").status_code == 403


def test_unauthenticated_rejected(db):
    assert APIClient().patch(URL, {}, format="json").status_code == 401


@pytest.mark.parametrize("site", [
    {"faqs": "nope"}, {"faqs": [{"q": "only q"}]}, {"faqs": [{"q": "", "a": "x"}]},
    {"policies": {"hacked": "x"}}, {"policies": {"terms": 5}}, {"whatsapp_number": "call me"},
    {"seo_title": "x" * 71},
])
def test_site_validation(world, site):
    assert client(world["admin_a"]).patch(URL, {"site": site}, format="json").status_code == 400


def test_invalid_branding_rolls_back_site_changes(world):
    r = client(world["admin_a"]).patch(URL, {"branding": {"primary_color": "red"},
                                             "site": {"hero_title": "Should not save"}}, format="json")
    assert r.status_code == 400
    assert not TenantSite.objects.filter(tenant=world["a"], hero_title="Should not save").exists()


def test_public_site_payload_and_suspended_hidden(world):
    client(world["admin_a"]).patch(URL, {"site": {"about_text": "We rent cars", "seo_title": "Alpha"}}, format="json")
    r = APIClient().get("/api/v1/public/tenants/alpha/")
    assert r.status_code == 200 and r.data["site"]["about_text"] == "We rent cars"
    world["a"].status = "suspended"
    world["a"].save()
    assert APIClient().get("/api/v1/public/tenants/alpha/").status_code == 403  # a safe code, so the website can show the "unavailable" page


def test_html_in_content_is_stored_as_plain_text_not_interpreted(world):
    payload = "<script>alert(1)</script>"
    client(world["admin_a"]).patch(URL, {"site": {"about_text": payload}}, format="json")
    assert APIClient().get("/api/v1/public/tenants/alpha/").data["site"]["about_text"] == payload  # frontend escapes


def test_public_plans_only_active(db):
    SubscriptionPlan.objects.create(name="Live", code="live", price=10)
    SubscriptionPlan.objects.create(name="Old", code="old", price=5, is_active=False)
    r = APIClient().get("/api/v1/public/plans/")
    assert [p["code"] for p in r.data] == ["live"]


def test_sitemap_lists_only_live_tenants(world):
    Tenant.objects.filter(slug="beta").update(status="suspended")
    xml = APIClient().get("/sitemap.xml").content.decode()
    assert "/rentals/alpha" in xml and "/rentals/beta" not in xml
    assert "/platform" not in xml and "/login" not in xml
