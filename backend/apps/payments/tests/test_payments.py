import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.audit.models import AuditLog
from apps.fleet.models import VehicleBlock
from apps.fleet.tests.test_fleet import client, in_days, mk_user, w  # noqa: F401
from apps.payments import gateway, services
from apps.payments.models import Payment, PaymentWebhook, Receipt, Refund
from apps.reservations import services as rs
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import body, book, c  # noqa: F401
from apps.tenants.models import TenantSettings

SECRET = "whsec_test_secret_1234567890_abcdefghij"
WEBHOOK = "/api/v1/payments/webhooks/monime/"


class FakeMonime:
    def __init__(self):
        self.sessions, self.created, self.fail_get = {}, [], False

    def create(self, **kw):
        sid = f"sps-{len(self.sessions) + 1}"
        self.created.append(kw)
        self.sessions[sid] = {"id": sid, "status": "pending", "reference": kw["reference"]}
        return {"id": sid, "redirectUrl": f"https://pay.test/{sid}"}

    def get(self, sid):
        if self.fail_get:
            raise gateway.GatewayError("down")
        return dict(self.sessions[sid])


@pytest.fixture
def monime(settings, monkeypatch, outbox):
    settings.MONIME_ACCESS_TOKEN, settings.MONIME_SPACE_ID = "mon_test_key", "space-1"
    settings.MONIME_WEBHOOK_SECRET, settings.MONIME_AMOUNT_UNIT = SECRET, "minor"
    fake = FakeMonime()
    monkeypatch.setattr(gateway, "create_checkout_session", fake.create)
    monkeypatch.setattr(gateway, "get_checkout_session", fake.get)
    return fake


def sign(raw: bytes, ts=None, secret=SECRET):
    t = str(int(ts if ts is not None else time.time()))
    sig = base64.b64encode(hmac.new(secret.encode(), t.encode() + b"_" + raw, hashlib.sha256).digest()).decode()
    return f"t={t},v1={sig}"


def post_event(session_id, name="checkout_session.completed", event_id="wke-1", ts=None, secret=SECRET, raw=None):
    raw = raw or json.dumps({"apiVersion": "caph.2025-08-23", "event": {"id": event_id, "name": name, "timestamp": "1"},
                             "object": {"id": session_id, "type": "checkout_session"}, "data": {}}).encode()
    return APIClient().post(WEBHOOK, raw, content_type="application/json", HTTP_MONIME_SIGNATURE=sign(raw, ts, secret))


def reserve(c, who="cust", **kw):
    r = book(c, who, **kw)
    assert r.status_code == 201, r.data
    return Reservation.objects.get(pk=r.data["id"])


def pay_online(c, res, who="cust", **extra):
    return client(c[who]).post("/api/v1/payments/initiate/", {"reservation": str(res.id), **extra}, format="json")


def complete(monime, sid="sps-1", event_id="wke-1"):
    monime.sessions[sid]["status"] = "completed"
    return post_event(sid, event_id=event_id)


# ---------------------------------------------------------------- signature
def test_signature_rules(settings):
    settings.MONIME_WEBHOOK_SECRET = SECRET
    raw = b'{"a":1}'
    now = time.time()
    assert gateway.verify_signature(raw, sign(raw, now), now=now)
    assert not gateway.verify_signature(raw + b" ", sign(raw, now), now=now)  # tampered body
    assert not gateway.verify_signature(raw, sign(raw, now, secret="x" * 40), now=now)
    assert not gateway.verify_signature(raw, sign(raw, now - 301), now=now)  # too old (replay window 300 s)
    assert not gateway.verify_signature(raw, sign(raw, now + 61), now=now)  # too far in the future
    assert gateway.verify_signature(raw, sign(raw, now - 299), now=now)
    for bad in ("", "garbage", "t=abc,v1=xx", f"t={int(now)},v1=!!!", f"t={int(now)}"):
        assert not gateway.verify_signature(raw, bad, now=now)
    settings.MONIME_WEBHOOK_SECRET = ""
    assert not gateway.verify_signature(raw, sign(raw, now), now=now)  # no secret configured: nothing validates


