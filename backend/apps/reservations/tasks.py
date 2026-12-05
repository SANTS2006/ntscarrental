from celery import shared_task

from . import services


@shared_task
def expire_unpaid_reservations() -> int:
    return services.expire_unpaid()
