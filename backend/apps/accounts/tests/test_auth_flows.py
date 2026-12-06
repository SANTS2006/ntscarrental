import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import ConsentRecord, EmailCode, Role, TwoFactor, User
from apps.audit.models import AuditLog
from apps.tenants.models import Tenant

PW = "Str0ng-Pass-Phrase!"
REG = {"full_name": "Jane Doe", "email": "jane@example.com", "phone": "+23277000000", "password": PW,
       "confirm_password": PW, "country": "SL", "accept_terms": True}


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Newton Car Rentals", slug="newton", country="SL", status="active")


@pytest.fixture
def api(tenant):
    c = APIClient()
    c.credentials()
    c.defaults["HTTP_X_TENANT_SLUG"] = "newton"
    return c


def register(api, **over):
    return api.post("/api/v1/auth/register/", {**REG, **over}, format="json")


def verify(api, outbox, email="jane@example.com"):
    return api.post("/api/v1/auth/verify-email/", {"email": email, "code": outbox.last_code(email)}, format="json")


def login(api, email="jane@example.com", pw=PW):
    return api.post("/api/v1/auth/login/", {"email": email, "password": pw}, format="json")


def test_register_sends_code_and_records_consent(api, outbox, tenant):
    r = register(api)
    assert r.status_code == 202
    user = User.objects.get(email="jane@example.com")
    assert user.role == Role.CUSTOMER and user.tenant == tenant and not user.is_email_verified
    assert ConsentRecord.objects.filter(user=user, document="terms_and_privacy").exists()
    assert len(outbox.last_code("jane@example.com")) == 6
    assert "Newton Car Rentals" in outbox.to("jane@example.com")[0]["htmlContent"]  # tenant branding


def test_registration_requires_terms_and_matching_passwords(api, outbox):
    assert register(api, accept_terms=False).status_code == 400
    assert register(api, confirm_password="different").status_code == 400
    assert register(api, password="12345678", confirm_password="12345678").status_code == 400
    assert not User.objects.filter(email="jane@example.com").exists()


def test_registration_needs_known_tenant(db, outbox):
    c = APIClient()
    assert register(c).status_code == 400
    c.defaults["HTTP_X_TENANT_SLUG"] = "ghost"
    assert register(c).status_code == 400


def test_duplicate_registration_does_not_reveal_account(api, outbox):
    first = register(api)
    second = register(api)
    assert first.status_code == second.status_code == 202 and first.data == second.data
    assert User.objects.filter(email="jane@example.com").count() == 1


def test_unverified_customer_blocked_then_allowed_after_verification(api, outbox):
    register(api)
    tokens = login(api).data
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert api.get("/api/v1/branches/").status_code == 403  # protected area needs verified email
    assert api.get("/api/v1/auth/me/").status_code == 200
    assert verify(api, outbox).status_code == 200
    assert api.get("/api/v1/auth/me/").data["is_email_verified"] is True


def test_code_is_single_use(api, outbox):
    register(api)
    code = outbox.last_code("jane@example.com")
    body = {"email": "jane@example.com", "code": code}
    assert api.post("/api/v1/auth/verify-email/", body, format="json").status_code == 200
    assert api.post("/api/v1/auth/verify-email/", body, format="json").status_code == 400


def test_code_expires(api, outbox):
    register(api)
    EmailCode.objects.update(expires_at=timezone.now() - timezone.timedelta(seconds=1))
    assert verify(api, outbox).status_code == 400


def test_code_attempt_limit_locks_even_correct_code(api, outbox, settings):
    settings.VERIFICATION_MAX_ATTEMPTS = 3
    register(api)
    good = outbox.last_code("jane@example.com")
    wrong = "AAAAAA" if good != "AAAAAA" else "BBBBBB"
    for _ in range(3):
        assert api.post("/api/v1/auth/verify-email/", {"email": "jane@example.com", "code": wrong},
                        format="json").status_code == 400
    assert api.post("/api/v1/auth/verify-email/", {"email": "jane@example.com", "code": good},
                    format="json").status_code == 400
    assert not User.objects.get(email="jane@example.com").is_email_verified


def test_code_stored_hashed(api, outbox):
    register(api)
    assert outbox.last_code("jane@example.com") not in EmailCode.objects.get().code_hash


