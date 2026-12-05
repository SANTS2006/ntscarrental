"""Collection reminders, return reminders and late-return notices. Safe to run as often as wanted:
a reminder is sent once (late notices once per day) thanks to the notification dedupe key and email dedupe."""
from datetime import timedelta

from django.utils import timezone

from apps.core.email import send_templated
from apps.reservations.models import Reservation

from .models import Notification
from .services import deliver, staff_audience

R = Reservation.Status
WINDOW = timedelta(hours=24)


def _remind(reservation, *, key: str, title: str, body: str) -> bool:
    customer = reservation.customer
    # The history of what was already sent is the notification table, independent of the in-app preference.
    if Notification.objects.filter(recipient=customer, dedupe_key=key).exists():
        return False
    link = f"/rentals/{reservation.tenant.slug}/account"
    Notification.objects.create(tenant=reservation.tenant, recipient=customer, category="reminders", title=title,
                                body=body, link=link, dedupe_key=key)
    send_templated(to=customer.email, tenant=reservation.tenant, subject=f"{title} ({reservation.reference})",
                   heading=title, paragraphs=[body], dedupe_key=key, link=link)
    return True


def send_reservation_reminders(now=None) -> int:
    now = now or timezone.now()
    sent = 0
    base = Reservation.objects.select_related("customer", "tenant", "vehicle")
    for r in base.filter(status__in=[R.CONFIRMED, R.AWAITING_COLLECTION], start_at__gt=now, start_at__lte=now + WINDOW):
        sent += _remind(r, key=f"collect:{r.pk}", title="Vehicle collection reminder",
                        body=f"Collect your {r.vehicle.name} on {r.start_at:%Y-%m-%d %H:%M} UTC. "
                             "Bring your driving licence.")
    for r in base.filter(status=R.ACTIVE, end_at__gt=now, end_at__lte=now + WINDOW):
        sent += _remind(r, key=f"return:{r.pk}", title="Return reminder",
                        body=f"Please return your {r.vehicle.name} by {r.end_at:%Y-%m-%d %H:%M} UTC.")
    for r in base.filter(status=R.ACTIVE, end_at__lt=now):
        key = f"late:{r.pk}:{now:%Y%m%d}"
        if _remind(r, key=key, title="Your rental is overdue",
                   body=f"The {r.vehicle.name} was due on {r.end_at:%Y-%m-%d %H:%M} UTC. Late charges may apply."):
            sent += 1
            for person in staff_audience(r.tenant, "handover.process", branch_id=r.return_branch_id):
                deliver(person, category="rentals", title=f"Overdue rental {r.reference}", link="/company/rentals",
                        dedupe_key=key)
    return sent
