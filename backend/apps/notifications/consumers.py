"""Live notification socket.

Browsers cannot send an Authorization header on a WebSocket, and a token in the URL would end up in server
logs, so the client authenticates with its first message. Each user joins only their own group.
"""
import asyncio
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import User

from .services import group_name

AUTH_TIMEOUT_SECONDS = 10
CLOSE_UNAUTHORISED = 4001


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    user_id = None
    expires = 0.0
    _timer = None

    async def connect(self):
        await self.accept()
        self._timer = asyncio.create_task(self._close_if_silent())

    async def _close_if_silent(self):
        await asyncio.sleep(AUTH_TIMEOUT_SECONDS)
        if self.user_id is None:
            await self.close(code=CLOSE_UNAUTHORISED)

    @database_sync_to_async
    def _allowed(self, user_id) -> bool:
        user = User.objects.select_related("tenant").filter(pk=user_id, is_active=True).first()
        return bool(user and not user.must_change_password and (user.tenant is None or user.tenant.is_live))

    async def receive_json(self, content, **kwargs):
        if self.user_id is not None or not isinstance(content, dict) or content.get("type") != "auth":
            return  # the socket is receive-only after authentication
        try:
            token = AccessToken(str(content.get("token", "")))
            user_id, expires = token["user_id"], float(token["exp"])
        except (TokenError, KeyError, ValueError):
            return await self.close(code=CLOSE_UNAUTHORISED)
        if not await self._allowed(user_id):
            return await self.close(code=CLOSE_UNAUTHORISED)
        self.user_id, self.expires = user_id, expires
        await self.channel_layer.group_add(group_name(user_id), self.channel_name)
        await self.send_json({"type": "ready"})

    async def notify(self, event):
        # Re-check on every push: an expired token or a disabled account stops receiving immediately.
        if time.time() >= self.expires or not await self._allowed(self.user_id):
            return await self.close(code=CLOSE_UNAUTHORISED)
        await self.send_json({"type": "notification", "data": event["data"]})

    async def disconnect(self, code):
        if self._timer:
            self._timer.cancel()
        if self.user_id is not None:
            await self.channel_layer.group_discard(group_name(self.user_id), self.channel_name)