def test_resend_respects_cooldown_and_invalidates_old_code(api, outbox, settings):
    register(api)
    api.post("/api/v1/auth/resend-code/", {"email": "jane@example.com"}, format="json")
    assert len(outbox.to("jane@example.com")) == 1  # inside cooldown: no second email
    settings.VERIFICATION_RESEND_COOLDOWN_SECONDS = 0
    old = outbox.last_code("jane@example.com")
    r = api.post("/api/v1/auth/resend-code/", {"email": "jane@example.com"}, format="json")
    assert r.status_code == 200 and len(outbox.to("jane@example.com")) == 2
    new = outbox.last_code("jane@example.com")
    if new != old:
        assert api.post("/api/v1/auth/verify-email/", {"email": "jane@example.com", "code": old},
                        format="json").status_code == 400


def test_resend_for_unknown_email_looks_identical(api, outbox):
    r = api.post("/api/v1/auth/resend-code/", {"email": "nobody@example.com"}, format="json")
    assert r.status_code == 200 and outbox.messages == []


def test_login_lockout_after_repeated_failures(api, outbox, settings):
    settings.LOGIN_LOCKOUT_ATTEMPTS = 3
    register(api)
    for _ in range(3):
        assert login(api, pw="wrong-password").status_code == 401
    assert login(api).status_code == 401  # correct password but locked out


def test_password_reset_flow_revokes_sessions(api, outbox, settings):
    settings.VERIFICATION_RESEND_COOLDOWN_SECONDS = 0
    register(api)
    refresh = login(api).data["refresh"]
    api.post("/api/v1/auth/password-reset/request/", {"email": "jane@example.com"}, format="json")
    r = api.post("/api/v1/auth/password-reset/confirm/", {
        "email": "jane@example.com", "code": outbox.last_code("jane@example.com"),
        "new_password": "Brand-New-Passw0rd!"}, format="json")
    assert r.status_code == 200
    assert login(api, pw=PW).status_code == 401 and login(api, pw="Brand-New-Passw0rd!").status_code == 200
    assert api.post("/api/v1/auth/refresh/", {"refresh": refresh}, format="json").status_code == 401


def test_password_reset_unknown_email_is_silent(api, outbox):
    r = api.post("/api/v1/auth/password-reset/request/", {"email": "ghost@example.com"}, format="json")
    assert r.status_code == 200 and outbox.messages == []


def test_logout_blacklists_refresh_token(api, outbox):
    register(api)
    tokens = login(api).data
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert api.post("/api/v1/auth/logout/", {"refresh": tokens["refresh"]}, format="json").status_code == 204
    assert api.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401


def test_refresh_rotation_blacklists_old_token(api, outbox):
    register(api)
    old = login(api).data["refresh"]
    assert api.post("/api/v1/auth/refresh/", {"refresh": old}, format="json").status_code == 200
    assert api.post("/api/v1/auth/refresh/", {"refresh": old}, format="json").status_code == 401  # replay


def test_email_change_requires_password_and_reverification(api, outbox):
    register(api)
    verify(api, outbox)
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {login(api).data['access']}")
    bad = api.post("/api/v1/auth/change-email/request/", {"new_email": "new@example.com", "password": "x"},
                   format="json")
    assert bad.status_code == 400
    api.post("/api/v1/auth/change-email/request/", {"new_email": "new@example.com", "password": PW}, format="json")
    assert User.objects.get(email="jane@example.com")  # unchanged until confirmed
    r = api.post("/api/v1/auth/change-email/confirm/", {"code": outbox.last_code("new@example.com")}, format="json")
    assert r.status_code == 200
    assert User.objects.filter(email="new@example.com").exists()
    assert outbox.to("jane@example.com")[-1]["subject"] == "Your email address was changed"


def test_deactivated_account_cannot_login(api, outbox):
    register(api)
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {login(api).data['access']}")
    assert api.post("/api/v1/auth/deactivate/", {"password": PW}, format="json").status_code == 204
    api.credentials()
    assert login(api).status_code == 401


def test_suspicious_login_from_new_ip_sends_alert(api, outbox):
    register(api)
    api.defaults["REMOTE_ADDR"] = "10.0.0.1"
    login(api)
    api.defaults["REMOTE_ADDR"] = "10.0.0.2"
    login(api)
    assert any(m["subject"] == "New sign-in to your account" for m in outbox.to("jane@example.com"))
    assert AuditLog.objects.filter(action="auth.new_ip_login").exists()


