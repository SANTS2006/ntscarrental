"""Errors are recorded without user data; request counts are kept; only the platform administrator sees them."""
import logging

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.fleet.tests.test_fleet import client, w  # noqa: F401
from apps.monitoring.capture import clean_path, counter
from apps.monitoring.models import ErrorEvent, RequestStat
from apps.monitoring.tasks import prune_monitoring


def test_paths_lose_ids_and_tokens():
    assert clean_path("/api/v1/reservations/6f9619ff-8b86-d011-b42d-00c04fc964ff/cancel/") == "/api/v1/reservations/:id/cancel/"
    assert clean_path("/api/v1/public/catalogue/Xy9_AbCdEf12/") == "/api/v1/public/catalogue/:id/"
    assert clean_path("/api/v1/public/tenants/alpha/") == "/api/v1/public/tenants/alpha/"


@pytest.mark.django_db
def test_an_error_is_counted_once_per_place_and_its_message_is_not_kept():
    log = logging.getLogger("apps.test_monitoring")  # the recorder is configured on the root logger
    for _ in range(3):
        try:
            raise ValueError("secret@person.test password=hunter2")
        except ValueError:
            log.exception("Failed for secret@person.test")
    event = ErrorEvent.objects.get(source="apps.test_monitoring")
    assert event.count == 3 and event.kind == "ValueError" and "test_monitoring.py" in event.location
    stored = " ".join(str(v) for v in ErrorEvent.objects.values().get(pk=event.pk).values())
    assert "secret@person.test" not in stored and "hunter2" not in stored


def test_counts_and_access(w):
    counter.pending.clear()
    APIClient().get("/api/v1/public/plans/")
    APIClient().get("/api/v1/branches/")
    root = User.objects.create_user("root@platform.test", "Str0ng!Passw0rd#", full_name="R", role=Role.PLATFORM_ADMIN)
    api = APIClient()
    api.force_authenticate(root)
    data = api.get("/api/v1/platform/monitoring/").data
    assert data["last_24_hours"]["requests"] >= 2 and data["last_24_hours"]["refused"] >= 1
    assert RequestStat.objects.filter(status_class=2).exists()
    for who in ("admin", "mgr1"):
        assert client(w[who]).get("/api/v1/platform/monitoring/").status_code == 403
    event = ErrorEvent.objects.create(fingerprint="x", kind="KeyError", source="apps", last_seen="2000-01-01T00:00Z")
    assert api.post(f"/api/v1/platform/monitoring/errors/{event.pk}/resolve/").status_code == 200
    assert prune_monitoring() >= 1 and not ErrorEvent.objects.filter(pk=event.pk).exists()
