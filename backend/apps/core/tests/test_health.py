from rest_framework.test import APIClient

from apps.accounts import tasks
from apps.core import health


def test_health_endpoints(db):
    client = APIClient()
    assert client.get("/api/v1/health/").json() == {"status": "ok"}
    assert client.get("/api/v1/health/ready/").status_code == 200
    assert client.post("/api/v1/health/").status_code == 405


def test_not_ready_without_a_database_and_says_nothing_more(db, monkeypatch):
    def down():
        raise RuntimeError("password=secret host=db")

    monkeypatch.setattr(health, "_database", down)
    response = APIClient().get("/api/v1/health/ready/")
    assert response.status_code == 503 and response.json() == {"status": "unavailable"}


def test_expired_token_cleanup_runs(db):
    tasks.flush_expired_tokens()
