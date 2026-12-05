import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.tenants.models import PlatformSettings, Tenant

PW = "Str0ng-Pass-Phrase!"
COOKIE = "rental_refresh"
CSRF = {"HTTP_X_REQUESTED_WITH": "rental-app"}


@pytest.fixture
def user(db):
    t = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active")
    return User.objects.create_user("a@a.test", PW, full_name="A", role=Role.COMPANY_ADMIN, tenant=t)


def login(c, cookie=True):
    extra = {"HTTP_X_SESSION_COOKIE": "1"} if cookie else {}
    return c.post("/api/v1/auth/login/", {"email": "a@a.test", "password": PW}, format="json", **extra)


def refresh(c, **extra):
    return c.post("/api/v1/auth/session/refresh/", **(CSRF if not extra else extra))


def test_browser_login_keeps_refresh_token_out_of_the_body(user):
    c = APIClient()
    r = login(c)
    assert r.status_code == 200 and "refresh" not in r.data and r.data["access"]
    cookie = r.cookies[COOKIE]
    assert cookie["httponly"] and cookie["samesite"] == "Strict" and cookie["path"] == "/api/v1/auth/"


def test_api_clients_still_receive_both_tokens_and_no_cookie(user):
    r = login(APIClient(), cookie=False)
    assert {"access", "refresh"} <= set(r.data) and COOKIE not in r.cookies


def test_cookie_restores_session_and_rotates(user):
    c = APIClient()
    first = login(c).cookies[COOKIE].value
    r = refresh(c)
    assert r.status_code == 200 and r.data["user"]["email"] == "a@a.test"
    second = r.cookies[COOKIE].value
    assert second != first
    c.cookies[COOKIE] = first  # replaying the used token fails
    assert refresh(c).status_code == 401


def test_cross_site_requests_without_the_header_are_refused(user):
    c = APIClient()
    login(c)
    assert c.post("/api/v1/auth/session/refresh/").status_code == 403
    assert c.post("/api/v1/auth/session/logout/").status_code == 403


def test_no_cookie_is_simply_signed_out(db):
    assert refresh(APIClient()).status_code == 204


def test_logout_ends_the_session(user):
    c = APIClient()
    token = login(c).cookies[COOKIE].value
    assert c.post("/api/v1/auth/session/logout/", **CSRF).status_code == 204
    c.cookies[COOKIE] = token
    assert refresh(c).status_code == 401


@pytest.mark.parametrize("change", ["user", "tenant"])
def test_disabled_user_or_suspended_company_cannot_restore(user, change):
    c = APIClient()
    login(c)
    if change == "user":
        User.objects.filter(pk=user.pk).update(is_active=False)
    else:
        Tenant.objects.filter(pk=user.tenant_id).update(status="suspended")
    assert refresh(c).status_code == 401


def test_platform_name_has_one_source(db, outbox, settings):
    from apps.core.email import send_templated

    settings.PLATFORM_NAME = "Seed Name"
    assert PlatformSettings.load().platform_name == "Seed Name"
    PlatformSettings.objects.update(platform_name="Saved Name")
    send_templated(to="x@y.test", subject="s", heading="h", paragraphs=["p"])
    assert outbox.messages[0]["sender"]["name"] == "Saved Name" and "Saved Name" in outbox.messages[0]["htmlContent"]
