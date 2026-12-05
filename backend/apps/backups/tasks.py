from celery import shared_task

from . import services
from .models import Backup


@shared_task
def run_backup(backup_id: str) -> str:
    backup = Backup.objects.filter(pk=backup_id, status=Backup.Status.RUNNING).first()
    return services.execute(backup).status if backup else "missing"


@shared_task
def scheduled_backup() -> str:
    return services.scheduled_run()
