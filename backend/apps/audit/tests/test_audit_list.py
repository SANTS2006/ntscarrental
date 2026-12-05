"""Who may read the audit log, and what they see."""
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit import services as audit
from apps.fleet.tests.test_fleet import client, w  # noqa: F401

URL = "/api/v1/audit-logs/"


def test_each_company_sees_only_its_own_and_not_who_on_the_platform_acted(w):
    root = User.objects.create_user("root@platform.test", "Str0ng!Passw0rd#", full_name="Root Person",
                                    role=Role.PLATFORM_ADMIN)
    audit.record("branch.created", user=w["admin"], tenant=w["a"])
    audit.record("tenant.suspended", user=root, tenant=w["a"])
    audit.record("branch.created", user=w["admin_b"], tenant=w["b"])

    r = client(w["admin"]).get(URL)
    assert r.status_code == 200 and r.data["count"] == 2
    mine = {row["action"]: row for row in r.data["results"]}
    assert mine["tenant.suspended"]["actor"] == {"name": "Platform administrator", "email": ""}
    assert mine["tenant.suspended"]["ip_address"] is None
    assert client(w["admin"]).get(URL, {"search": "root@platform"}).data["count"] == 0  # cannot be probed either
    assert client(w["admin"]).get(URL, {"search": "branch"}).data["count"] == 1
    assert client(w["admin"]).get(URL, {"tenant": str(w["b"].pk)}).data["count"] == 2  # ignored

    api = APIClient()
    api.force_authenticate(root)
    assert api.get(URL).data["count"] == 3
    assert api.get(URL, {"tenant": str(w["b"].pk)}).data["count"] == 1
    assert api.get(URL, {"from": "2999-01-01"}).data["count"] == 0
    assert api.get(URL, {"from": "yesterday"}).status_code == 400
    assert api.get(URL, {"tenant": "x"}).status_code == 400


def test_others_are_refused_and_nothing_can_be_changed(w):
    for who in ("mgr1", "cashier1", "mech1"):
        assert client(w[who]).get(URL).status_code == 403
    assert APIClient().get(URL).status_code == 401
    assert client(w["admin"]).post(URL, {}).status_code == 405
