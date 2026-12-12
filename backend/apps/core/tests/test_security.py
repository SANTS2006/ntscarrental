"""Phase 19: sweeps over every API route, plus the hardening added in this phase."""
import io
import uuid

import pytest
from django.apps import apps
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import URLPattern, get_resolver
from PIL import Image
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.core import checks, storage
from apps.core.net import client_ip
from apps.fleet.tests.test_fleet import PW, client, w  # noqa: F401
from apps.payments.models import Payment
from apps.rentals.tests.test_rentals import give_back, handover, ready, soon
from apps.reservations.tests.test_reservations import c  # noqa: F401

# Routes a signed-out visitor may reach. Anything else must refuse them. Add to this list deliberately.
PUBLIC = ("api/v1/public/", "api/v1/gate/open/", "api/v1/auth/login/", "api/v1/auth/google/", "api/v1/auth/register/",
          "api/v1/auth/verify-email/", "api/v1/auth/resend-code/", "api/v1/auth/password-reset/",
          "api/v1/auth/refresh/", "api/v1/auth/session/", "api/v1/payments/webhooks/", "api/v1/health/")
METHODS = ("get", "post", "put", "patch", "delete")


def routes(resolver=None, prefix=""):
    """(path template, url pattern) for every API route."""
    resolver = resolver or get_resolver()
    for p in resolver.url_patterns:
        text = prefix + str(p.pattern).lstrip("^").rstrip("$")
        if isinstance(p, URLPattern):
            if text.startswith("api/v1/") and "format" not in text and "drf_format_suffix" not in text:
                yield text, p
        else:
            yield from routes(p, text)


def fill(template: str, value: str) -> str:
    import re

    out = re.sub(r"\(\?P<\w+>[^)]*\)", value, template)
    out = re.sub(r"<(?:\w+:)?\w+>", lambda m: value, out)
    return "/" + out.replace("\\.", ".").replace("?", "")


def takes_an_id(template: str) -> bool:
    return "<" in template or "(?P" in template


def test_the_route_walker_sees_the_api():
    found = [t for t, _ in routes()]
    assert len(found) > 100 and any("reservations" in t for t in found) and any(takes_an_id(t) for t in found)


def test_signed_out_visitors_are_refused_everywhere_else(w):
    anonymous = APIClient()
    open_routes = []
    for template, _ in routes():
        if template.startswith(PUBLIC) or template == "api/v1/":
            continue
        url = fill(template, str(uuid.uuid4()))
        for method in METHODS:
            status = getattr(anonymous, method)(url).status_code
            if status not in (401, 403, 404, 405, 429):
                open_routes.append((method, url, status))
        cache.clear()
    assert not open_routes, open_routes


def _tenant_ids(tenant) -> dict:
    """Primary keys of rows that belong to `tenant`, by model."""
    found = {}
    for model in apps.get_models():
        if model._meta.app_label in ("audit",) or "tenant" not in {f.name for f in model._meta.fields}:
            continue
        pks = [str(pk) for pk in model._default_manager.filter(tenant=tenant).values_list("pk", flat=True)[:3]]
        if pks:
            found[model.__name__] = pks
    return found


@pytest.fixture
def busy(c, outbox):
    """Company A with a finished rental, a live booking, money and staff records."""
    done = ready(c)
    assert handover(c, done).status_code == 201
    assert give_back(c, done).status_code == 201
    soon(c, v="v2")
    return c


@pytest.mark.parametrize("intruder", ["admin_b", "custb", "cust2"])
def test_nobody_can_reach_another_accounts_records_by_id(busy, intruder):
    """Every route that takes an id, tried with company A's real ids by an outsider or another customer."""
    ids = _tenant_ids(busy["a"])
    assert {"Reservation", "Payment", "Receipt", "RentalAgreement", "Vehicle", "Branch"} <= set(ids)
    every_id = sorted({pk for pks in ids.values() for pk in pks})
    if intruder == "cust2":  # a customer of the same company: public catalogue ids are not secrets
        private = ("Reservation", "Payment", "Receipt", "RentalAgreement", "Refund", "DepositEntry")
        every_id = sorted({pk for name in private for pk in ids.get(name, [])})
    who = client(busy[intruder])
    before = {name: len(pks) for name, pks in _tenant_ids(busy["a"]).items()}
    leaks = []
    for template, _ in routes():
        if not takes_an_id(template) or template.startswith(PUBLIC):
            continue
        for pk in every_id:
            cache.clear()  # a 429 would hide whether the record itself is protected
            for method in METHODS:
                response = getattr(who, method)(fill(template, pk), {}, format="json")
                if response.status_code not in (403, 404, 405):  # refused outright, never merely "bad input"
                    leaks.append((method, template, response.status_code))
                assert response.status_code != 429
    assert not leaks, sorted(set(leaks))
    assert {name: len(pks) for name, pks in _tenant_ids(busy["a"]).items()} == before


def test_the_sweep_reaches_real_records(busy):
    """Control for the sweep above: the rightful administrator does get through on the same URLs."""
    every_id = sorted({pk for pks in _tenant_ids(busy["a"]).values() for pk in pks})
    who = client(busy["admin"])
    reached = set()
    for template, _ in routes():
        if takes_an_id(template) and not template.startswith(PUBLIC):
            reached |= {template for pk in every_id if who.get(fill(template, pk)).status_code == 200}
            cache.clear()
    with_ids = {t for t, _ in routes() if takes_an_id(t) and not t.startswith(PUBLIC)}
    print(f"reached {len(reached)} of {len(with_ids)} id routes: {sorted(reached)}")
    assert len(reached) >= 10, sorted(reached)


