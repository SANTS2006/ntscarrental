"""Records errors that reach the log, and counts API requests. Neither may ever break a request."""
import hashlib
import logging
import re
import threading
import time
import traceback
from pathlib import Path

from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

FLUSH_SECONDS = 60
# Only plain words stay in a stored path; ids, tokens and anything else that could be personal or secret do not.
_WORD = re.compile(r"^(v1|[a-z][a-z-]{0,39})?$")
_local = threading.local()


def clean_path(path: str) -> str:
    return "/".join(part if _WORD.match(part) else ":id" for part in path.split("/"))[:200]


class ErrorRecorder(logging.Handler):
    """Attached to the error log. Stores what failed and where, never the message (it can hold user data)."""

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_local, "busy", False):
            return  # an error while recording an error is only printed
        _local.busy = True
        try:
            self._store(record)
        except Exception:  # the database may be the thing that is broken
            pass
        finally:
            _local.busy = False

    def _store(self, record) -> None:
        from .models import ErrorEvent

        kind, frames = record.levelname, []
        if record.exc_info and record.exc_info[0]:
            kind = record.exc_info[0].__name__
            frames = traceback.extract_tb(record.exc_info[2])
        lines = [f"{Path(f.filename).parent.name}/{Path(f.filename).name}:{f.lineno} in {f.name}" for f in frames]
        location = lines[-1] if lines else f"{Path(record.pathname).name}:{record.lineno}"
        request = getattr(record, "request", None)
        path = clean_path(getattr(request, "path", "") or "")
        fingerprint = hashlib.sha256(f"{record.name}|{kind}|{location}".encode()).hexdigest()
        with transaction.atomic():
            event, created = ErrorEvent.objects.get_or_create(fingerprint=fingerprint, defaults={
                "kind": kind[:120], "source": record.name[:120], "location": location[:300], "path": path,
                "method": (getattr(request, "method", "") or "")[:8], "trace": "\n".join(lines[-25:]),
                "last_seen": timezone.now()})
            if not created:
                ErrorEvent.objects.filter(pk=event.pk).update(count=F("count") + 1, last_seen=timezone.now(),
                                                              resolved=False)


class _Counter:
    """Counts in memory and writes at most once a minute, so counting costs almost nothing per request."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending: dict = {}
        self.written = time.monotonic()

    def add(self, status: int, milliseconds: int) -> None:
        hour = timezone.now().replace(minute=0, second=0, microsecond=0)
        with self.lock:
            row = self.pending.setdefault((hour, status // 100), [0, 0, 0])
            row[0] += 1
            row[1] += milliseconds
            row[2] = max(row[2], milliseconds)
            due = time.monotonic() - self.written >= FLUSH_SECONDS
        if due:
            self.flush()

    def flush(self) -> None:
        from .models import RequestStat

        with self.lock:
            batch, self.pending, self.written = self.pending, {}, time.monotonic()
        try:
            for (hour, status_class), (count, total, slowest) in batch.items():
                row, _ = RequestStat.objects.get_or_create(hour=hour, status_class=status_class)
                RequestStat.objects.filter(pk=row.pk).update(
                    count=F("count") + count, total_ms=F("total_ms") + total,
                    slowest_ms=Greatest(F("slowest_ms"), Value(slowest)))
        except Exception:
            logging.getLogger("monitoring").warning("Request counts could not be saved", exc_info=True)


counter = _Counter()


class MetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/v1/") or request.path.startswith("/api/v1/health/"):
            return self.get_response(request)
        started = time.perf_counter()
        response = self.get_response(request)
        counter.add(response.status_code, int((time.perf_counter() - started) * 1000))
        return response
