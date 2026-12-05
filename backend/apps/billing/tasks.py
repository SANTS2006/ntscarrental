from celery import shared_task

from . import services


@shared_task
def reconcile_subscription_payments() -> int:
    return services.reconcile_pending()


@shared_task
def send_subscription_renewals() -> int:
    return services.send_renewals()
