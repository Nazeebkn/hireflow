from urllib.parse import parse_qs

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from redis.exceptions import RedisError

from user_auth.services.websocket_ticket_service import (
    WebSocketTicketService,
)
from users.models import User


class NotificationWebSocketTicketMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        scope = dict(scope)
        scope["user"] = AnonymousUser()
        scope["notification_ticket_store_unavailable"] = False

        query = parse_qs(
            scope.get("query_string", b"").decode("ascii", errors="ignore")
        )
        ticket = query.get("ticket", [None])[0]

        if ticket:
            try:
                ticket_payload = await sync_to_async(
                    WebSocketTicketService.consume_ticket,
                    thread_sensitive=False,
                )(ticket)
            except RedisError:
                scope["notification_ticket_store_unavailable"] = True
                ticket_payload = None

            if ticket_payload:
                user = await database_sync_to_async(
                    self._get_active_user
                )(ticket_payload)
                if user:
                    scope["user"] = user
                    scope["notification_access_expires_at"] = (
                        ticket_payload["access_expires_at"]
                    )

        return await self.inner(scope, receive, send)

    @staticmethod
    def _get_active_user(ticket_payload):
        try:
            user = User.objects.get(pk=ticket_payload["user_id"])
        except (TypeError, ValueError, User.DoesNotExist):
            return None

        try:
            access_expires_at = int(
                ticket_payload["access_expires_at"]
            )
        except (TypeError, ValueError, OverflowError):
            return None

        if (
            not user.is_active
            or user.role != ticket_payload["role"]
            or access_expires_at <= int(timezone.now().timestamp())
        ):
            return None

        return user
