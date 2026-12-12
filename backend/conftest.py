import re

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()  # throttle / lockout counters must not leak between tests
    yield
    cache.clear()


class Outbox:
    def __init__(self):
        self.messages: list[dict] = []

    def to(self, email):
        return [m for m in self.messages if m["to"][0]["email"] == email]

    def last_code(self, email):
        html = self.to(email)[-1]["htmlContent"]
        return re.search(r"letter-spacing:6px[^>]*>([A-Z0-9]{6})<", html).group(1)


@pytest.fixture
def outbox(settings, monkeypatch):
    """Runs the real email pipeline (Celery eager) but captures the Brevo HTTP payload."""
    settings.BREVO_API_KEY = "test-key"
    box = Outbox()
    monkeypatch.setattr("apps.core.email._post_to_brevo", box.messages.append)
    return box


@pytest.fixture(autouse=True)
def _platform_gate_off(settings):
    """Other features' tests sign in as the platform administrator directly; the gate has its own tests."""
    settings.PLATFORM_GATE_REQUIRED = False
