import json
from unittest.mock import AsyncMock, patch

from asgiref.sync import async_to_sync
from channels.layers import channel_layers, get_channel_layer
from channels.testing import WebsocketCommunicator
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from admin_app.services.notification.notification_service import (
    AdminNotificationService,
)
from candidate_app.models import Notification
from candidate_app.services.notification.notification_service import (
    NotificationService,
)
from company_app.services.notification.notification_service import (
    CompanyNotificationService,
)
from core.notification_groups import notification_group_name
from hireflow.asgi import application
from user_auth.services.websocket_ticket_service import (
    WebSocketTicketService,
)
from users.models import User


class InMemoryTicketStore:
    def __init__(self):
        self.values = {}

    def set(self, key, value, ex, nx):
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    def getdel(self, key):
        return self.values.pop(key, None)


@override_settings(
    CHANNEL_LAYERS={
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        },
    },
    ALLOWED_HOSTS=["localhost", "testserver"],
)
class NotificationWebSocketTests(TransactionTestCase):
    def setUp(self):
        channel_layers.backends.clear()
        self.candidate = User.objects.create_user(
            email="candidate@example.com",
            password="test-password",
            role=User.UserRole.CANDIDATE,
        )
        self.other_candidate = User.objects.create_user(
            email="other@example.com",
            password="test-password",
            role=User.UserRole.CANDIDATE,
        )
        self.company = User.objects.create_user(
            email="company@example.com",
            password="test-password",
            role=User.UserRole.COMPANY,
        )
        self.admin = User.objects.create_user(
            email="admin@example.com",
            password="test-password",
            role=User.UserRole.ADMIN,
            is_staff=True,
        )

    def tearDown(self):
        channel_layers.backends.clear()

    @patch("user_auth.services.websocket_ticket_service._ticket_store")
    def test_ticket_endpoint_requires_auth_and_ticket_is_single_use(
        self,
        ticket_store,
    ):
        store = InMemoryTicketStore()
        ticket_store.return_value = store
        client = APIClient()

        unauthenticated_response = client.post(
            "/api/auth/notifications/ws-ticket/",
            {},
            format="json",
        )
        self.assertEqual(
            unauthenticated_response.status_code,
            401,
            unauthenticated_response.data,
        )

        access_token = AccessToken.for_user(self.candidate)
        client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        response = client.post(
            "/api/auth/notifications/ws-ticket/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        ticket = response.data["ticket"]
        self.assertIsNotNone(WebSocketTicketService.consume_ticket(ticket))
        self.assertIsNone(WebSocketTicketService.consume_ticket(ticket))
        store.values[
            f"{WebSocketTicketService.KEY_PREFIX}expired"
        ] = json.dumps(
            {
                "user_id": str(self.candidate.pk),
                "role": User.UserRole.CANDIDATE,
                "access_expires_at": 1,
            }
        )
        self.assertIsNone(
            WebSocketTicketService.consume_ticket("expired")
        )

    def test_websocket_authenticates_from_ticket_and_isolates_users(self):
        payloads = {
            "candidate-ticket": {
                "user_id": str(self.candidate.pk),
                "role": User.UserRole.CANDIDATE,
                "access_expires_at": 4_102_444_800,
            },
            "other-ticket": {
                "user_id": str(self.other_candidate.pk),
                "role": User.UserRole.CANDIDATE,
                "access_expires_at": 4_102_444_800,
            },
            "company-ticket": {
                "user_id": str(self.company.pk),
                "role": User.UserRole.COMPANY,
                "access_expires_at": 4_102_444_800,
            },
            "admin-ticket": {
                "user_id": str(self.admin.pk),
                "role": User.UserRole.ADMIN,
                "access_expires_at": 4_102_444_800,
            },
        }

        async def exercise_connections():
            candidate_socket = WebsocketCommunicator(
                application,
                "/ws/notifications/?ticket=candidate-ticket",
                headers=[(b"origin", b"http://localhost")],
            )
            other_socket = WebsocketCommunicator(
                application,
                "/ws/notifications/?ticket=other-ticket",
                headers=[(b"origin", b"http://localhost")],
            )
            company_socket = WebsocketCommunicator(
                application,
                "/ws/notifications/?ticket=company-ticket",
                headers=[(b"origin", b"http://localhost")],
            )
            admin_socket = WebsocketCommunicator(
                application,
                "/ws/notifications/?ticket=admin-ticket",
                headers=[(b"origin", b"http://localhost")],
            )
            try:
                candidate_connected, _ = await candidate_socket.connect()
                other_connected, _ = await other_socket.connect()
                company_connected, _ = await company_socket.connect()
                admin_connected, _ = await admin_socket.connect()
                self.assertTrue(candidate_connected)
                self.assertTrue(other_connected)
                self.assertTrue(company_connected)
                self.assertTrue(admin_connected)

                await candidate_socket.send_json_to([])
                await candidate_socket.send_json_to({"type": "ping"})
                heartbeat = await candidate_socket.receive_json_from()
                self.assertEqual(heartbeat["type"], "pong")

                recipients = [
                    (self.candidate, User.UserRole.CANDIDATE, candidate_socket),
                    (self.company, User.UserRole.COMPANY, company_socket),
                    (self.admin, User.UserRole.ADMIN, admin_socket),
                ]
                for notification_id, (user, role, _) in enumerate(
                    recipients,
                    start=71,
                ):
                    await get_channel_layer().group_send(
                        notification_group_name(role, user.pk),
                        {
                            "type": "notification.created",
                            "notification": {
                                "id": notification_id,
                                "notification_type": "NEW_JOB_APPLICATION",
                                "title": "New notification",
                                "message": "Notification event",
                                "action_url": "/notifications",
                                "is_read": False,
                                "created_at": "2025-01-01T00:00:00+00:00",
                            },
                        },
                    )

                for notification_id, (_, _, socket) in enumerate(
                    recipients,
                    start=71,
                ):
                    received = await socket.receive_json_from()
                    self.assertEqual(
                        received["notification"]["id"],
                        notification_id,
                    )

                self.assertTrue(
                    await other_socket.receive_nothing(timeout=0.1)
                )
                self.assertTrue(
                    await candidate_socket.receive_nothing(timeout=0.1)
                )
                self.assertTrue(
                    await company_socket.receive_nothing(timeout=0.1)
                )
                self.assertTrue(
                    await admin_socket.receive_nothing(timeout=0.1)
                )
            finally:
                await candidate_socket.disconnect()
                await other_socket.disconnect()
                await company_socket.disconnect()
                await admin_socket.disconnect()

        with patch(
            "user_auth.services.websocket_ticket_service."
            "WebSocketTicketService.consume_ticket",
            side_effect=lambda ticket: payloads.get(ticket),
        ):
            async_to_sync(exercise_connections)()

    def test_websocket_rejects_missing_or_mismatched_ticket(self):
        invalid_payloads = {
            "wrong-role": {
                "user_id": str(self.candidate.pk),
                "role": User.UserRole.COMPANY,
                "access_expires_at": 4_102_444_800,
            },
            "expired": {
                "user_id": str(self.candidate.pk),
                "role": User.UserRole.CANDIDATE,
                "access_expires_at": 1,
            },
        }

        async def verify_rejected(ticket):
            communicator = WebsocketCommunicator(
                application,
                f"/ws/notifications/?ticket={ticket}",
                headers=[(b"origin", b"http://localhost")],
            )
            connected, _ = await communicator.connect()
            self.assertFalse(connected)

        with patch(
            "user_auth.services.websocket_ticket_service."
            "WebSocketTicketService.consume_ticket",
            side_effect=lambda ticket: invalid_payloads.get(ticket),
        ):
            async_to_sync(verify_rejected)("unknown")
            async_to_sync(verify_rejected)("wrong-role")
            async_to_sync(verify_rejected)("expired")

    def test_redis_channel_layer_delivers_notification_events(self):
        async def exercise_connection():
            communicator = WebsocketCommunicator(
                application,
                "/ws/notifications/?ticket=redis-ticket",
                headers=[(b"origin", b"http://localhost")],
            )
            try:
                connected, _ = await communicator.connect()
                self.assertTrue(connected)

                await get_channel_layer().group_send(
                    notification_group_name(
                        User.UserRole.CANDIDATE,
                        self.candidate.pk,
                    ),
                    {
                        "type": "notification.created",
                        "notification": {
                            "id": 99,
                            "notification_type": "RESUME_SCREENING_COMPLETED",
                            "title": "Redis delivery",
                            "message": "Delivered through Redis.",
                            "action_url": "",
                            "is_read": False,
                            "created_at": "2025-01-01T00:00:00+00:00",
                        },
                    },
                )

                received = await communicator.receive_json_from()
                self.assertEqual(received["notification"]["id"], 99)
            finally:
                await communicator.disconnect()

        redis_channel_layers = {
            "default": {
                "BACKEND": "channels_redis.core.RedisChannelLayer",
                "CONFIG": {
                    "hosts": ["redis://redis:6379/15"],
                    "capacity": 100,
                    "expiry": 60,
                },
            },
        }
        ticket_payload = {
            "user_id": str(self.candidate.pk),
            "role": User.UserRole.CANDIDATE,
            "access_expires_at": 4_102_444_800,
        }
        with override_settings(CHANNEL_LAYERS=redis_channel_layers):
            channel_layers.backends.clear()
            try:
                with patch(
                    "user_auth.services.websocket_ticket_service."
                    "WebSocketTicketService.consume_ticket",
                    return_value=ticket_payload,
                ):
                    async_to_sync(exercise_connection)()
            finally:
                channel_layers.backends.clear()

    @patch("core.services.notification_broadcast_service.get_channel_layer")
    def test_candidate_company_and_admin_notifications_publish_after_commit(
        self,
        get_layer,
    ):
        layer = type("Layer", (), {"group_send": AsyncMock()})()
        get_layer.return_value = layer

        with transaction.atomic():
            NotificationService.create_notification(
                user=self.candidate,
                notification_type=(
                    Notification.NotificationType.RESUME_SCREENING_COMPLETED
                ),
                title="Candidate notification",
                message="Candidate event",
            )
            CompanyNotificationService.create_notification(
                user=self.company,
                notification_type=(
                    Notification.NotificationType.NEW_CANDIDATE_APPLIED
                ),
                title="Company notification",
                message="Company event",
            )
            admin_notifications = AdminNotificationService.notify_admins(
                notification_type=(
                    Notification.NotificationType.NEW_COMPANY_REGISTRATION
                ),
                title="Admin notification",
                message="Admin event",
                action_url="/admin/subscriptions/all-company-subscriptions",
            )
            layer.group_send.assert_not_awaited()

        self.assertEqual(layer.group_send.await_count, 3)
        groups = {
            call.args[0]
            for call in layer.group_send.await_args_list
        }
        self.assertEqual(
            groups,
            {
                notification_group_name(
                    User.UserRole.CANDIDATE,
                    self.candidate.pk,
                ),
                notification_group_name(
                    User.UserRole.COMPANY,
                    self.company.pk,
                ),
                notification_group_name(
                    User.UserRole.ADMIN,
                    self.admin.pk,
                ),
            },
        )
        self.assertEqual(len(admin_notifications), 1)
        admin_group = notification_group_name(
            User.UserRole.ADMIN,
            self.admin.pk,
        )
        admin_event = next(
            call.args[1]
            for call in layer.group_send.await_args_list
            if call.args[0] == admin_group
        )
        self.assertEqual(
            admin_event["notification"]["action_url"],
            "/admin/subscriptions/all-company-subscriptions",
        )

    @patch("core.services.notification_broadcast_service.get_channel_layer")
    def test_rolled_back_notification_is_not_published(self, get_layer):
        layer = type("Layer", (), {"group_send": AsyncMock()})()
        get_layer.return_value = layer

        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                NotificationService.create_notification(
                    user=self.candidate,
                    notification_type=(
                        Notification.NotificationType.RESUME_SCREENING_COMPLETED
                    ),
                    title="Rolled back",
                    message="This event must not be sent.",
                )
                raise RuntimeError("roll back")

        layer.group_send.assert_not_awaited()

    def test_celery_notification_path_uses_notification_publisher(self):
        from company_app.tasks import _create_offer_delivery_notification

        offer = type(
            "Offer",
            (),
            {
                "candidate": type("Candidate", (), {"user": self.candidate})(),
                "company": type("Company", (), {"company_name": "Acme"})(),
                "job": type("Job", (), {"title": "Engineer"})(),
                "application_id": 41,
            },
        )()
        layer = type("Layer", (), {"group_send": AsyncMock()})()

        with (
            patch(
                "company_app.tasks.OfferLetter.objects.select_related"
            ) as select_related,
            patch(
                "core.services.notification_broadcast_service."
                "get_channel_layer",
                return_value=layer,
            ),
        ):
            select_related.return_value.get.return_value = offer
            _create_offer_delivery_notification(9, "test-request")

        self.assertEqual(layer.group_send.await_count, 1)
        self.assertEqual(
            layer.group_send.await_args.args[0],
            notification_group_name(
                User.UserRole.CANDIDATE,
                self.candidate.pk,
            ),
        )
