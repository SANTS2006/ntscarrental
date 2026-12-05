from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import ErrorEvent, RequestStat

KEEP_DAYS = 30


@shared_task
def prune_monitoring() -> int:
    cutoff = timezone.now() - timedelta(days=KEEP_DAYS)
    return (RequestStat.objects.filter(hour__lt=cutoff).delete()[0]
            + ErrorEvent.objects.filter(last_seen__lt=cutoff).delete()[0])
