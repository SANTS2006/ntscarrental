from celery import shared_task
from django.core.management import call_command


@shared_task
def flush_expired_tokens() -> None:
    """Every sign-in leaves a row behind; remove the ones that can no longer be used."""
    call_command("flushexpiredtokens")