# ---------------------------------------------------------------- initiate
def test_gateway_not_configured_or_unit_unset_refuses_cleanly(c, settings, outbox):
    res = reserve(c)
    assert pay_online(c, res).status_code == 503  # nothing configured
    settings.MONIME_ACCESS_TOKEN, settings.MONIME_SPACE_ID = "k", "s"
    assert pay_online(c, res).status_code == 503  # amount unit unknown: refuse rather than guess
    assert not Payment.objects.exists()


def test_initiate_computes_amount_on_server_and_holds_vehicle(c, monime):
    res = reserve(c)
    Reservation.objects.filter(pk=res.pk).update(hold_expires_at=timezone.now() + timedelta(minutes=2))
    r = pay_online(c, res, amount=None)
    assert r.status_code == 201, r.data
    p = Payment.objects.get()
    assert (p.amount, p.rental_part, p.deposit_part) == (Decimal("350.00"), Decimal("150.00"), Decimal("200.00"))
    assert p.status == "processing" and p.gateway_session_id == "sps-1" and r.data["redirect_url"] == "https://pay.test/sps-1"
    sent = monime.created[0]
    assert sent["amount"] == Decimal("350.00") and sent["reference"] == p.reference and sent["idempotency_key"] == p.reference
    res.refresh_from_db()
    assert res.status == "payment_processing" and res.hold_expires_at > timezone.now() + timedelta(minutes=20)
    assert VehicleBlock.objects.get(reference_id=res.pk).expires_at > timezone.now() + timedelta(minutes=20)
    assert gateway.to_gateway_value(Decimal("350.00")) == 35000


def test_initiate_twice_reuses_session(c, monime):
    res = reserve(c)
    a, b = pay_online(c, res), pay_online(c, res)
    assert a.data["id"] == b.data["id"] and len(monime.created) == 1 and Payment.objects.count() == 1


def test_initiate_rejects_bad_amounts_and_foreign_reservations(c, monime):
    res = reserve(c)
    for amount in ("999.00", "0", "-5", "abc"):
        assert pay_online(c, res, amount=amount).status_code == 400
    assert pay_online(c, res, "cust2").status_code == 404  # someone else's reservation
    assert pay_online(c, res, "custb").status_code == 404
    assert client(c["mech1"]).post("/api/v1/payments/initiate/", {"reservation": str(res.id)}, format="json").status_code == 403
    assert client(c["cashier2"]).post("/api/v1/payments/initiate/", {"reservation": str(res.id)}, format="json").status_code == 404
    assert APIClient().post("/api/v1/payments/initiate/", {}, format="json").status_code == 401
    assert not Payment.objects.exists()


def test_initiate_refused_after_hold_expired_or_cancelled(c, monime):
    res = reserve(c)
    Reservation.objects.filter(pk=res.pk).update(hold_expires_at=timezone.now() - timedelta(minutes=1))
    assert pay_online(c, res).status_code == 400
    res2 = reserve(c, "cust2", v="v2", start=20, end=21)
    client(c["cust2"]).post(f"/api/v1/reservations/{res2.id}/cancel/", {}, format="json")
    assert pay_online(c, res2, "cust2").status_code == 400


def test_gateway_failure_marks_payment_failed_without_crash(c, monime, monkeypatch):
    def boom(**kw):
        raise gateway.GatewayError("HTTP 500")
    monkeypatch.setattr(gateway, "create_checkout_session", boom)
    res = reserve(c)
    assert pay_online(c, res).status_code == 503
    assert Payment.objects.get().status == "failed"
    res.refresh_from_db()
    assert res.status == "awaiting_payment"


