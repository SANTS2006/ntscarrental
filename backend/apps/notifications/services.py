"""Who is told about what.

Audit records drive staff notifications and reservation status history drives customer notifications, so every
audited action is covered from one place. Isolation rules live here:
* recipients are always members of the record's own company;
* branch-restricted staff only hear about their own branch;
* the person who did the action is not notified about it.
Delivery failures are logged and never undo the business operation (everything runs after commit).
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.apps import apps
from django.db import IntegrityError, transaction

from apps.accounts.models import Role, User
from apps.accounts.rbac import has_perm
from apps.core.email import send_templated

from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)


def group_name(user_id) -> str:
    return f"user_{str(user_id).replace('-', '')}"


def payload(n: Notification) -> dict:
    return {"id": str(n.pk), "category": n.category, "title": n.title, "body": n.body, "link": n.link,
            "read_at": None, "created_at": n.created_at.isoformat()}


def push(notification: Notification) -> None:
    """Best-effort live delivery; the row is already saved, so the bell still shows it on next refresh."""
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(group_name(notification.recipient_id),
                                            {"type": "notify", "data": payload(notification)})
    except Exception:
        logger.warning("Live notification push failed", exc_info=True)


def deliver(user: User, *, category: str, title: str, body: str = "", link: str = "", dedupe_key: str = "") -> bool:
    """Create one notification honouring the user's preferences. Returns False if skipped or duplicate."""
    pref = NotificationPreference.objects.filter(user=user, category=category).first()
    in_app, email = (pref.in_app, pref.email) if pref else (True, False)
    created = False
    if in_app:
        try:
            with transaction.atomic():
                n = Notification.objects.create(tenant=user.tenant, recipient=user, category=category,
                                                title=title[:140], body=body[:400], link=link[:200],
                                                dedupe_key=dedupe_key[:100])
        except IntegrityError:
            return False
        push(n)
        created = True
    if email:
        send_templated(to=user.email, tenant=user.tenant, subject=title, heading=title, paragraphs=[body or title],
                       dedupe_key=f"note:{user.pk}:{dedupe_key}" if dedupe_key else "", link=link)
    return created


def staff_audience(tenant, permission: str, *, branch_id=None, branch_bound=True, exclude=None) -> list[User]:
    people = (User.objects.filter(tenant=tenant, is_active=True).exclude(role=Role.CUSTOMER)
              .select_related("staff_profile", "tenant"))
    out = []
    for person in people:
        if exclude is not None and person.pk == exclude.pk:
            continue
        if person.is_branch_restricted:
            if branch_id is None and branch_bound:
                continue  # unknown branch: never guess for a branch-bound event
            if branch_id is not None and person.branch_id != branch_id:
                continue
        if has_perm(person, permission):
            out.append(person)
    return out