def test_lists_never_include_another_companys_rows(busy):
    secrets_of_a = {pk for name, pks in _tenant_ids(busy["a"]).items() for pk in pks if len(pk) == 36}
    who = client(busy["admin_b"])
    leaks = []
    for template, _ in routes():
        if takes_an_id(template) or template.startswith(PUBLIC):
            continue
        response = who.get("/" + template)
        if response.status_code == 200:
            body = response.content.decode(errors="ignore")
            leaks += [(template, pk) for pk in secrets_of_a if pk in body]
    assert not leaks, leaks[:10]


# ------------------------------------------------------------------ client address and rate limits
def test_forwarded_header_is_ignored_unless_a_proxy_is_declared(settings):
    request = APIRequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.9", REMOTE_ADDR="10.0.0.1")
    settings.TRUSTED_PROXY_COUNT = 0
    assert client_ip(request) == "10.0.0.1"
    settings.TRUSTED_PROXY_COUNT = 1
    assert client_ip(request) == "203.0.113.9"
    bad = APIRequestFactory().get("/", HTTP_X_FORWARDED_FOR="<script>", REMOTE_ADDR="10.0.0.1")
    assert client_ip(bad) is None


def test_changing_the_forwarded_header_does_not_dodge_the_login_limit(db):
    anonymous = APIClient()
    codes = [anonymous.post("/api/v1/auth/login/", {"email": f"x{i}@a.test", "password": "nope"}, format="json",
                            HTTP_X_FORWARDED_FOR=f"1.2.3.{i}").status_code for i in range(14)]
    assert codes[-1] == 429


def test_every_signed_out_write_endpoint_is_rate_limited():
    unlimited = []
    for template, pattern in routes():
        view = getattr(pattern.callback, "view_class", None) or getattr(pattern.callback, "cls", None)
        if view and issubclass(view, APIView) and template.startswith("api/v1/auth/") and view.authentication_classes == []:
            if not getattr(view, "throttle_scope", None) and "refresh/" not in template and "logout" not in template:
                unlimited.append(template)
    assert not unlimited


# ------------------------------------------------------------------ sessions
def test_password_change_signs_out_other_sessions(db):
    User.objects.create_user("p@a.test", PW, full_name="P", role="platform_admin")
    here, there = APIClient(), APIClient()
    cookie = {"HTTP_X_SESSION_COOKIE": "1"}
    csrf = {"HTTP_X_REQUESTED_WITH": "rental-app"}
    signed_in = here.post("/api/v1/auth/login/", {"email": "p@a.test", "password": PW}, format="json", **cookie)
    there.post("/api/v1/auth/login/", {"email": "p@a.test", "password": PW}, format="json", **cookie)
    here.credentials(HTTP_AUTHORIZATION=f"Bearer {signed_in.data['access']}")
    changed = here.post("/api/v1/auth/change-password/",
                        {"current_password": PW, "new_password": "Another-Long-Pass-91"}, format="json")
    assert changed.status_code == 200, changed.data
    here.credentials()
    assert there.post("/api/v1/auth/session/refresh/", **csrf).status_code == 401
    assert here.post("/api/v1/auth/session/refresh/", **csrf).status_code == 200


# ------------------------------------------------------------------ idempotency
def record(c, res, amount, key):
    return client(c["cashier1"]).post("/api/v1/payments/record/",
                                      {"reservation": str(res.id), "amount": amount, "method": "cash"},
                                      format="json", HTTP_IDEMPOTENCY_KEY=key)


def test_a_reused_key_never_hides_a_different_payment(c, outbox):
    res = soon(c)
    assert record(c, res, "100.00", "k1").status_code == 201
    assert record(c, res, "100.00", "k1").status_code == 200  # genuine retry
    assert record(c, res, "50.00", "k1").status_code == 400
    assert record(c, res, "50.00", "k" * 65).status_code == 400
    assert record(c, res, "50.00", "k2").status_code == 201
    assert Payment.objects.count() == 2


# ------------------------------------------------------------------ headers, limits, exposure
def test_security_headers(db):
    response = APIClient().get("/api/v1/auth/me/")
    assert response["Content-Security-Policy"].startswith("default-src 'none'")
    assert response["Cache-Control"] == "no-store" and response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff" and "camera=()" in response["Permissions-Policy"]


def test_django_admin_is_not_exposed(db):
    assert APIClient().get("/admin/login/").status_code == 404


def test_oversized_requests_are_refused(db, settings):
    settings.MAX_REQUEST_BYTES = 100
    response = APIClient().post("/api/v1/auth/login/", {"email": "a" * 200}, format="json")
    assert response.status_code == 413


def test_huge_image_dimensions_are_refused(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (60, 60)).save(buffer, "PNG")
    monkeypatch.setattr(storage, "MAX_PIXELS", 100)
    with pytest.raises(storage.UploadError):
        storage.validate_image(SimpleUploadedFile("a.png", buffer.getvalue()))


def test_deploy_checks_flag_a_weak_setup(settings):
    settings.SECRET_KEY, settings.REDIS_URL, settings.ENABLE_DJANGO_ADMIN = "short", "", True
    ids = {warning.id for warning in checks.deployment_checks(None)}
    assert {"rental.W001", "rental.W002", "rental.W004"} <= ids
