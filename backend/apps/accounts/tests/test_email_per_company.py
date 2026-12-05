"""One email address may have a separate account with each company."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts import services
from apps.accounts.models import Role, User
from apps.tenants.models import Tenant

pytestmark = pytest.mark.django_db
PW = "Str0ng-Passw0rd!x"


@pytest.fixture
def two():
    cache.clear()
    a = Tenant.objects.create(name="Alpha Cars", slug="alpha", country="SL", status="active")
    b = Tenant.objects.create(name="Beta Cars", slug="beta", country="SL", status="active")
    return a, b


def client(slug=None):
    c = APIClient()
    if slug:
        c.defaults["HTTP_X_TENANT_SLUG"] = slug
    return c


def make(tenant, password=PW, email="sam@example.com"):
    return User.objects.create_user(email, password, full_name="Sam", role=Role.CUSTOMER, tenant=tenant,
                                    is_email_verified=True)


def login(slug, password=PW):
    return client(slug).post("/api/v1/auth/login/", {"email": "sam@example.com", "password": password}, format="json")


def test_same_email_registers_with_each_company(two):
    for slug in ("alpha", "beta"):
        body = {"full_name": "Sam", "email": "sam@example.com", "phone": "+23276000000", "password": PW,
                "confirm_password": PW, "country": "SL", "accept_terms": True}
        assert client(slug).post("/api/v1/auth/register/", body, format="json").status_code == 202
    assert User.objects.filter(email="sam@example.com").count() == 2


def test_each_website_opens_only_its_own_account(two):
    a, b = two
    make(a), make(b, "Another-Passw0rd!9")
    assert login("alpha").data["user"]["tenant_slug"] == "alpha"
    assert login("beta").status_code == 401  # alpha's password does not open beta
    assert login("beta", "Another-Passw0rd!9").data["user"]["tenant_slug"] == "beta"
    assert login(None, "Another-Passw0rd!9").data["user"]["tenant_slug"] == "beta"  # only one matches


def test_platform_sign_in_asks_which_company_only_after_the_right_password(two):
    a, b = two
    make(a), make(b)
    r = login(None)
    assert r.status_code == 409 and [c["slug"] for c in r.data["error"]["details"]] == ["alpha", "beta"]
    assert login(None, "wrong-password").status_code == 401


def test_password_reset_changes_only_the_account_of_that_website(two):
    a, b = two
    first, second = make(a), make(b)
    code = services.issue_code(second, "password_reset")
    body = {"email": "sam@example.com", "code": code, "new_password": "Fresh-Passw0rd!77"}
    assert client("alpha").post("/api/v1/auth/password-reset/confirm/", body, format="json").status_code == 400
    assert client("beta").post("/api/v1/auth/password-reset/confirm/", body, format="json").status_code == 200
    first.refresh_from_db(), second.refresh_from_db()
    assert first.check_password(PW) and second.check_password("Fresh-Passw0rd!77")


def test_one_company_still_cannot_hold_the_same_email_twice(two):
    from django.db import IntegrityError, transaction

    make(two[0])
    with pytest.raises(IntegrityError), transaction.atomic():
        make(two[0])


def test_superuser_lookup_means_the_platform_account(two):
    make(two[0], email="root@example.com")
    root = User.objects.create_superuser("root@example.com", PW, full_name="Root")
    assert User.objects.get_by_natural_key("Root@Example.com") == root
