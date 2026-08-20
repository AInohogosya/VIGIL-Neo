from __future__ import annotations

import asyncio

from vigil.gateway.discord_gateway import DiscordGateway
from vigil.sensorium.sensorium import Sensorium


def _gateway(sensorium: Sensorium, allowed: set[str]) -> DiscordGateway:
    return DiscordGateway(
        "test-token",
        sensorium,
        allowed_channels=allowed,
        stop_when=lambda: True,
    )


def _dispatch(*, channel_id: str = "3001", author_bot: bool = False) -> dict:
    return {
        "op": 0,
        "t": "MESSAGE_CREATE",
        "d": {
            "id": "1001",
            "channel_id": channel_id,
            "content": "hello vigil",
            "author": {"id": "2001", "bot": author_bot},
        },
    }


def test_message_create_becomes_sensor_event_for_allowed_channel():
    sensorium = Sensorium()
    _gateway(sensorium, {"3001"})._handle_dispatch(_dispatch())

    event = asyncio.run(sensorium.drain_once())[0]
    assert event.source == "discord"
    assert event.context_key == "discord:user:2001:channel:3001"
    assert event.payload["text"] == "hello vigil"
    assert event.dedup_key == "discord:message:1001"


def test_message_create_is_rejected_for_unlisted_channel():
    sensorium = Sensorium()
    _gateway(sensorium, set())._handle_dispatch(_dispatch())
    assert sensorium.pending_count() == 0


def test_message_create_ignores_bot_authors():
    sensorium = Sensorium()
    _gateway(sensorium, {"3001"})._handle_dispatch(_dispatch(author_bot=True))
    assert sensorium.pending_count() == 0