# ---------------------------------------------------------------- webhook
def test_webhook_rejects_unsigned_forged_and_stale(c, monime):
    res = reserve(c)
    pay_online(c, res)
    monime.sessions["sps-1"]["status"] = "completed"
    raw = b'{"event":{"id":"e","name":"checkout_session.completed"},"object":{"id":"sps-1","type":"checkout_session"}}'
    api = APIClient()
    assert api.post(WEBHOOK, raw, content_type="application/json").status_code == 401
    assert api.post(WEBHOOK, raw, content_type="application/json", HTTP_MONIME_SIGNATURE=sign(raw, secret="y" * 40)).status_code == 401
    assert api.post(WEBHOOK, raw, content_type="application/json", HTTP_MONIME_SIGNATURE=sign(raw, time.time() - 1000)).status_code == 401
    assert api.get(WEBHOOK).status_code == 405
    assert Payment.objects.get().status == "processing" and not PaymentWebhook.objects.exists()


def test_completed_webhook_confirms_reservation_issues_receipt_and_emails(c, monime, outbox):
    res = reserve(c)
    pay_online(c, res)
    assert complete(monime).status_code == 200
    p = Payment.objects.get()
    res.refresh_from_db()
    assert p.status == "succeeded" and p.is_gateway and p.paid_at
    assert (res.status, res.amount_paid, res.deposit_paid) == ("confirmed", Decimal("150.00"), Decimal("200.00"))
    assert res.hold_expires_at is None and VehicleBlock.objects.get(reference_id=res.pk).kind == "reservation"
    rc = Receipt.objects.get()
    assert rc.number.startswith("ALP-R-") and rc.content["amount"] == "350.00" and rc.content["remaining_balance"] == "0.00"
    assert rc.content["verified_by_gateway"] is True and rc.content["vehicle"]["name"] == "Corolla"
    assert any(m["subject"].startswith("Receipt ") for m in outbox.to("cust@a.test"))
    assert AuditLog.objects.filter(action="payment.succeeded", resource_id=str(p.pk)).exists()


def test_replayed_and_duplicate_events_credit_exactly_once(c, monime):
    res = reserve(c)
    pay_online(c, res)
    assert complete(monime).data["status"] == "succeeded"
    assert post_event("sps-1", event_id="wke-1").data["status"] == "duplicate"  # exact replay
    assert post_event("sps-1", event_id="wke-2").data["status"] == "already_succeeded"  # new event id, same payment
    res.refresh_from_db()
    assert (res.amount_paid, res.deposit_paid) == (Decimal("150.00"), Decimal("200.00"))
    assert Receipt.objects.count() == 1 and Payment.objects.get().rental_part == Decimal("150.00")


def test_webhook_claim_is_verified_with_monime_not_trusted(c, monime):
    res = reserve(c)
    pay_online(c, res)  # session stays "pending" at Monime
    assert post_event("sps-1").data["status"] == "pending"
    assert Payment.objects.get().status == "processing" and not Receipt.objects.exists()


def test_session_with_wrong_reference_is_ignored(c, monime):
    res = reserve(c)
    pay_online(c, res)
    monime.sessions["sps-1"].update(status="completed", reference="PAY-SOMEONE-ELSE")
    assert post_event("sps-1").data["status"] == "mismatch"
    assert Payment.objects.get().status == "processing"


def test_unknown_session_and_irrelevant_events_are_acknowledged(c, monime):
    assert post_event("sps-999").data["status"] == "unknown_session"
    assert post_event("pay-1", name="payment.created", event_id="wke-9").data["status"] == "ignored"


def test_verification_outage_returns_503_and_allows_retry(c, monime):
    res = reserve(c)
    pay_online(c, res)
    monime.sessions["sps-1"]["status"] = "completed"
    monime.fail_get = True
    assert post_event("sps-1").status_code == 503 and not PaymentWebhook.objects.exists()
    monime.fail_get = False
    assert post_event("sps-1").data["status"] == "succeeded"  # Monime's retry of the SAME event works


def test_expired_or_cancelled_session_fails_payment_and_reopens_reservation(c, monime, outbox):
    res = reserve(c)
    pay_online(c, res)
    monime.sessions["sps-1"]["status"] = "expired"
    assert post_event("sps-1", name="checkout_session.expired").data["status"] == "expired"
    p = Payment.objects.get()
    res.refresh_from_db()
    assert p.status == "failed" and res.status == "awaiting_payment"
    assert any(m["subject"] == "Payment not completed" for m in outbox.to("cust@a.test"))
    assert pay_online(c, res).status_code == 201 and Payment.objects.count() == 2  # can try again


