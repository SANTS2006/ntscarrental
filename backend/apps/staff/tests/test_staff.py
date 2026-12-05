import re

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.accounts.rbac import has_perm, permissions_for
from apps.audit.models import AuditLog
from apps.branches.models import Branch
from apps.staff.models import StaffProfile
from apps.tenants.models import Tenant

PW = "Str0ng-Pass-Phrase!"
URL = "/api/v1/staff/"


def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def mk(email, role, tenant, branch=None, **kw):
    u = User.objects.create_user(email, PW, full_name=email.split("@")[0], role=role, tenant=tenant, branch=branch,
                                 is_email_verified=True, **kw)
    StaffProfile.objects.create(user=u, tenant=tenant)
    return u


@pytest.fixture
def w(db):
    a = Tenant.objects.create(name="Alpha Cars", slug="alpha", country="SL", status="active")
    b = Tenant.objects.create(name="Beta", slug="beta", country="SL", status="active")
    a1 = Branch.objects.create(tenant=a, name="A1", code="A1", country="SL", city="X")
    a2 = Branch.objects.create(tenant=a, name="A2", code="A2", country="SL", city="Y")
    b1 = Branch.objects.create(tenant=b, name="B1", code="B1", country="SL", city="Z")
    return {
        "a": a, "b": b, "a1": a1, "a2": a2, "b1": b1,
        "admin": mk("admin@a.test", Role.COMPANY_ADMIN, a),
        "admin_b": mk("admin@b.test", Role.COMPANY_ADMIN, b),
        "mgr1": mk("mgr1@a.test", Role.BRANCH_MANAGER, a, a1),
        "mgr2": mk("mgr2@a.test", Role.BRANCH_MANAGER, a, a2),
        "cashier1": mk("cash1@a.test", Role.CASHIER, a, a1),
        "cashier2": mk("cash2@a.test", Role.CASHIER, a, a2),
        "agent": mk("agent@a.test", Role.RENTAL_AGENT, a, a1),
        "bstaff": mk("staff@b.test", Role.CASHIER, b, b1),
        "customer": User.objects.create_user("c@a.test", PW, full_name="C", role=Role.CUSTOMER, tenant=a,
                                             is_email_verified=True),
    }


def body(w, **over):
    return {"full_name": "New Person", "email": "new@a.test", "phone": "+23277000009", "role": "cashier",
            "branch": str(w["a1"].id), "employment_id": "E-100", "employment_date": "2026-01-05", **over}


def emails(res):
    return {r["email"] for r in res.data["results"]}


# ---- visibility / isolation ----
def test_admin_sees_all_company_staff_but_no_customers_or_other_tenants(w):
    got = emails(client(w["admin"]).get(URL))
    assert "cash2@a.test" in got and "mgr2@a.test" in got
    assert "c@a.test" not in got and "staff@b.test" not in got


def test_branch_manager_sees_only_own_branch(w):
    got = emails(client(w["mgr1"]).get(URL))
    assert got == {"mgr1@a.test", "cash1@a.test", "agent@a.test"}


@pytest.mark.parametrize("target", ["cashier2", "bstaff", "customer"])
def test_idor_on_detail_and_update_returns_404(w, target):
    c = client(w["mgr1"])
    assert c.get(f"{URL}{w[target].id}/").status_code == 404
    assert c.patch(f"{URL}{w[target].id}/", {"full_name": "x"}, format="json").status_code == 404
    assert c.post(f"{URL}{w[target].id}/deactivate/").status_code == 404


def test_admin_cannot_touch_other_company_staff(w):
    c = client(w["admin"])
    assert c.get(f"{URL}{w['bstaff'].id}/").status_code == 404
    assert c.post(f"{URL}{w['bstaff'].id}/reset-password/").status_code == 404


@pytest.mark.parametrize("who", ["cashier1", "agent", "customer"])
def test_non_managers_forbidden(w, who):
    c = client(w[who])
    assert c.get(URL).status_code == 403
    assert c.post(URL, body(w), format="json").status_code == 403


def test_platform_admin_has_no_staff_access_here(w):
    root = User.objects.create_user("root@p.test", PW, full_name="R", role=Role.PLATFORM_ADMIN)
    assert client(root).get(URL).status_code == 403 or client(root).get(URL).status_code == 404


# ---- creation / onboarding ----
def test_admin_creates_staff_with_onboarding_email(w, outbox):
    r = client(w["admin"]).post(URL, body(w), format="json")
    assert r.status_code == 201, r.data
    u = User.objects.get(email="new@a.test")
    assert u.tenant == w["a"] and u.branch == w["a1"] and u.must_change_password and u.temp_password_expires_at
    assert u.staff_profile.employment_id == "E-100"
    html = outbox.to("new@a.test")[0]["htmlContent"]
    assert "Alpha Cars" in html and "/rentals/alpha/login" in html and "new@a.test" in html
    temp = re.search(r"Temporary password: (\S+?)<", html).group(1)
    assert len(temp) == 12 and u.check_password(temp) and temp not in u.password
    assert AuditLog.objects.filter(action="staff.created", resource_id=str(u.id)).exists()
    assert temp not in str(list(AuditLog.objects.values_list("metadata", "before", "after")))


