
import os
import logging

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from livekit import api

logger = logging.getLogger(__name__)

from core.services.livekit_webhook_service import LiveKitWebhookService

@csrf_exempt
@require_POST
def livekit_webhook(request):
    logger.info("LiveKit webhook request received.")

    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")

    if not api_key or not api_secret:
        logger.error("LiveKit credentials are missing.")
        return HttpResponse(status=500)

    auth_header = request.headers.get("Authorization")

    if not auth_header:
        logger.warning("LiveKit webhook request is missing Authorization.")
        return HttpResponse(status=401)

    try:
        receiver = api.WebhookReceiver(
            api.TokenVerifier(api_key, api_secret)
        )

        event = receiver.receive(
            request.body.decode("utf-8"),
            auth_header,
        )

    except Exception as error:
        logger.warning(
            "LiveKit webhook signature verification failed: error_type=%s",
            type(error).__name__,
        )
        return HttpResponse(status=401)

    room_name = event.room.name if event.room else None
    participant_identity = (
        event.participant.identity if event.participant else None
    )
    logger.info(
        "LiveKit webhook signature verified: event=%s event_id=%s "
        "room=%s identity=%s",
        event.event,
        event.id,
        room_name,
        participant_identity,
    )

    try:
        LiveKitWebhookService.process_event(event)
    except Exception:
        logger.exception(
            "LiveKit webhook processing failed: event=%s room=%s identity=%s",
            event.event,
            room_name,
            participant_identity,
        )
        return HttpResponse(status=500)

    logger.info(
        "LiveKit webhook handler returned; acknowledging HTTP 200: "
        "event=%s room=%s identity=%s",
        event.event,
        room_name,
        participant_identity,
    )

    return HttpResponse(status=200)