# action -> (model, category, permission, branch attribute path, branch_bound, title, link)
EVENTS = {
    "reservation.created": ("reservations.Reservation", "reservations", "reservations.view", "pickup_branch_id", True,
                            "New reservation {o.reference}", "/company/rentals"),
    "reservation.cancelled": ("reservations.Reservation", "reservations", "reservations.view", "pickup_branch_id", True,
                              "Reservation {o.reference} cancelled", "/company/rentals"),
    "enquiry.received": ("offerings.RentalRequest", "requests", "reservations.view", "branch_id", False,
                         "New request {o.reference}", "/company/requests"),
    "payment.succeeded": ("payments.Payment", "payments", "payments.view", "branch_id", True,
                          "Payment received: {o.currency} {o.amount}", "/company/payments"),
    "payment.failed": ("payments.Payment", "payments", "payments.view", "branch_id", True,
                       "Payment failed: {o.reference}", "/company/payments"),
    "refund.requested": ("payments.Refund", "payments", "refunds.manage", "payment.branch_id", True,
                         "Refund awaiting approval: {o.amount}", "/company/refunds"),
    "customer.registered": ("accounts.User", "customers", "customers.manage", None, False,
                            "New customer: {o.full_name}", "/company/customers"),
    "vehicle.handed_over": ("rentals.VehicleHandover", "rentals", "handover.process", "reservation.pickup_branch_id",
                            True, "Vehicle handed over: {o.reservation.reference}", "/company/rentals"),
    "vehicle.returned": ("rentals.VehicleReturn", "rentals", "handover.process", "reservation.return_branch_id", True,
                         "Vehicle returned: {o.reservation.reference}", "/company/rentals"),
    "deposit.dispute_raised": ("rentals.DepositDispute", "payments", "deposits.manage",
                               "entry.reservation.return_branch_id", True, "A customer disputed a deposit deduction",
                               "/company/deposits"),
    "maintenance.scheduled": ("maintenance.MaintenanceRecord", "maintenance", "maintenance.manage", "branch_id", True,
                              "Maintenance scheduled", "/company/maintenance"),
    "maintenance.completed": ("maintenance.MaintenanceRecord", "maintenance", "maintenance.manage", "branch_id", True,
                              "Maintenance completed", "/company/maintenance"),
    "vehicle.transferred": ("fleet.Vehicle", "fleet", "vehicles.manage", "branch_id", True,
                            "Vehicle transferred in: {o.name}", "/company/vehicles"),
    "staff.created": ("accounts.User", "staff", "staff.manage", "branch_id", True, "New staff member: {o.full_name}",
                      "/company/staff"),
    "shift.closed": ("payments.CashierShift", "payments", "refunds.manage", "branch_id", True,
                     "Cash shift closed with a variance of {o.variance}", "/company/dashboard"),
}


def _resolve(obj, path):
    for part in path.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj


def dispatch_audit(record) -> int:
    spec = EVENTS.get(record.action)
    if spec is None or record.tenant_id is None:
        return 0
    model_label, category, permission, branch_path, branch_bound, title, link = spec
    model = apps.get_model(model_label)
    obj = model.objects.filter(pk=record.resource_id).first() if record.resource_id else None
    if obj is None:
        return 0
    tenant_id = getattr(obj, "tenant_id", None)
    if tenant_id != record.tenant_id:
        return 0  # never describe another company's record
    if record.action == "shift.closed" and not obj.variance:
        return 0
    branch_id = _resolve(obj, branch_path) if branch_path else None
    sent = 0
    for person in staff_audience(record.tenant, permission, branch_id=branch_id, branch_bound=branch_bound,
                                 exclude=record.user):
        sent += deliver(person, category=category, title=title.format(o=obj), link=link,
                        dedupe_key=f"audit:{record.pk}")
    return sent


CUSTOMER_STATUS = {
    "confirmed": ("Your reservation is confirmed", "Your booking {ref} is confirmed. Please sign the rental agreement."),
    "cancelled": ("Your reservation was cancelled", "Booking {ref} has been cancelled."),
    "active": ("Your rental has started", "You have collected the vehicle for booking {ref}. Drive safely."),
    "returned": ("Vehicle returned", "We received the vehicle for booking {ref}."),
    "completed": ("Rental completed", "Booking {ref} is complete. Thank you."),
    "refunded": ("Refund completed", "The refund for booking {ref} has been completed."),
}


def dispatch_status_change(history) -> None:
    """Customer in-app notice and email for important reservation status changes."""
    message = CUSTOMER_STATUS.get(history.to_status)
    if message is None:
        return
    reservation = history.reservation
    customer = reservation.customer
    title, body = message[0], message[1].format(ref=reservation.reference)
    link = f"/rentals/{reservation.tenant.slug}/account"
    deliver(customer, category="reservations", title=title, body=body, link=link, dedupe_key=f"status:{history.pk}")
    send_templated(to=customer.email, tenant=reservation.tenant, subject=f"{title} ({reservation.reference})",
                   heading=title, paragraphs=[body], dedupe_key=f"status-mail:{history.pk}", link=link)
