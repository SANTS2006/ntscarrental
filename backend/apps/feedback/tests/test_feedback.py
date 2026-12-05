"""Reviews of returned rentals and customer support tickets."""
from rest_framework.test import APIClient

from apps.feedback.models import Review, SupportTicket
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.payments.tests.test_payments import reserve
from apps.reservations.models import Reservation
from apps.reservations.tests.test_reservations import c  # noqa: F401

REVIEWS, TICKETS = "/api/v1/reviews/", "/api/v1/support-tickets/"


def returned(c, who="cust", **kw):
    res = reserve(c, who, **kw)
    Reservation.objects.filter(pk=res.pk).update(status=Reservation.Status.COMPLETED)
    return res


def write(c, res, who="cust", rating=5, comment="Great car"):
    return client(c[who]).post(REVIEWS, {"reservation": str(res.pk), "rating": rating, "comment": comment},
                               format="json")


def test_only_ones_own_returned_rental_can_be_reviewed_once(c, outbox):
    booked = reserve(c, start=40, end=42)
    assert write(c, booked).status_code == 400  # not returned yet
    res = returned(c)
    assert write(c, res, who="cust2").status_code == 400
    assert write(c, res, who="custb").status_code == 400
    assert write(c, res, who="admin").status_code == 403
    assert write(c, res, rating=6).status_code == 400
    assert write(c, res).status_code == 201
    assert write(c, res).status_code == 400
    assert Review.objects.count() == 1


def test_public_reviews_hide_personal_details_and_hidden_ones(c, outbox):
    c["cust"].full_name = "Mariama Sesay"
    c["cust"].save()
    review_id = write(c, returned(c), rating=4).data["id"]
    url = f"/api/v1/public/tenants/{c['a'].slug}/reviews/"
    data = APIClient().get(url).json()
    assert data["average"] == 4.0 and data["results"][0]["name"] == "Mariama"
    assert "Sesay" not in str(data) and "cust@a.test" not in str(data) and "RES" not in str(data["results"])
    assert APIClient().get(f"/api/v1/public/tenants/{c['b'].slug}/reviews/").json()["count"] == 0

    admin = client(c["admin"])
    assert admin.post(f"{REVIEWS}{review_id}/reply/", {"reply": "Thank you"}, format="json").status_code == 200
    assert APIClient().get(url).json()["results"][0]["reply"] == "Thank you"
    assert client(c["admin_b"]).post(f"{REVIEWS}{review_id}/hide/").status_code == 404
    assert client(c["cust"]).post(f"{REVIEWS}{review_id}/hide/").status_code == 403
    assert client(c["cashier1"]).get(REVIEWS).status_code == 403
    assert admin.post(f"{REVIEWS}{review_id}/hide/").status_code == 200
    hidden = APIClient().get(url).json()
    assert hidden["count"] == 0 and hidden["average"] is None


def test_support_ticket_conversation_stays_private(c, outbox):
    r = client(c["cust"]).post(TICKETS, {"subject": "Child seat", "body": "Can I add one?"}, format="json")
    assert r.status_code == 201, r.data
    url = f"{TICKETS}{r.data['id']}/"
    for other in ("cust2", "custb", "admin_b"):
        assert client(c[other]).get(url).status_code == 404
        assert client(c[other]).post(url + "reply/", {"body": "x"}, format="json").status_code == 404
    assert client(c["cashier1"]).get(TICKETS).status_code == 403

    answer = client(c["admin"]).post(url + "reply/", {"body": "Yes."}, format="json")
    assert answer.status_code == 201 and answer.data["status"] == "answered"
    thread = client(c["cust"]).get(url).data["messages"]
    assert [m["from_staff"] for m in thread] == [False, True]
    assert client(c["cust"]).post(url + "close/").data["status"] == "closed"
    assert client(c["cust"]).post(url + "reply/", {"body": "One more"}, format="json").data["status"] == "open"


def test_ticket_limits_and_bookings(c, outbox):
    other = reserve(c, "cust2", start=30, end=32)
    r = client(c["cust"]).post(TICKETS, {"subject": "s", "body": "b", "reservation": str(other.pk)}, format="json")
    assert r.status_code == 404
    for n in range(5):
        assert client(c["cust"]).post(TICKETS, {"subject": f"s{n}", "body": "b"}, format="json").status_code == 201
    assert client(c["cust"]).post(TICKETS, {"subject": "six", "body": "b"}, format="json").status_code == 400
    assert client(c["admin"]).post(TICKETS, {"subject": "s", "body": "b"}, format="json").status_code == 403
    assert SupportTicket.objects.count() == 5
