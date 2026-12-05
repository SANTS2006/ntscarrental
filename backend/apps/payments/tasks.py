from celery import shared_task

from . import services


@shared_task
def reconcile_pending_payments() -> int:
    return services.reconcile_pending()
