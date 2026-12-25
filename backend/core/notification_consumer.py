import asyncio
import time

from channels.generic.websocket import AsyncJsonWebsocketConsumer
from users.models import User

from core.notification_groups import notification_group_name


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        allowed_roles = {
            User.UserRole.CANDIDATE,
            User.UserRole.COMPANY,
            User.UserRole.ADMIN,
        }

        if self.scope.get("notification_ticket_store_unavailable"):
            await self.close(code=1013)
            return

        if (
            not user
            or not user.is_authenticated
            or not user.is_active
            or user.role not in allowed_roles
        ):
            await self.close(code=4401)
            return

        self.notification_group = notification_group_name(
            user.role,
            user.pk,
        )
        await self.channel_layer.group_add(
            self.notification_group,
            self.channel_name,
        )
        await self.accept()
        access_expires_at = self.scope.get(
            "notification_access_expires_at"
        )
        if access_expires_at:
            self.auth_expiry_task = asyncio.create_task(
                self._close_when_access_expires(access_expires_at)
            )

    async def disconnect(self, close_code):
        expiry_task = getattr(self, "auth_expiry_task", None)
        if expiry_task:
            expiry_task.cancel()

        group_name = getattr(self, "notification_group", None)
        if group_name:
            await self.channel_layer.group_discard(
                group_name,
                self.channel_name,
            )

    async def notification_created(self, event):
        await self.send_json(
            {
                "type": "notification.created",
                "notification": event["notification"],
            }
        )

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def _close_when_access_expires(self, access_expires_at):
        delay = max(0, access_expires_at - time.time())
        await asyncio.sleep(delay)
        await self.close(code=4401)
