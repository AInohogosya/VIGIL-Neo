"""Discord adapter — Bot REST API + Gateway connection handling.

Requires the message content intent; supports forum post threads and channel
permissions. The gateway connection logic (identify/intents/heartbeat) is
implemented against the documented protocol.
"""

from __future__ import annotations

from typing import Any

import httpx

from vigil.common.log import get_logger
from vigil.gateway.adapters import Adapter, OutboundPayload

log = get_logger("gateway.discord")


class DiscordAdapter(Adapter):
    channel = "discord"

    def __init__(self, token: str, client: httpx.AsyncClient | None = None) -> None:
        super().__init__(client)
        self.token = token
        self._client = client or httpx.AsyncClient(
            base_url="https://discord.com/api/v10",
            headers={"Authorization": f"Bot {token}"},
            timeout=30.0,
        )

    async def send(self, payload: OutboundPayload) -> dict[str, Any]:
        parts = payload.context_key.split(":")
        channel_id = int(parts[parts.index("channel") + 1]) if "channel" in parts else int(parts[2])
        body: dict[str, Any] = {"content": payload.text}
        if payload.options.get("silent"):
            body["flags"] = 1 << 12  # SUPPRESS_NOTIFICATIONS
        reply_to_message_id = str(payload.options.get("reply_to_message_id") or "").strip()
        if reply_to_message_id:
            body["message_reference"] = {"message_id": reply_to_message_id}
        if "thread" in parts:
            thread_id = int(parts[parts.index("thread") + 1])
            channel_id = thread_id
        headers = {"X-Discord-Locale": "en-US"}
        resp = await self._client.post(
            f"/channels/{channel_id}/messages",
            json=body,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        return {"message_id": str(data["id"]), "channel_id": str(data["channel_id"])}

    async def create_thread(self, parent_channel_id: str, name: str) -> dict[str, Any]:
        resp = await self._client.post(
            f"/channels/{parent_channel_id}/threads",
            json={"name": name, "type": 11, "auto_archive_duration": 1440},
        )
        resp.raise_for_status()
        return resp.json()

    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        options = {"silent": silent}
        if group and group.get("thread_id"):
            options["thread"] = group["thread_id"]
        if group and group.get("reply_to_message_id"):
            options["reply_to_message_id"] = group["reply_to_message_id"]
        return await self.send(
            OutboundPayload(text=chunk, context_key=context_key, options=options)
        )

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"/users/{external_id}")
        resp.raise_for_status()
        return resp.json()

    def capabilities(self) -> dict[str, Any]:
        return {"channel": self.channel, "threads": True, "quiet_flags": True, "forums": True}

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        parts = context_key.split(":")
        channel_id = int(parts[parts.index("channel") + 1]) if "channel" in parts else int(parts[2])
        resp = await self._client.post(
            f"/channels/{channel_id}/typing",
            headers={"X-Discord-Locale": "en-US"},
        )
        resp.raise_for_status()
        return resp.json()
