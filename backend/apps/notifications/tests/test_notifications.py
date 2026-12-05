from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User
from apps.fleet.tests.test_fleet import client, mk_user, w  # noqa: F401
from apps.notifications import reminders, services
from apps.notifications.models import Notification, NotificationPreference
from apps.rentals.tests.test_rentals import give_back, handover, pay, ready, soon
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401
from config.asgi import application

PW = "Str0ng-Pass-Phrase!"


def titles(user, category=None):
    qs = Notification.objects.filter(recipient=user)
    if category:
        qs = qs.filter(category=category)
    return [n.title for n in qs]


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """Run the after-commit delivery the way production does."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


# ---------------------------------------------------------------- audiences
def test_new_reservation_reaches_only_the_right_staff(c, outbox, commit):
    with commit():
        res = soon(c)  # vehicle at branch A1
    expected = f"New reservation {res.reference}"
    assert expected in titles(c["admin"]) and expected in titles(c["mgr1"]) and expected in titles(c["cashier1"])
    assert titles(c["cashier2"]) == [] and titles(c["mech1"]) == []  # other branch / no permission
    assert titles(c["admin_b"]) == []  # other company
    assert titles(c["cust2"]) == []


def test_actor_is_not_notified_about_their_own_action(c, outbox, commit):
    res = soon(c)
    Notification.objects.all().delete()
    with commit():
        pay(c, res)  # recorded by cashier1
    assert "Payment received: SLE 350.00" in titles(c["mgr1"], "payments")
    assert not titles(c["cashier1"], "payments")


def test_customer_gets_status_notifications_and_emails(c, outbox, commit):
    with commit():
        res = ready(c)
        assert handover(c, res).status_code == 201
        assert give_back(c, res).status_code == 201
    mine = titles(c["cust"], "reservations")
    assert {"Your reservation is confirmed", "Your rental has started", "Vehicle returned"} <= set(mine)
    subjects = [m["subject"] for m in outbox.to("cust@a.test")]
    assert any(s.startswith("Your reservation is confirmed") for s in subjects)
    assert any(s.startswith("Vehicle returned") for s in subjects)
    assert titles(c["cust2"]) == []


def test_rolled_back_work_sends_nothing(c, outbox, commit):
    with commit():
        r = client(c["cust"]).post("/api/v1/reservations/", {"vehicle": str(c["v1"].id), "pickup": "bad"}, format="json")
    assert r.status_code == 400 and not Notification.objects.exists()


def test_a_delivery_failure_never_breaks_the_booking(c, outbox, commit, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("notification system down")
    monkeypatch.setattr(services, "dispatch_audit", boom)
    with commit():
        res = soon(c)
    assert Reservation.objects.filter(pk=res.pk).exists()


def test_preferences_control_in_app_and_email(c, outbox, commit):
    api = client(c["mgr1"])
    assert api.put("/api/v1/notifications/preferences/", {"category": "reservations", "in_app": False, "email": True},
                   format="json").status_code == 200
    with commit():
        res = soon(c)
    assert not titles(c["mgr1"], "reservations")
    assert any(res.reference in m["subject"] for m in outbox.to("mgr1@a.test"))
    assert not outbox.to("admin@a.test")  # email is opt-in
    assert api.put("/api/v1/notifications/preferences/", {"category": "gossip", "in_app": True, "email": True},
                   format="json").status_code == 400


# ---------------------------------------------------------------- API isolation
def test_each_person_reads_only_their_own(c, outbox, commit):
    with commit():
        soon(c)
    admin = client(c["admin"])
    rows = admin.get("/api/v1/notifications/").data["results"]
    assert rows and admin.get("/api/v1/notifications/unread-count/").data["unread"] == len(rows)
    other = Notification.objects.filter(recipient=c["mgr1"]).first()
    assert admin.post(f"/api/v1/notifications/{other.pk}/read/").status_code == 404
    assert admin.post(f"/api/v1/notifications/{rows[0]['id']}/read/").status_code == 204
    assert admin.post("/api/v1/notifications/read-all/").status_code == 204
    assert admin.get("/api/v1/notifications/unread-count/").data["unread"] == 0
    other.refresh_from_db()
    assert other.read_at is None
    assert APIClient().get("/api/v1/notifications/").status_code == 401


# ---------------------------------------------------------------- reminders
def test_collection_return_and_late_reminders_are_sent_once(c, outbox, commit):
    res = ready(c)  # starts in two hours
    assert reminders.send_reservation_reminders() == 1
    assert reminders.send_reservation_reminders() == 0
    assert handover(c, res).status_code == 201
    now = timezone.now()
    Reservation.objects.filter(pk=res.pk).update(start_at=now - timedelta(days=2), end_at=now + timedelta(hours=5))
    assert reminders.send_reservation_reminders() == 1
    Reservation.objects.filter(pk=res.pk).update(end_at=now - timedelta(hours=1))
    assert reminders.send_reservation_reminders() == 1
    assert reminders.send_reservation_reminders() == 0  # once per day
    assert "Your rental is overdue" in titles(c["cust"], "reminders")
    assert f"Overdue rental {res.reference}" in titles(c["mgr1"])
    assert reminders.send_reservation_reminders(now + timedelta(days=1, hours=1)) == 1


# ---------------------------------------------------------------- WebSocket
def socket(origin=b"http://testserver"):
    return WebsocketCommunicator(application, "/ws/notifications/", headers=[(b"origin", origin), (b"host", b"testserver")])


@pytest.fixture
def live_user(transactional_db):
    from apps.tenants.models import Tenant

    t = Tenant.objects.create(name="Live", slug="live", country="SL", status="active")
    return User.objects.create_user("l@live.test", PW, full_name="L", role=Role.COMPANY_ADMIN, tenant=t)


def test_socket_delivers_only_after_authentication_and_only_to_the_recipient(live_user):
    other = User.objects.create_user("o@live.test", PW, full_name="O", role=Role.COMPANY_ADMIN, tenant=live_user.tenant)

    async def run():
        mine, theirs = socket(), socket()
        for com, user in ((mine, live_user), (theirs, other)):
            connected, _ = await com.connect()
            assert connected
            await com.send_json_to({"type": "auth", "token": str(AccessToken.for_user(user))})
            assert (await com.receive_json_from())["type"] == "ready"
        from channels.db import database_sync_to_async

        await database_sync_to_async(services.deliver)(live_user, category="reservations", title="Only for me")
        message = await mine.receive_json_from()
        assert message["data"]["title"] == "Only for me"
        assert await theirs.receive_nothing()
        await mine.disconnect()
        await theirs.disconnect()

    async_to_sync(run)()


@pytest.mark.parametrize("token", ["", "garbage"])
def test_socket_rejects_bad_tokens(live_user, token):
    async def run():
        com = socket()
        await com.connect()
        await com.send_json_to({"type": "auth", "token": token})
        out = await com.receive_output()
        assert out["type"] == "websocket.close" and out["code"] == 4001

    async_to_sync(run)()


def test_socket_stops_for_a_disabled_account(live_user):
    async def run():
        from channels.db import database_sync_to_async

        com = socket()
        await com.connect()
        await com.send_json_to({"type": "auth", "token": str(AccessToken.for_user(live_user))})
        await com.receive_json_from()
        await database_sync_to_async(User.objects.filter(pk=live_user.pk).update)(is_active=False)
        await database_sync_to_async(services.deliver)(live_user, category="staff", title="Should not arrive")
        out = await com.receive_output()
        assert out["type"] == "websocket.close"

    async_to_sync(run)()


def test_socket_refuses_foreign_origins(live_user):
    async def run():
        connected, _ = await socket(origin=b"https://evil.example").connect()
        assert not connected

    async_to_sync(run)()
