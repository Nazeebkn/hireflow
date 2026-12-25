import logging

from asgiref.sync import async_to_sync
from channels.exceptions import ChannelFull
from channels.layers import get_channel_layer
from django.db import transaction
from redis.exceptions import RedisError

from core.notification_groups import notification_group_name

logger = logging.getLogger(__name__)


def publish_notification_on_commit(notification):
    channel_layer = get_channel_layer()
    if channel_layer is None:
        logger.error(
            "Notification channel layer is unavailable for notification %s.",
            notification.pk,
        )
        return

    event = {
        "type": "notification.created",
        "notification": {
            "id": notification.pk,
            "notification_type": notification.notification_type,
            "title": notification.title,
            "message": notification.message,
            "action_url": notification.action_url,
            "is_read": notification.is_read,
            "created_at": notification.created_at.isoformat(),
        },
    }
    group_name = notification_group_name(
        notification.user.role,
        notification.user_id,
    )

    def publish():
        try:
            async_to_sync(channel_layer.group_send)(
                group_name,
                event,
            )
        except (ChannelFull, RedisError, OSError):
            logger.exception(
                "Failed to publish notification %s to its user group.",
                notification.pk,
            )

    transaction.on_commit(publish)