def test_payment_arriving_after_cancellation_is_refunded_not_applied(c, monime):
    res = reserve(c)
    pay_online(c, res)
    client(c["cust"]).post(f"/api/v1/reservations/{res.id}/cancel/", {}, format="json")
    complete(monime)
    res.refresh_from_db()
    p = Payment.objects.get()
    assert p.status == "succeeded" and res.status == "cancelled" and res.amount_paid == 0
    rf = Refund.objects.get()
    assert rf.system_generated and rf.amount == Decimal("350.00") and rf.status == "requested"
    assert not Receipt.objects.exists()  # nothing was applied to the booking


def test_reconcile_catches_lost_webhooks(c, monime):
    res = reserve(c)
    pay_online(c, res)
    monime.sessions["sps-1"]["status"] = "completed"
    assert services.reconcile_pending() == 0  # too recent
    Payment.objects.update(created_at=timezone.now() - timedelta(minutes=10))
    assert services.reconcile_pending() == 1
    res.refresh_from_db()
    assert res.status == "confirmed" and Payment.objects.get().status == "succeeded"


def test_confirmation_threshold_allows_deposit_style_booking(c, monime):
    TenantSettings.objects.filter(tenant=c["a"]).update(booking_payment_percent=30)
    res = reserve(c)
    pay_online(c, res, amount="105.00")  # 30% of 350
    complete(monime)
    res.refresh_from_db()
    assert res.status == "confirmed" and res.amount_paid == Decimal("105.00") and res.deposit_paid == 0
    rc = Receipt.objects.get()
    assert rc.content["remaining_balance"] == "245.00"


# ---------------------------------------------------------------- cashier / offline
def record(c, res, who="cashier1", **kw):
    data = {"reservation": str(res.id), "amount": "350.00", "method": "cash", **kw}
    return client(c[who]).post("/api/v1/payments/record/", data, format="json",
                               HTTP_IDEMPOTENCY_KEY=kw.pop("key", "")) if False else \
        client(c[who]).post("/api/v1/payments/record/", data, format="json")


def test_cashier_records_cash_payment_receipt_and_confirmation(c, outbox):
    res = reserve(c)
    r = record(c, res, reference="OFFICE-77", notes="Paid at desk")
    assert r.status_code == 201, r.data
    p = Payment.objects.get()
    res.refresh_from_db()
    assert not p.is_gateway and p.method == "cash" and p.recorded_by == c["cashier1"] and p.branch == c["a1"]
    assert res.status == "confirmed" and res.amount_paid == Decimal("150.00")
    rc = Receipt.objects.get()
    assert rc.content["cashier"] == "cash1@a.test" and rc.content["verified_by_gateway"] is False
    assert rc.content["external_reference"] == "OFFICE-77" and rc.content["branch"] == "A1"


def test_cashier_partial_payments_and_overpayment_blocked(c, outbox):
    res = reserve(c)
    assert record(c, res, amount="100.00").status_code == 201
    res.refresh_from_db()
    assert res.status == "awaiting_payment" and res.amount_paid == Decimal("100.00")  # rental allocated first
    assert record(c, res, amount="999.00").status_code == 400
    assert record(c, res, amount="250.00").status_code == 201
    res.refresh_from_db()
    assert res.status == "confirmed" and (res.amount_paid, res.deposit_paid) == (Decimal("150.00"), Decimal("200.00"))
    assert record(c, res, amount="1.00").status_code == 400  # nothing left to pay
    assert [x.content["remaining_balance"] for x in Receipt.objects.order_by("created_at")] == ["250.00", "0.00"]


