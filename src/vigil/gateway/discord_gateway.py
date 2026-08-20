"""Discord Gateway intake for ordinary bot messages."""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
from collections.abc import Callable
from typing import Any

from vigil.common.log import get_logger
from vigil.sensorium.sensorium import Sensorium

log = get_logger("gateway.discord_gateway")

GATEWAY_URL = "wss://gateway.discord.gg/?v=10&encoding=json"
GUILD_MESSAGES_INTENT = 1 << 9
MESSAGE_CONTENT_INTENT = 1 << 15
GATEWAY_INTENTS = GUILD_MESSAGES_INTENT | MESSAGE_CONTENT_INTENT


class DiscordGateway:
    """Reconnectable Discord Gateway client with fail-closed channel access."""

    def __init__(
        self,
        token: str,
        sensorium: Sensorium,
        *,
        allowed_channels: set[str],
        stop_when: Callable[[], bool],
    ) -> None:
        self._token = token
        self._sensorium = sensorium
        self._allowed_channels = set(allowed_channels)
        self._stop_when = stop_when
        self._sequence: int | None = None

    async def daemon(self) -> None:
        """Maintain a Gateway session while the owning runtime is alive."""
        delay = 1.0
        while not self._stop_when():
            heartbeat: asyncio.Task[None] | None = None
            try:
                import websockets

                async with websockets.connect(
                    GATEWAY_URL,
                    ping_interval=None,
                    close_timeout=5,
                    max_size=1_000_000,
                ) as websocket:
                    hello = await self._read_event(websocket)
                    if hello is None:
                        raise RuntimeError("Discord Gateway did not send HELLO")
                    hello_data = hello.get("d")
                    interval_ms = hello_data.get("heartbeat_interval") if isinstance(hello_data, dict) else None
                    if hello.get("op") != 10 or not isinstance(interval_ms, int):
                        raise RuntimeError("Discord Gateway did not send HELLO")
                    identify = {
                        "op": 2,
                        "d": {
                            "token": self._token,
                            "intents": GATEWAY_INTENTS,
                            "properties": {"os": "vigil", "browser": "vigil", "device": "vigil"},
                        },
                    }
                    await websocket.send(json.dumps(identify))
                    heartbeat = asyncio.create_task(
                        self._heartbeat(websocket, interval_ms / 1000)
                    )
                    delay = 1.0
                    while not self._stop_when():
                        event = await self._read_event(websocket, timeout=1.0)
                        if event is None:
                            continue
                        if isinstance(event.get("s"), int):
                            self._sequence = event["s"]
                        if event.get("op") == 0:
                            self._handle_dispatch(event)
                        elif event.get("op") in (7, 9):
                            break
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect transient failures
                log.warning("Discord Gateway disconnected (%s); retrying in %.1fs", type(exc).__name__, delay)
            finally:
                if heartbeat is not None:
                    heartbeat.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await heartbeat
            if not self._stop_when():
                await asyncio.sleep(delay + random.uniform(0, 0.5))
                delay = min(delay * 2, 30.0)

    async def _heartbeat(self, websocket: Any, interval: float) -> None:
        while not self._stop_when():
            await asyncio.sleep(interval)
            await websocket.send(json.dumps({"op": 1, "d": self._sequence}))

    async def _read_event(
        self, websocket: Any, *, timeout: float | None = None
    ) -> dict[str, Any] | None:
        try:
            receive = websocket.recv()
            raw = await receive if timeout is None else await asyncio.wait_for(receive, timeout)
        except TimeoutError:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("Discord Gateway payload was not an object")
        return event

    def _handle_dispatch(self, event: dict[str, Any]) -> None:
        if event.get("t") != "MESSAGE_CREATE":
            return
        payload = event.get("d")
        if not isinstance(payload, dict):
            return
        author = payload.get("author")
        if not isinstance(author, dict) or author.get("bot") is True:
            return
        channel_id = payload.get("channel_id")
        message_id = payload.get("id")
        content = payload.get("content")
        if (
            not isinstance(channel_id, str)
            or not isinstance(message_id, str)
            or not isinstance(content, str)
            or not content.strip()
        ):
            return
        if channel_id not in self._allowed_channels:
            log.info("ignoring Discord channel %s (not on the allowlist)", channel_id)
            return
        author_id = str(author.get("id", ""))
        guild_id = payload.get("guild_id")
        if isinstance(guild_id, str) and guild_id:
            context_key = f"discord:guild:{guild_id}:channel:{channel_id}"
        else:
            context_key = f"discord:user:{author_id}:channel:{channel_id}"
        inbound = self._sensorium.normalize(
            source="discord",
            channel="discord",
            context_key=context_key,
            salience=0.95,
            payload={
                "text": content,
                "author_id": author_id,
                "message_id": message_id,
                "channel_id": channel_id,
            },
            dedup_key=f"discord:message:{message_id}",
        )
        if self._sensorium.emit(inbound):
            log.info("Discord inbound from channel %s", channel_id)
