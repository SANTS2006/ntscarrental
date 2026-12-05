"""ASGI entry point: HTTP through Django, WebSockets through Channels (origin checked against ALLOWED_HOSTS)."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_application = get_asgi_application()  # must run before importing anything that touches models

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.urls import path  # noqa: E402

from apps.notifications.consumers import NotificationConsumer  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_application,
    "websocket": AllowedHostsOriginValidator(URLRouter([path("ws/notifications/", NotificationConsumer.as_asgi())])),
})

from django.conf import settings  # noqa: E402

if settings.RUN_SCHEDULER:
    from apps.core import scheduler  # noqa: E402

    scheduler.start()
