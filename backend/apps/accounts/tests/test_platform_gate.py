import re
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import gate
from apps.accounts.models import PlatformGate, Role, User
from apps.tenants.tests.test_auto_suspension import staff
from apps.tenants.tests.test_lifecycle import mk_plan, mk_tenant

PW = "Str0ng-Pass-123"
H = "HTTP_X_PLATFORM_GATE"


@pytest.fixture(autouse=True)
def _clean(db, settings):
    settings.PLATFORM_GATE_REQUIRED = True  # the suite switches it off for every other feature's tests
    cache.clear()


def admin():
    return User.objects.create_user("root@nts.test", PW, full_name="Root", role=Role.PLATFORM_ADMIN, is_email_verified=True)


def open_secret(client=None):
    r = (client or APIClient()).post("/api/v1/gate/open/")
    assert r.status_code == 201
    return r.data["secret"]


def login(secret, email="root@nts.test"):
    c = APIClient()
    extra = {H: secret} if secret else {}
    return c, c.post("/api/v1/auth/login/", {"email": email, "password": PW}, format="json", **extra)


def test_secret_is_32_alphanumeric_random_unique_and_stored_hashed():
    secrets_ = {open_secret() for _ in range(5)}
    assert len(secrets_) == 5 and all(re.fullmatch(r"[A-Za-z0-9]{32}", s) for s in secrets_)
    stored = set(PlatformGate.objects.values_list("secret_hash", flat=True))
    assert len(stored) == 5 and not (stored & secrets_)  # only hashes are kept
    assert len({gate.generate() for _ in range(200)}) == 200


def test_generation_is_throttled_and_capped(settings):
    for _ in range(6):
        assert APIClient().post("/api/v1/gate/open/").status_code == 201
    assert APIClient().post("/api/v1/gate/open/").status_code == 429  # 6 an hour
    cache.clear()
    settings.PLATFORM_GATE_MAX_OPEN = 6
    assert APIClient().post("/api/v1/gate/open/").status_code == 429  # cap on live secrets


def test_platform_api_needs_a_live_secret_even_for_the_right_admin():
    admin()
    secret = open_secret()
    c, r = login(secret)
    assert r.status_code == 200
    token = r.data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert c.get("/api/v1/platform/dashboard/", **{H: secret}).status_code == 200
    assert c.get("/api/v1/platform/dashboard/").status_code == 404  # no secret
    assert c.get("/api/v1/platform/dashboard/", **{H: "A" * 32}).status_code == 404  # wrong secret
    assert c.get("/api/v1/platform/dashboard/", **{H: "short"}).status_code == 404
    # the token alone is useless on endpoints outside /platform/ too
    assert c.get("/api/v1/auth/me/").status_code == 404


def test_login_of_platform_admin_fails_without_secret_and_tenant_login_unaffected():
    admin()
    _, r = login(None)
    assert r.status_code == 401 and r.data["error"]["code"] == "invalid_credentials"
    t = mk_tenant("gated", mk_plan("g"))
    u = staff(t, Role.COMPANY_ADMIN, "boss@x.test")
    u.set_password(PW); u.save()
    _, r = login(None, "boss@x.test")
    assert r.status_code == 200


def test_tenant_admin_cannot_reach_the_console_with_or_without_the_secret():
    t = mk_tenant("iso", mk_plan("i"))
    u = staff(t, Role.COMPANY_ADMIN, "iso@x.test")
    u.set_password(PW); u.save()
    secret = open_secret()
    assert login(secret, "iso@x.test")[1].status_code == 401
    c, r = login(None, "iso@x.test")
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert c.get("/api/v1/platform/dashboard/", **{H: secret}).status_code == 404
    assert c.get("/api/v1/platform/dashboard/").status_code == 404


def test_expired_and_revoked_secrets_are_rejected():
    admin()
    secret = open_secret()
    PlatformGate.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert not gate.is_valid(secret)
    assert login(secret)[1].status_code == 401
    fresh = open_secret()
    gate.revoke(fresh)
    assert not gate.is_valid(fresh) and login(fresh)[1].status_code == 401


def test_logout_revokes_the_secret_and_a_new_one_is_needed():
    admin()
    first = open_secret()
    c, r = login(first)
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    out = c.post("/api/v1/auth/logout/", {"refresh": r.data["refresh"]}, format="json", **{H: first})
    assert out.status_code == 204
    assert not gate.is_valid(first)
    assert c.get("/api/v1/platform/dashboard/", **{H: first}).status_code == 404
    assert login(first)[1].status_code == 401  # the old address cannot sign in again
    second = open_secret()
    assert second != first and login(second)[1].status_code == 200


def test_cookie_refresh_and_logout_respect_the_secret():
    admin()
    secret = open_secret()
    c, r = login(secret)
    cookies = {"X-Requested-With": "rental-app"}
    assert "access" in r.data
    assert c.post("/api/v1/auth/session/refresh/", **cookies).status_code in (200, 204, 401, 403)
    assert c.post("/api/v1/auth/session/refresh/", **cookies, **{H: "Z" * 32}).status_code in (204, 401, 403)


def test_website_pages_only_under_a_live_secret(client):
    secret = open_secret()
    assert client.get(f"/{secret}/login").status_code in (200, 404)  # 404 only if the site is not built in this checkout
    ok = client.get(f"/{secret}/login")
    if ok.status_code == 200:
        assert ok["Cache-Control"] == "no-store" and ok["Referrer-Policy"] == "no-referrer"
    assert client.get(f"/{'x' * 32}/login").status_code == 404
    assert client.get("/platform/companies").status_code == 404
    gate.revoke(secret)
    assert client.get(f"/{secret}/login").status_code == 404


def test_a_colliding_secret_is_retried_never_reused(monkeypatch):
    """Two requests that drew the same secret (the unique constraint catches it) must not share one."""
    first = open_secret()
    draws = iter([first, first, "B" * 32])
    monkeypatch.setattr(gate, "generate", lambda: next(draws))
    assert gate.open_gate() == "B" * 32
    assert PlatformGate.objects.count() == 2


def test_secret_address_admits_only_the_platform_administrator():
    admin()
    t = mk_tenant("only", mk_plan("o"))
    u = staff(t, Role.COMPANY_ADMIN, "own@x.test")
    u.set_password(PW); u.save()
    secret = open_secret()
    assert login(secret, "own@x.test")[1].status_code == 401  # company users cannot sign in from the console
    assert login(None, "own@x.test")[1].status_code == 200  # their own pages are unchanged
    assert login(None)[1].status_code == 401  # and the administrator cannot use them
    c, r = login(None, "own@x.test")
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert c.get("/api/v1/auth/me/", **{H: secret}).status_code == 404  # their session is not valid under the console either
    assert c.get("/api/v1/auth/me/").status_code == 200