def test_cashier_scope_methods_and_idempotency(c, outbox):
    res = reserve(c)
    assert record(c, res, "cashier2").status_code == 404  # other branch
    assert record(c, res, "mech1").status_code == 403 and record(c, res, "customer").status_code == 403
    assert record(c, res, method="bitcoin").status_code == 400 and record(c, res, method="monime").status_code == 400
    cl = client(c["cashier1"])
    first = cl.post("/api/v1/payments/record/", {"reservation": str(res.id), "amount": "100.00", "method": "cash"},
                    format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    again = cl.post("/api/v1/payments/record/", {"reservation": str(res.id), "amount": "100.00", "method": "cash"},
                    format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert (first.status_code, again.status_code) == (201, 200) and first.data["id"] == again.data["id"]
    assert Payment.objects.count() == 1 and Receipt.objects.count() == 1


def test_cashiers_only_see_their_own_records(c, outbox):
    mk_user("cash1b@a.test", Role.CASHIER, c["a"], c["a1"])
    c["cashier1b"] = User.objects.get(email="cash1b@a.test")
    r1, r2 = reserve(c, v="v1"), reserve(c, "cust2", v="v2", start=10, end=12)
    Payment.objects.none()
    from apps.reservations.models import Reservation as R
    R.objects.filter(pk=r2.pk).update(pickup_branch=c["a1"])  # same branch as both cashiers
    record(c, r1, "cashier1", amount="50.00")
    record(c, r2, "cashier1b", amount="40.00")
    mine = client(c["cashier1"]).get("/api/v1/payments/").data["results"]
    assert [p["amount"] for p in mine] == ["50.00"]
    assert [p["amount"] for p in client(c["cashier1b"]).get("/api/v1/payments/").data["results"]] == ["40.00"]
    assert len(client(c["mgr1"]).get("/api/v1/payments/").data["results"]) == 2
    assert len(client(c["admin"]).get("/api/v1/payments/").data["results"]) == 2
    assert client(c["admin_b"]).get("/api/v1/payments/").data["results"] == []
    assert len(client(c["cashier1"]).get("/api/v1/receipts/").data["results"]) == 1
    assert client(c["mech1"]).get("/api/v1/payments/").status_code == 403


def test_customer_sees_only_own_payments_and_receipts(c, outbox):
    res1, res2 = reserve(c), reserve(c, "cust2", v="v2", start=10, end=12)
    record(c, res1, amount="50.00")
    from apps.reservations.models import Reservation as R
    R.objects.filter(pk=res2.pk).update(pickup_branch=c["a1"])
    record(c, res2, amount="40.00")
    pays = client(c["cust"]).get("/api/v1/payments/").data["results"]
    assert [p["amount"] for p in pays] == ["50.00"]
    rid = Receipt.objects.get(payment__customer=c["cust2"]).id
    assert client(c["cust"]).get(f"/api/v1/receipts/{rid}/").status_code == 404
    assert client(c["admin_b"]).get(f"/api/v1/receipts/{rid}/").status_code == 404
    assert client(c["cust"]).post(f"/api/v1/receipts/{Receipt.objects.get(payment__customer=c['cust']).id}/email/").status_code == 403


def test_receipts_are_immutable_and_sequentially_numbered(c, outbox):
    res = reserve(c)
    record(c, res, amount="100.00")
    record(c, res, amount="100.00")
    numbers = list(Receipt.objects.order_by("created_at").values_list("number", flat=True))
    assert numbers[0].endswith("000001") and numbers[1].endswith("000002")
    rc = Receipt.objects.first()
    rc.content = {"amount": "1.00"}
    with pytest.raises(ValueError):
        rc.save()
    rc.refresh_from_db()
    assert rc.content["amount"] != "1.00"
    assert client(c["cashier1"]).post(f"/api/v1/receipts/{rc.id}/email/").status_code in (200, 404)


# ---------------------------------------------------------------- refunds
def paid_reservation(c):
    res = reserve(c)
    record(c, res, who="cashier1")
    return res, Payment.objects.get()


def test_refund_flow_with_approval_and_processing(c, outbox):
    res, p = paid_reservation(c)
    cash = client(c["cashier1"])
    r = cash.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "50.00", "reason": "Goodwill"}, format="json")
    assert r.status_code == 201
    rid = r.data["id"]
    assert cash.post(f"/api/v1/refunds/{rid}/approve/").status_code == 403  # cashiers cannot approve
    assert client(c["mgr1"]).post(f"/api/v1/refunds/{rid}/process/", {"reference": "X"}, format="json").status_code == 400  # not approved yet
    assert client(c["mgr1"]).post(f"/api/v1/refunds/{rid}/approve/").status_code == 200
    assert client(c["mgr1"]).post(f"/api/v1/refunds/{rid}/approve/").status_code == 400  # already decided
    assert client(c["mgr1"]).post(f"/api/v1/refunds/{rid}/process/", {"reference": ""}, format="json").status_code == 400
    assert client(c["mgr1"]).post(f"/api/v1/refunds/{rid}/process/", {"reference": "MM-REF-1"}, format="json").status_code == 200
    p.refresh_from_db()
    res.refresh_from_db()
    assert p.refunded_amount == Decimal("50.00") and res.deposit_paid == Decimal("150.00")
    assert any(m["subject"] == "Refund processed" for m in outbox.to("cust@a.test"))
    assert AuditLog.objects.filter(action="refund.processed").exists()


