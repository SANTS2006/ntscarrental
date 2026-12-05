"""Health checks for the load balancer or an uptime monitor. They reveal nothing beyond up or down."""
import logging

from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@never_cache
@require_safe
def live(request):
    """The process is running."""
    return JsonResponse({"status": "ok"})


def _database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _cache() -> None:
    cache.set("health-check", "1", 10)
    if cache.get("health-check") != "1":
        raise RuntimeError("cache did not return what was stored")


@never_cache
@require_safe
def ready(request):
    """The process can serve requests: database and cache answer."""
    failed = []
    for name, check in (("database", _database), ("cache", _cache)):
        try:
            check()
        except Exception:
            logger.exception("Health check failed: %s", name)
            failed.append(name)
    return JsonResponse({"status": "unavailable" if failed else "ok"}, status=503 if failed else 200)
