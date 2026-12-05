import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.notifications.models import Notification
from apps.tenants.models import ContactMessage, PlatformSettings, Tenant

PW = "Str0ng-Pass-Phrase!"
INBOX = "/api/v1/contact-messages/"
GOOD = {"name": "Ama Kamara", "email": "ama@example.test", "phone": "", "subject": "Weekend hire",
        "message": "Do you have a car free this weekend?"}


@pytest.fixture
def world(db):
    PlatformSettings.load()
    alpha = Tenant.objects.create(name="Alpha", slug="alpha", country="SL", status="active",
                                  contact_email="office@alpha.test")
    beta = Tenant.objects.create(name="Beta", slug="beta", country="SL", status="active")
    return {
        "alpha": alpha, "beta": beta,
        "root": User.objects.create_superuser("root@p.test", PW, full_name="Root"),
        "a": User.objects.create_user("a@a.test", PW, full_name="A", role=Role.COMPANY_ADMIN, tenant=alpha),
        "b": User.objects.create_user("b@b.test", PW, full_name="B", role=Role.COMPANY_ADMIN, tenant=beta),
        "accountant": User.objects.create_user("c@a.test", PW, full_name="C", role=Role.ACCOUNTANT, tenant=alpha),
    }


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def send(url, **changes):
    return APIClient().post(url, {**GOOD, **changes}, format="json")


def test_each_owner_sees_only_their_own_website_messages(world, outbox):
    assert send("/api/v1/public/contact/", subject="For the platform").status_code == 201
    assert send("/api/v1/public/tenants/alpha/contact/", subject="For alpha").status_code == 201

    def subjects(user):
        return [m["subject"] for m in client_for(user).get(INBOX).data["results"]]

    assert subjects(world["root"]) == ["For the platform"]
    assert subjects(world["a"]) == ["For alpha"]
    assert subjects(world["b"]) == []
    assert Notification.objects.filter(recipient=world["a"], link="/company/messages").count() == 1
    sent = outbox.to("office@alpha.test")
    assert sent and GOOD["message"] not in sent[-1]["htmlContent"]


def test_other_peoples_messages_cannot_be_opened_or_changed(world):
    send("/api/v1/public/tenants/alpha/contact/")
    pk = ContactMessage.objects.get().pk
    for user in (world["b"], world["root"]):
        assert client_for(user).get(f"{INBOX}{pk}/").status_code == 404
        assert client_for(user).post(f"{INBOX}{pk}/read/").status_code == 404
    assert client_for(world["accountant"]).get(INBOX).status_code == 403
    assert APIClient().get(INBOX).status_code == 401


def test_marking_read_and_filtering(world):
    send("/api/v1/public/tenants/alpha/contact/")
    c = client_for(world["a"])
    pk = ContactMessage.objects.get().pk
    assert c.get(INBOX + "?unread=true").data["count"] == 1
    assert c.post(f"{INBOX}{pk}/read/").data["read_at"]
    assert c.get(INBOX + "?unread=true").data["count"] == 0
    assert c.post(f"{INBOX}{pk}/unread/").data["read_at"] is None


def test_invalid_and_automated_submissions(world):
    assert send("/api/v1/public/contact/", email="nope").status_code == 400
    assert send("/api/v1/public/contact/", message="short").status_code == 400
    assert send("/api/v1/public/contact/", company_website="http://spam.test").status_code == 201
    assert send("/api/v1/public/tenants/missing/contact/").status_code == 404
    assert ContactMessage.objects.count() == 0


def test_submissions_are_rate_limited(world):
    codes = [send("/api/v1/public/contact/").status_code for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429