def test_refund_limits_and_self_approval(c, outbox):
    res, p = paid_reservation(c)
    mgr = client(c["mgr1"])
    assert mgr.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "999.00", "reason": "x"}, format="json").status_code == 400
    assert mgr.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "10.00", "reason": " "}, format="json").status_code == 400
    r = mgr.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "300.00", "reason": "Dispute"}, format="json")
    assert r.status_code == 201
    assert mgr.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "100.00", "reason": "More"},
                    format="json").status_code == 400  # only 50 is still refundable
    assert mgr.post(f"/api/v1/refunds/{r.data['id']}/approve/").status_code == 400  # cannot approve own request
    assert client(c["admin"]).post(f"/api/v1/refunds/{r.data['id']}/approve/").status_code == 200


def test_refund_idempotency_and_isolation(c, outbox):
    res, p = paid_reservation(c)
    cl = client(c["cashier1"])
    a = cl.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "20.00", "reason": "r"}, format="json", HTTP_IDEMPOTENCY_KEY="r1")
    b = cl.post("/api/v1/refunds/", {"payment": str(p.id), "amount": "20.00", "reason": "r"}, format="json", HTTP_IDEMPOTENCY_KEY="r1")
    assert a.data["id"] == b.data["id"] and Refund.objects.count() == 1
    assert client(c["admin_b"]).post("/api/v1/refunds/", {"payment": str(p.id), "amount": "1.00", "reason": "r"}, format="json").status_code == 404
    assert client(c["cashier2"]).post("/api/v1/refunds/", {"payment": str(p.id), "amount": "1.00", "reason": "r"}, format="json").status_code == 400
    assert client(c["admin_b"]).get("/api/v1/refunds/").data["results"] == []
    assert client(c["customer"]).get("/api/v1/refunds/").status_code == 403


def test_cancelling_paid_reservation_queues_refund_and_final_state_is_refunded(c, outbox):
    res, p = paid_reservation(c)
    r = client(c["cust"]).post(f"/api/v1/reservations/{res.id}/cancel/", {"reason": "Changed plans"}, format="json")
    assert r.status_code == 200
    rf = Refund.objects.get()
    assert rf.system_generated and rf.amount == Decimal("350.00")
    client(c["admin"]).post(f"/api/v1/refunds/{rf.id}/approve/")
    assert client(c["admin"]).post(f"/api/v1/refunds/{rf.id}/process/", {"reference": "BANK-9"}, format="json").status_code == 200
    res.refresh_from_db()
    assert res.status == "refunded" and res.amount_paid == 0 and res.deposit_paid == 0


def test_payment_rows_are_protected_from_deletion(c, outbox):
    res, p = paid_reservation(c)
    from django.db.models import ProtectedError
    with pytest.raises(ProtectedError):
        res.delete()
    assert client(c["admin"]).delete(f"/api/v1/payments/{p.id}/").status_code == 405
