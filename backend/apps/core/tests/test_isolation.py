"""Tenant/branch isolation, first-login enforcement and audit immutability."""
import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog, ImmutableError
from apps.branches.models import Branch
from apps.tenants.models import Tenant

PW = "Str0ng-Pass-Phrase!"


def make_tenant(slug, status=Tenant.Status.ACTIVE):
    return Tenant.objects.create(name=slug.title(), slug=slug, country="SL", status=status)


def make_branch(tenant, code):
    return Branch.objects.create(tenant=tenant, name=f"{tenant.slug}-{code}", code=code, country="SL", city="Freetown")


def make_user(email, role, tenant=None, branch=None, **kw):
    return User.objects.create_user(email, PW, full_name=email.split("@")[0], role=role, tenant=tenant,
                                    branch=branch, **kw)


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def world(db):
    a, b = make_tenant("alpha"), make_tenant("beta")
    a1, a2, b1 = make_branch(a, "A1"), make_branch(a, "A2"), make_branch(b, "B1")
    return {
        "a": a, "b": b, "a1": a1, "a2": a2, "b1": b1,
        "admin_a": make_user("admin@a.test", Role.COMPANY_ADMIN, a),
        "admin_b": make_user("admin@b.test", Role.COMPANY_ADMIN, b),
        "mgr_a1": make_user("mgr@a.test", Role.BRANCH_MANAGER, a, a1),
        "platform": make_user("root@platform.test", Role.PLATFORM_ADMIN),
    }


def ids(resp):
    return {row["id"] for row in resp.data["results"]}


def test_company_admin_sees_only_own_tenant_branches(world):
    resp = client_for(world["admin_a"]).get("/api/v1/branches/")
    assert resp.status_code == 200
    assert ids(resp) == {str(world["a1"].id), str(world["a2"].id)}


def test_cross_tenant_detail_is_404_not_403(world):
    resp = client_for(world["admin_a"]).get(f"/api/v1/branches/{world['b1'].id}/")
    assert resp.status_code == 404


def test_cross_tenant_update_blocked(world):
    resp = client_for(world["admin_a"]).patch(f"/api/v1/branches/{world['b1'].id}/", {"name": "pwn"}, format="json")
    assert resp.status_code == 404
    world["b1"].refresh_from_db()
    assert world["b1"].name != "pwn"


def test_branch_manager_confined_to_own_branch(world):
    c = client_for(world["mgr_a1"])
    assert ids(c.get("/api/v1/branches/")) == {str(world["a1"].id)}
    assert c.get(f"/api/v1/branches/{world['a2'].id}/").status_code == 404  # same tenant, other branch


def test_branch_manager_cannot_write(world):
    c = client_for(world["mgr_a1"])
    resp = c.post("/api/v1/branches/", {"name": "X", "code": "x9", "country": "SL", "city": "Bo"}, format="json")
    assert resp.status_code == 403


def test_tenant_field_in_payload_is_ignored(world):
    c = client_for(world["admin_a"])
    resp = c.post("/api/v1/branches/", {"name": "New", "code": "n1", "country": "SL", "city": "Bo",
                                        "tenant": str(world["b"].id)}, format="json")
    assert resp.status_code == 201
    assert Branch.objects.get(pk=resp.data["id"]).tenant_id == world["a"].id


def test_branch_code_unique_per_tenant_but_reusable_across_tenants(world):
    Branch.objects.create(tenant=world["b"], name="dup", code="A1", country="SL", city="Bo")  # allowed
    with pytest.raises(IntegrityError), transaction.atomic():
        Branch.objects.create(tenant=world["a"], name="dup2", code="A1", country="SL", city="Bo")


def test_manager_must_belong_to_same_tenant(world):
    c = client_for(world["admin_a"])
    foreign_mgr = make_user("m2@b.test", Role.BRANCH_MANAGER, world["b"], world["b1"])
    resp = c.patch(f"/api/v1/branches/{world['a1'].id}/", {"manager": str(foreign_mgr.id)}, format="json")
    assert resp.status_code == 400


def test_for_tenant_none_fails_closed(world):
    assert Branch.objects.for_tenant(None).count() == 0


def test_user_cannot_be_given_other_tenants_branch(world):
    with pytest.raises(ValidationError):
        make_user("bad@a.test", Role.CASHIER, world["a"], world["b1"])


def test_non_platform_user_requires_tenant(db):
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(email="x@y.test", full_name="x", role=Role.CUSTOMER)])


def test_suspended_tenant_cannot_log_in(world):
    world["a"].status = Tenant.Status.SUSPENDED
    world["a"].save()
    resp = APIClient().post("/api/v1/auth/login/", {"email": "admin@a.test", "password": PW}, format="json")
    assert resp.status_code == 401


def test_login_errors_do_not_reveal_account_existence(world):
    c = APIClient()
    r1 = c.post("/api/v1/auth/login/", {"email": "admin@a.test", "password": "wrong"}, format="json")
    r2 = c.post("/api/v1/auth/login/", {"email": "nobody@a.test", "password": "wrong"}, format="json")
    assert r1.status_code == r2.status_code == 401
    assert r1.data == r2.data


def test_temp_password_forces_change_before_api_access(world):
    u = make_user("new@a.test", Role.COMPANY_ADMIN, world["a"], must_change_password=True,
                  temp_password_expires_at=timezone.now() + timezone.timedelta(hours=1))
    c = client_for(u)
    assert c.get("/api/v1/branches/").status_code == 403
    assert c.get("/api/v1/auth/me/").status_code == 200
    resp = c.post("/api/v1/auth/change-password/", {"current_password": PW, "new_password": "An0ther-Strong-Pass!"},
                  format="json")
    assert resp.status_code == 200
    u.refresh_from_db()
    assert not u.must_change_password
    assert c.get("/api/v1/branches/").status_code == 200


def test_expired_temp_password_cannot_log_in(world):
    make_user("old@a.test", Role.COMPANY_ADMIN, world["a"], must_change_password=True,
              temp_password_expires_at=timezone.now() - timezone.timedelta(hours=1))
    resp = APIClient().post("/api/v1/auth/login/", {"email": "old@a.test", "password": PW}, format="json")
    assert resp.status_code == 401


def test_successful_login_returns_tokens_and_is_audited(world):
    resp = APIClient().post("/api/v1/auth/login/", {"email": "admin@a.test", "password": PW}, format="json")
    assert resp.status_code == 200 and {"access", "refresh"} <= set(resp.data)
    assert AuditLog.objects.filter(action="auth.login", user=world["admin_a"]).exists()


def test_audit_log_is_immutable_and_scrubs_secrets(world):
    from apps.audit.services import record
    entry = record("x.test", user=world["admin_a"], resource_type="T", metadata={"password": "hunter2", "ok": 1})
    assert entry.metadata == {"password": "[redacted]", "ok": 1}
    entry.action = "tampered"
    with pytest.raises(ImmutableError):
        entry.save()
    with pytest.raises(ImmutableError):
        entry.delete()


def test_password_is_hashed_with_argon2(world):
    assert world["admin_a"].password.startswith("argon2")


def test_platform_admin_sees_all_tenants(world):
    resp = client_for(world["platform"]).get("/api/v1/branches/")
    assert ids(resp) == {str(world[k].id) for k in ("a1", "a2", "b1")}