# --- Google OAuth ---
@pytest.fixture
def google(monkeypatch):
    claims = {"sub": "g-123", "email": "gina@example.com", "email_verified": True, "name": "Gina G"}
    monkeypatch.setattr("apps.accounts.services.verify_google_token", lambda raw: dict(claims))
    return claims


def test_google_registration_needs_no_agreement_box_and_records_no_consent(api, google, tenant):
    r = api.post("/api/v1/auth/google/", {"id_token": "t"}, format="json")
    assert r.status_code == 200
    assert not User.objects.get(email="gina@example.com").consents.exists()  # nothing is agreed on their behalf


def test_google_registration_and_login(api, google, tenant):
    r = api.post("/api/v1/auth/google/", {"id_token": "t", "accept_terms": True}, format="json")
    assert r.status_code == 200 and r.data["user"]["is_email_verified"] is True
    u = User.objects.get(email="gina@example.com")
    assert u.tenant == tenant and not u.has_usable_password() and u.consents.exists()
    assert api.post("/api/v1/auth/google/", {"id_token": "t"}, format="json").status_code == 200


def test_google_rejects_unverified_google_email(api, google):
    google["email_verified"] = False
    assert api.post("/api/v1/auth/google/", {"id_token": "t", "accept_terms": True}, format="json").status_code == 401


def test_google_signs_in_existing_staff_but_never_creates_them(api, google, tenant):
    User.objects.create_user("gina@example.com", PW, full_name="Staff", role=Role.COMPANY_ADMIN, tenant=tenant)
    r = api.post("/api/v1/auth/google/", {"id_token": "t"}, format="json")
    assert r.status_code == 200 and r.data["user"]["role"] == Role.COMPANY_ADMIN
    other = Tenant.objects.create(name="Other", slug="other", country="SL", status="active")
    User.objects.create_user("lee@example.com", PW, full_name="Lee", role=Role.COMPANY_ADMIN, tenant=other)
    google["email"], google["sub"] = "lee@example.com", "g-999"
    r = api.post("/api/v1/auth/google/", {"id_token": "t"}, format="json")  # staff elsewhere: here only a customer
    assert r.data["user"]["role"] == Role.CUSTOMER and r.data["user"]["tenant_slug"] == tenant.slug


def test_google_signs_in_the_platform_administrator_without_a_company(google, db):
    User.objects.create_superuser("gina@example.com", PW, full_name="Root")
    r = APIClient().post("/api/v1/auth/google/", {"id_token": "t"}, format="json")
    assert r.status_code == 200 and r.data["user"]["role"] == Role.PLATFORM_ADMIN
    google["email"], google["sub"] = "stranger@example.com", "g-1"
    assert APIClient().post("/api/v1/auth/google/", {"id_token": "t"}, format="json").status_code == 400  # not created


def test_google_does_not_skip_two_step_sign_in(google, db):
    import time

    from apps.accounts import totp

    root = User.objects.create_superuser("gina@example.com", PW, full_name="Root")
    secret = totp.begin(root)
    TwoFactor.objects.filter(user=root).update(confirmed_at=timezone.now())
    url = "/api/v1/auth/google/"
    assert APIClient().post(url, {"id_token": "t"}, format="json").data["error"]["code"] == "two_factor_required"
    assert APIClient().post(url, {"id_token": "t", "otp": "000000"}, format="json").status_code == 401
    good = totp.code_at(secret, int(time.time() // 30))
    assert APIClient().post(url, {"id_token": "t", "otp": good}, format="json").status_code == 200


def test_google_refuses_a_deactivated_account(api, google, tenant):
    User.objects.create_user("gina@example.com", PW, full_name="Staff", role=Role.COMPANY_ADMIN, tenant=tenant, is_active=False)
    assert api.post("/api/v1/auth/google/", {"id_token": "t"}, format="json").status_code == 401


def test_google_token_failure_is_generic_401(api, monkeypatch):
    def boom(raw):
        raise ValueError("bad signature")
    monkeypatch.setattr("apps.accounts.services.verify_google_token", boom)
    assert api.post("/api/v1/auth/google/", {"id_token": "t", "accept_terms": True}, format="json").status_code == 401


def test_email_task_retry_does_not_duplicate(outbox):
    from apps.core.email import send_email_task
    kwargs = dict(to="a@b.test", subject="s", html="h", sender_name="n", dedupe_key="k1")
    assert send_email_task.apply(kwargs=kwargs).get() == "sent"
    assert send_email_task.apply(kwargs=kwargs).get() == "duplicate"
    assert len(outbox.messages) == 1
