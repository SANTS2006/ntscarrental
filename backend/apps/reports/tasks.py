from celery import shared_task

from . import schedules


@shared_task
def send_scheduled_reports() -> int:
    return schedules.send_due()
