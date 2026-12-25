import os
import time
from datetime import timedelta

from asgiref.sync import async_to_sync
from livekit import api


class LiveKitService:
    MAX_HR_INTERVIEW_TOKEN_TTL = timedelta(minutes=10)

    @staticmethod
    def get_hr_interview_room_name(interview_id, session_id=None):
        room_name = f"hr-interview-{interview_id}"
        if session_id is not None:
            return f"{room_name}-{session_id}"
        return room_name

    @staticmethod
    def generate_token(
        room_name,
        identity,
        participant_name,
        ttl=None,
        session_id=None,
    ):
        api_key = os.getenv("LIVEKIT_API_KEY")
        api_secret = os.getenv("LIVEKIT_API_SECRET")

        if not api_key or not api_secret:
            raise ValueError(
                "LiveKit API credentials are not configured."
            )

        access_token = (
            api.AccessToken(api_key, api_secret)
            .with_identity(str(identity))
            .with_name(participant_name)
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=room_name,
                )
            )
        )
        token_ttl = ttl
        if (
            token_ttl is None
            or token_ttl > LiveKitService.MAX_HR_INTERVIEW_TOKEN_TTL
        ):
            token_ttl = LiveKitService.MAX_HR_INTERVIEW_TOKEN_TTL
        access_token = access_token.with_ttl(token_ttl)
        if session_id is not None:
            access_token = access_token.with_metadata(str(session_id))
        token = access_token.to_jwt()

        return token

    @staticmethod
    def remove_participant(room_name, identity):
        api_key = os.getenv("LIVEKIT_API_KEY")
        api_secret = os.getenv("LIVEKIT_API_SECRET")
        livekit_url = os.getenv("LIVEKIT_URL")

        if not livekit_url or not api_key or not api_secret:
            raise ValueError(
                "LiveKit server credentials are not configured."
            )

        async def remove():
            client = api.LiveKitAPI(
                url=livekit_url,
                api_key=api_key,
                api_secret=api_secret,
            )
            try:
                await client.room.remove_participant(
                    api.RoomParticipantIdentity(
                        room=room_name,
                        identity=identity,
                        revoke_token_ts=int(time.time()),
                    )
                )
            except api.twirp_client.TwirpError as error:
                if error.code == "not_found":
                    return False
                raise
            finally:
                await client.aclose()
            return True

        return async_to_sync(remove)()