def test_new_staff_forced_to_change_password_before_api_use(w, outbox):
    client(w["admin"]).post(URL, body(w), format="json")
    html = outbox.to("new@a.test")[0]["htmlContent"]
    temp = re.search(r"Temporary password: (\S+?)<", html).group(1)
    c = APIClient()
    tok = c.post("/api/v1/auth/login/", {"email": "new@a.test", "password": temp}, format="json").data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
    assert c.get("/api/v1/branches/").status_code == 403


def test_branch_manager_creates_only_in_own_branch_and_lower_roles(w, outbox):
    c = client(w["mgr1"])
    r = c.post(URL, body(w, branch=str(w["a2"].id)), format="json")  # attempt other branch -> pinned to own
    assert r.status_code == 201 and User.objects.get(email="new@a.test").branch == w["a1"]
    assert c.post(URL, body(w, email="m@a.test", role="branch_manager"), format="json").status_code == 400
    assert c.post(URL, body(w, email="x@a.test", role="company_admin"), format="json").status_code == 400
    assert c.post(URL, body(w, email="y@a.test", role="accountant"), format="json").status_code == 400
    assert c.post(URL, body(w, email="z@a.test", extra_permissions=["payroll.manage"]),
                  format="json").status_code == 400


@pytest.mark.parametrize("over,field", [
    ({"role": "customer"}, "role"), ({"role": "platform_admin"}, "role"), ({"branch": None}, "branch"),
    ({"email": "admin@a.test"}, "email"), ({"employment_id": ""}, None),
    ({"email": "staff@b.test"}, None),  # another company's address: allowed, it is a separate account
])
def test_creation_validation(w, outbox, over, field):
    r = client(w["admin"]).post(URL, body(w, **over), format="json")
    if field is None:
        assert r.status_code == 201
    else:
        assert r.status_code == 400 and field in r.data["error"]["details"]


def test_cannot_assign_other_tenants_branch(w, outbox):
    r = client(w["admin"]).post(URL, body(w, branch=str(w["b1"].id)), format="json")
    assert r.status_code == 400 and not User.objects.filter(email="new@a.test").exists()


def test_tenant_in_payload_ignored(w, outbox):
    client(w["admin"]).post(URL, body(w, tenant=str(w["b"].id)), format="json")
    assert User.objects.get(email="new@a.test").tenant == w["a"]


def test_company_wide_role_has_no_branch(w, outbox):
    r = client(w["admin"]).post(URL, body(w, role="accountant"), format="json")
    assert r.status_code == 201 and User.objects.get(email="new@a.test").branch is None


def test_employment_id_unique_per_company(w, outbox):
    c = client(w["admin"])
    assert c.post(URL, body(w), format="json").status_code == 201
    assert c.post(URL, body(w, email="two@a.test"), format="json").status_code == 400
    assert client(w["admin_b"]).post(URL, body(w, email="two@b.test", branch=str(w["b1"].id)),
                                     format="json").status_code == 201  # other company may reuse it


def test_failed_validation_sends_no_email(w, outbox):
    client(w["admin"]).post(URL, body(w, role="customer"), format="json")
    assert outbox.messages == []


# ---- updates ----
def test_admin_transfers_staff_between_branches_with_audit(w):
    r = client(w["admin"]).patch(f"{URL}{w['cashier1'].id}/", {"branch": str(w["a2"].id)}, format="json")
    assert r.status_code == 200
    w["cashier1"].refresh_from_db()
    assert w["cashier1"].branch == w["a2"]
    log = AuditLog.objects.filter(action="staff.updated", resource_id=str(w["cashier1"].id)).get()
    assert log.before["branch"] == str(w["a1"].id) and log.after["branch"] == str(w["a2"].id)


def test_branch_manager_cannot_change_role_branch_or_peers(w):
    c = client(w["mgr1"])
    assert c.patch(f"{URL}{w['cashier1'].id}/", {"role": "rental_agent"}, format="json").status_code == 403
    assert c.patch(f"{URL}{w['cashier1'].id}/", {"full_name": "Renamed"}, format="json").status_code == 200
    # target a branch manager peer in same branch: not allowed
    peer = mk("peer@a.test", Role.BRANCH_MANAGER, w["a"], w["a1"])
    assert c.patch(f"{URL}{peer.id}/", {"full_name": "x"}, format="json").status_code == 403
    assert c.patch(f"{URL}{w['mgr1'].id}/", {"full_name": "x"}, format="json").status_code == 403  # self


