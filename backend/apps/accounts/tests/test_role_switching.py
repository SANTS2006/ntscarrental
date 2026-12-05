"""Several roles on one account: only the role in use counts, and switching takes effect at once."""
from rest_framework.test import APIClient

from apps.accounts import roles
from apps.accounts.models import Role, RoleAssignment, User
from apps.accounts.rbac import ROLE_DEFAULTS
from apps.audit.models import AuditLog
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401
from apps.notifications.models import Notification
from apps.reports import library, schedules
from apps.reports.models import ReportSchedule

SWITCH = "/api/v1/auth/switch-role/"


def agent(w):
    return mk_user("agent@a.test", Role.RENTAL_AGENT, w["a"], w["a1"])


def set_roles(actor, target, *roles):
    return client(actor).put(f"/api/v1/staff/{target.pk}/roles/", {"roles": list(roles)}, format="json")


def role(name, branch=None, extra=()):
    return {"role": name, "branch": str(branch.pk) if branch else None, "extra_permissions": list(extra)}


def switch(user, name):
    r = client(User.objects.get(pk=user.pk)).post(SWITCH, {"role": name}, format="json")
    user.refresh_from_db()
    return r


def test_only_the_role_in_use_grants_anything(w, outbox):
    admin, person = w["admin"], agent(w)
    branch = person.branch
    r = set_roles(admin, person, role(Role.RENTAL_AGENT, branch, ["reports.view"]), role(Role.ACCOUNTANT))
    assert r.status_code == 200, r.data
    assert r.data["role"] == Role.RENTAL_AGENT and [x["role"] for x in r.data["other_roles"]] == [Role.ACCOUNTANT]

    me = client(User.objects.get(pk=person.pk)).get("/api/v1/auth/me/").data
    assert [(x["role"], x["active"]) for x in me["roles"]] == [(Role.RENTAL_AGENT, True), (Role.ACCOUNTANT, False)]
    assert "payments.view" not in me["permissions"] and "reports.view" in me["permissions"]
    assert client(User.objects.get(pk=person.pk)).get("/api/v1/payments/").status_code == 403  # the accountant's

    switched = switch(person, Role.ACCOUNTANT)
    assert switched.status_code == 200, switched.data
    assert set(switched.data["permissions"]) == ROLE_DEFAULTS[Role.ACCOUNTANT]  # not the agent's extra either
    assert person.branch is None
    api = client(User.objects.get(pk=person.pk))
    assert api.get("/api/v1/payments/").status_code == 200
    assert api.post("/api/v1/reservations/", {}, format="json").status_code == 403  # the agent's work
    assert api.get("/api/v1/auth/me/").data["role"] == Role.ACCOUNTANT

    assert switch(person, Role.RENTAL_AGENT).status_code == 200
    assert person.branch == branch and person.staff_profile.extra_permissions == ["reports.view"]
    assert client(User.objects.get(pk=person.pk)).get("/api/v1/payments/").status_code == 403
    assert AuditLog.objects.filter(action="auth.role_switched", user=person).count() == 2


def test_a_role_nobody_gave_cannot_be_used(w, outbox):
    person = agent(w)
    for wanted in (Role.COMPANY_ADMIN, Role.PLATFORM_ADMIN, "nonsense", ""):
        assert switch(person, wanted).status_code == 403
    assert person.role == Role.RENTAL_AGENT


def test_only_a_company_administrator_gives_roles(w, outbox):
    admin, person = w["admin"], agent(w)
    wanted = [role(Role.RENTAL_AGENT, person.branch), role(Role.COMPANY_ADMIN)]
    assert set_roles(person, person, *wanted).status_code == 403
    assert set_roles(admin, person, role(Role.PLATFORM_ADMIN)).status_code == 400
    assert set_roles(admin, person, role(Role.CUSTOMER)).status_code == 400
    assert set_roles(admin, person, role(Role.CASHIER)).status_code == 400  # needs a branch
    assert set_roles(admin, person).status_code == 400
    assert set_roles(admin, person, role(Role.ACCOUNTANT), role(Role.ACCOUNTANT)).status_code == 400
    assert client(admin).put(f"/api/v1/staff/{person.pk}/", {"full_name": "x"}, format="json").status_code == 405
    assert not RoleAssignment.objects.exists()


def test_an_administrator_can_take_a_second_role_without_losing_their_own(w, outbox):
    admin, branch = w["admin"], w["a1"]
    assert set_roles(admin, admin, role(Role.CASHIER, branch)).status_code == 400
    assert set_roles(admin, admin, role(Role.COMPANY_ADMIN), role(Role.CASHIER, branch)).status_code == 200
    assert switch(admin, Role.CASHIER).status_code == 200
    api = client(User.objects.get(pk=admin.pk))
    assert api.get("/api/v1/staff/").status_code == 403  # an administrator's screen, while working as cashier
    assert api.get("/api/v1/company/settings/").status_code == 403
    assert set_roles(admin, admin, role(Role.COMPANY_ADMIN)).status_code == 403
    assert switch(admin, Role.COMPANY_ADMIN).status_code == 200
    assert client(User.objects.get(pk=admin.pk)).get("/api/v1/staff/").status_code == 200


def test_a_branch_manager_cannot_touch_someone_with_more_roles(w, outbox):
    admin, person = w["admin"], agent(w)
    manager = User.objects.create_user("bm@a.test", "Str0ng!Passw0rd#", full_name="BM", role=Role.BRANCH_MANAGER,
                                       tenant=person.tenant, branch=person.branch, is_email_verified=True)
    url = f"/api/v1/staff/{person.pk}/reset-password/"
    set_roles(admin, person, role(Role.RENTAL_AGENT, person.branch), role(Role.COMPANY_ADMIN))
    assert client(manager).post(url).status_code == 403
    set_roles(admin, person, role(Role.RENTAL_AGENT, person.branch))
    assert client(manager).post(url).status_code == 200


def test_an_administrator_working_in_another_role_is_still_told_about_website_messages(w, outbox):
    admin = w["admin"]
    set_roles(admin, admin, role(Role.COMPANY_ADMIN), role(Role.CASHIER, w["a1"]))
    switch(admin, Role.CASHIER)
    r = APIClient().post("/api/v1/public/tenants/alpha/contact/",
                         {"name": "Ann", "email": "ann@x.test", "subject": "Hi", "message": "Do you have a van?"},
                         format="json")
    assert r.status_code == 201, r.data
    assert Notification.objects.filter(recipient=admin, title="New message from your website").exists()


def test_a_scheduled_report_still_arrives_after_switching_away(w, outbox):
    person = agent(w)
    set_roles(w["admin"], person, role(Role.ACCOUNTANT), role(Role.RENTAL_AGENT, w["a1"]))
    person.refresh_from_db()
    assert person.role == Role.RENTAL_AGENT
    schedule = ReportSchedule(tenant=w["a"], owner=person, report=next(k for k in library.REPORTS if k != "payroll"), branch=None)
    assert schedules._refusal(schedule, person)
    assert [not schedules._refusal(schedule, view) for view in roles.as_each(person)] == [False, True]
    assert person.role == Role.RENTAL_AGENT  # looking at each role changed nothing
