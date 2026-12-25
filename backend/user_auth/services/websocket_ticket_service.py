import json
import secrets
from functools import lru_cache

from django.conf import settings
from django.utils import timezone
from redis import Redis


@lru_cache(maxsize=1)
def _ticket_store():
    return Redis.from_url(
        settings.NOTIFICATION_REDIS_URL,
        decode_responses=True,
    )


class WebSocketTicketService:
    KEY_PREFIX = "hireflow:notification-ws-ticket:"

    @classmethod
    def issue_ticket(cls, user, access_token):
        ticket = secrets.token_urlsafe(32)
        expires_at = int(access_token["exp"])
        payload = json.dumps(
            {
                "user_id": str(user.pk),
                "role": user.role,
                "access_expires_at": expires_at,
            }
        )
        stored = _ticket_store().set(
            f"{cls.KEY_PREFIX}{ticket}",
            payload,
            ex=settings.NOTIFICATION_WS_TICKET_TTL,
            nx=True,
        )
        if not stored:
            raise RuntimeError("Unable to issue a WebSocket ticket.")

        return ticket

    @classmethod
    def consume_ticket(cls, ticket):
        raw_payload = _ticket_store().getdel(
            f"{cls.KEY_PREFIX}{ticket}"
        )
        if not raw_payload:
            return None

        try:
            payload = json.loads(raw_payload)
        except (TypeError, ValueError):
            return None

        required_fields = {
            "user_id",
            "role",
            "access_expires_at",
        }
        if (
            not isinstance(payload, dict)
            or not required_fields.issubset(payload)
        ):
            return None

        try:
            access_expires_at = int(payload["access_expires_at"])
        except (TypeError, ValueError, OverflowError):
            return None

        if access_expires_at <= int(timezone.now().timestamp()):
            return None

        payload["access_expires_at"] = access_expires_at
        return payload
