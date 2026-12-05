"""Authenticator-app sign-in: set-up, sign-in, backup codes, replay and who may use it."""
import time

from rest_framework.test import APIClient

from apps.accounts import totp
from apps.accounts.models import BackupCode, Role, TwoFactor, User
from apps.fleet.tests.test_fleet import PW, client, w  # noqa: F401
from apps.reservations.tests.test_reservations import c  # noqa: F401

BASE = "/api/v1/auth/two-factor/"


def sign_in(user, **extra):
    return APIClient().post("/api/v1/auth/login/", {"email": user.email, "password": PW, **extra}, format="json")


def code(secret, offset=0):
    return totp.code_at(secret, int(time.time() // 30) + offset)


def switch_on(user):
    api = client(user)
    secret = api.post(BASE + "setup/", {"password": PW}, format="json").data["secret"]
    codes = api.post(BASE + "enable/", {"code": code(secret, -1)}, format="json").data["backup_codes"]
    return secret, codes


def test_matches_the_published_algorithm():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238 test key
    assert totp.code_at(secret, 59 // 30) == "287082"
    assert totp.code_at(secret, 1111111109 // 30) == "081804"


def test_set_up_then_sign_in_needs_the_code(w, outbox):
    admin = w["admin"]
    api = client(admin)
    assert api.post(BASE + "setup/", {"password": "wrong"}, format="json").status_code == 400
    setup = api.post(BASE + "setup/", {"password": PW}, format="json")
    assert setup.status_code == 201 and setup.data["qr"].startswith("data:image/png;base64,")
    secret = setup.data["secret"]
    assert secret not in TwoFactor.objects.get(user=admin).secret  # stored encrypted
    assert sign_in(admin).status_code == 200  # nothing changes until a code confirms it
    assert api.post(BASE + "enable/", {"code": "000000"}, format="json").status_code == 400
    codes = api.post(BASE + "enable/", {"code": code(secret, -1)}, format="json").data["backup_codes"]
    assert len(codes) == 10 and not BackupCode.objects.filter(code_hash__in=codes).exists()

    r = sign_in(admin)
    assert r.status_code == 401 and r.json()["error"]["code"] == "two_factor_required" and "access" not in r.json()
    assert sign_in(admin, otp="123").status_code == 401
    fresh = code(secret)
    assert sign_in(admin, otp=fresh).status_code == 200
    again = sign_in(admin, otp=fresh)
    assert again.status_code == 401  # a code works once
    assert "already used" in again.json()["error"]["message"] and "access" not in again.json()


def test_a_wrong_password_never_reveals_that_two_factor_is_on(w, outbox):
    switch_on(w["admin"])
    r = APIClient().post("/api/v1/auth/login/", {"email": w["admin"].email, "password": "nope"}, format="json")
    assert r.json()["error"]["code"] == "invalid_credentials"


def test_backup_codes_work_once_and_turning_off_needs_password_and_code(w, outbox):
    _, codes = switch_on(w["admin"])
    assert sign_in(w["admin"], otp=codes[0]).status_code == 200
    assert sign_in(w["admin"], otp=codes[0]).status_code == 401
    api = client(w["admin"])
    assert api.get(BASE).data == {"enabled": True, "backup_codes_left": 9}
    assert api.post(BASE + "disable/", {"password": PW, "code": codes[0]}, format="json").status_code == 400
    assert api.post(BASE + "disable/", {"password": "wrong", "code": codes[1]}, format="json").status_code == 400
    assert api.post(BASE + "disable/", {"password": PW, "code": codes[1]}, format="json").status_code == 204
    assert sign_in(w["admin"]).status_code == 200


def test_customers_cannot_use_it_and_admins_can_reset_their_staff(c, outbox):
    assert client(c["cust"]).post(BASE + "setup/", {"password": PW}, format="json").status_code == 403
    switch_on(c["cashier1"])
    url = f"/api/v1/staff/{c['cashier1'].pk}/reset-two-factor/"
    assert client(c["mgr1"]).post(url).status_code == 403
    assert client(c["admin_b"]).post(url).status_code == 404
    assert client(c["admin"]).post(url).status_code == 200
    assert not totp.enabled(c["cashier1"]) and sign_in(c["cashier1"]).status_code == 200


def test_administrators_are_never_made_to_use_it_and_on_off_applies_at_the_next_sign_in(w, outbox):
    root = User.objects.create_user("root@platform.test", PW, full_name="Root", role=Role.PLATFORM_ADMIN)
    for admin in (root, w["admin"]):
        first = sign_in(admin)
        assert first.status_code == 200 and "access" in first.json()  # nothing to set up first
        secret, codes = switch_on(admin)
        assert sign_in(admin).json()["error"]["code"] == "two_factor_required"
        off = client(admin).post(BASE + "disable/", {"password": PW, "code": codes[0]}, format="json")
        assert off.status_code == 204
        assert sign_in(admin).status_code == 200
        assert client(admin).get(BASE).data["enabled"] is False
