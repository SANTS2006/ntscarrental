"""Extra `manage.py check --deploy` warnings."""
from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def deployment_checks(app_configs, **kwargs):
    found = []

    def warn(code, message):
        found.append(Warning(message, id=f"rental.{code}"))

    if len(settings.SECRET_KEY or "") < 50 or "insecure" in (settings.SECRET_KEY or ""):
        warn("W001", "DJANGO_SECRET_KEY should be a random string of at least 50 characters.")
    if not settings.REDIS_URL:
        warn("W002", "REDIS_URL is not set: rate limits, login lockout and live notifications are per process.")
    if not settings.TRUSTED_PROXY_COUNT:
        warn("W003", "TRUSTED_PROXY_COUNT is 0: behind a reverse proxy every visitor would share one rate limit.")
    if settings.ENABLE_DJANGO_ADMIN:
        warn("W004", "ENABLE_DJANGO_ADMIN is on: its sign-in has no lockout. Restrict it at the proxy or turn it off.")
    if settings.ENABLE_API_DOCS:
        warn("W005", "ENABLE_API_DOCS is on: the API description is public.")
    if not settings.ALLOWED_HOSTS or "*" in settings.ALLOWED_HOSTS:
        warn("W006", "DJANGO_ALLOWED_HOSTS should list your real host names.")
    if settings.DATABASES["default"].get("CONN_MAX_AGE"):
        warn("W007", "DB_CONN_MAX_AGE should be 0 under ASGI; use Neon's pooled connection string instead.")
    return found
