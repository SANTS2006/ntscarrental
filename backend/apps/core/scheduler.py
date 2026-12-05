"""Runs the scheduled tasks inside the web process, for hosting without a separate worker.

The task list and timings are CELERY_BEAT_SCHEDULE. When each job last ran is remembered in the cache, so a
restart does not run everything again. The jobs themselves are safe to repeat. While a free host has the service
asleep nothing runs; overdue jobs run when the next visitor wakes it.
"""
import logging
import threading
import time

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)
TICK = 60
SHORTEST = 300  # running every minute would keep a free database awake all the time


def run_due() -> list[str]:
    """Run every job whose time has come and return their names."""
    ran = []
    for name, job in settings.CELERY_BEAT_SCHEDULE.items():
        try:
            if name == "database-backup":
                from apps.backups import services as backups

                if backups.readiness():  # not set up: skip quietly instead of emailing a failure every day
                    continue
            if not cache.add(f"job:{name}", 1, max(int(job["schedule"]), SHORTEST)):
                continue
            import_string(job["task"])()
            ran.append(name)
        except Exception:
            logger.exception("Scheduled job %s failed", name)
    return ran


def _loop() -> None:
    while True:
        time.sleep(TICK)
        close_old_connections()
        try:
            run_due()
        finally:
            close_old_connections()


def start() -> None:
    threading.Thread(target=_loop, name="scheduler", daemon=True).start()
    logger.info("Scheduler started inside the web process")
