from celery import shared_task

from . import services


@shared_task
def send_fleet_reminders() -> int:
    return services.send_reminder_digests()
