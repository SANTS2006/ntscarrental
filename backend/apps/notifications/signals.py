from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.audit.models import AuditLog
from apps.reservations.models import ReservationStatusHistory

from . import services


@receiver(post_save, sender=AuditLog, dispatch_uid="notify-from-audit")
def on_audit(sender, instance, created, **kwargs):
    if created and instance.action in services.EVENTS:
        transaction.on_commit(lambda: services.dispatch_audit(instance), robust=True)


@receiver(post_save, sender=ReservationStatusHistory, dispatch_uid="notify-customer-status")
def on_status(sender, instance, created, **kwargs):
    if created and instance.to_status in services.CUSTOMER_STATUS:
        transaction.on_commit(lambda: services.dispatch_status_change(instance), robust=True)