def test_admin_cannot_edit_or_deactivate_self(w):
    c = client(w["admin"])
    assert c.patch(f"{URL}{w['admin'].id}/", {"role": "cashier"}, format="json").status_code == 403
    assert c.post(f"{URL}{w['admin'].id}/deactivate/").status_code == 403


def test_email_is_immutable_via_staff_api(w):
    client(w["admin"]).patch(f"{URL}{w['cashier1'].id}/", {"email": "evil@x.test"}, format="json")
    w["cashier1"].refresh_from_db()
    assert w["cashier1"].email == "cash1@a.test"


def test_extra_permissions_granted_and_validated(w):
    c = client(w["admin"])
    assert c.patch(f"{URL}{w['cashier1'].id}/", {"extra_permissions": ["bogus.perm"]}, format="json").status_code == 400
    r = c.patch(f"{URL}{w['cashier1'].id}/", {"extra_permissions": ["reports.view"]}, format="json")
    assert r.status_code == 200
    w["cashier1"].refresh_from_db()
    assert has_perm(w["cashier1"], "reports.view") and not has_perm(w["cashier2"], "reports.view")


def test_terminating_deactivates_and_revokes_access(w):
    client(w["admin"]).patch(f"{URL}{w['cashier1'].id}/", {"employment_status": "terminated"}, format="json")
    w["cashier1"].refresh_from_db()
    assert not w["cashier1"].is_active
    r = client(w["admin"]).post(f"{URL}{w['cashier1'].id}/reactivate/")
    assert r.status_code == 400


def test_deactivate_blocks_login_and_reactivate_restores(w):
    c = client(w["admin"])
    assert c.post(f"{URL}{w['agent'].id}/deactivate/").status_code == 200
    assert APIClient().post("/api/v1/auth/login/", {"email": "agent@a.test", "password": PW},
                            format="json").status_code == 401
    assert c.post(f"{URL}{w['agent'].id}/reactivate/").status_code == 200
    assert APIClient().post("/api/v1/auth/login/", {"email": "agent@a.test", "password": PW},
                            format="json").status_code == 200


def test_reset_password_issues_new_temp_and_expires_old(w, outbox):
    r = client(w["admin"]).post(f"{URL}{w['agent'].id}/reset-password/")
    assert r.status_code == 200
    w["agent"].refresh_from_db()
    assert w["agent"].must_change_password and not w["agent"].check_password(PW)
    assert outbox.to("agent@a.test")[-1]["subject"].endswith("new temporary password")


# ---- branch manager assignment ----
def test_assign_manager_moves_manager_and_clears_previous_branch(w):
    c = client(w["admin"])
    assert c.post(f"/api/v1/branches/{w['a1'].id}/assign-manager/", {"user": str(w["mgr2"].id)},
                  format="json").status_code == 200
    w["a1"].refresh_from_db()
    w["mgr2"].refresh_from_db()
    assert w["a1"].manager == w["mgr2"] and w["mgr2"].branch == w["a1"]


def test_assign_manager_rejects_non_managers_and_foreign_users(w):
    c = client(w["admin"])
    url = f"/api/v1/branches/{w['a1'].id}/assign-manager/"
    assert c.post(url, {"user": str(w["cashier1"].id)}, format="json").status_code == 404
    assert c.post(url, {"user": str(w["admin_b"].id)}, format="json").status_code == 404
    assert c.post(url, {"user": "not-a-uuid"}, format="json").status_code == 404
    assert client(w["mgr1"]).post(url, {"user": str(w["mgr1"].id)}, format="json").status_code == 403
    assert client(w["admin"]).post(f"/api/v1/branches/{w['b1'].id}/assign-manager/",
                                   {"user": str(w["mgr1"].id)}, format="json").status_code == 404


def test_branch_list_shows_staff_count(w):
    rows = client(w["admin"]).get("/api/v1/branches/").data["results"]
    counts = {r["code"]: r["staff_count"] for r in rows}
    assert counts == {"A1": 3, "A2": 2}


# ---- RBAC registry ----
def test_rbac_registry(w):
    assert permissions_for(w["admin"]) == permissions_for(w["admin"]) and has_perm(w["admin"], "payroll.manage")
    assert has_perm(w["cashier1"], "payments.record") and not has_perm(w["cashier1"], "payroll.manage")
    assert not has_perm(w["customer"], "vehicles.view")
    assert has_perm(w["mgr1"], "staff.manage") and not has_perm(w["agent"], "staff.manage")
    w["cashier1"].is_active = False
    assert not has_perm(w["cashier1"], "payments.record")


def test_staff_profile_tenant_must_match_user(w):
    from django.core.exceptions import ValidationError
    with pytest.raises(ValidationError):
        StaffProfile(user=w["bstaff"], tenant=w["a"]).save()
