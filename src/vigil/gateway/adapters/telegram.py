"""Telegram adapter — official Bot API (Section 17).

Handles topics in supergroups (message_thread_id), inline keyboards, silent
follow-up chunks (disable_notification), and the edit-until-limit strategy.
"""

from __future__ import annotations

from typing import Any

import httpx

from vigil.common.log import get_logger
from vigil.common.redact import redact
from vigil.gateway.adapters import Adapter, OutboundPayload

log = get_logger("gateway.telegram")

API = "https://api.telegram.org"


class TelegramAdapter(Adapter):
    channel = "telegram"

    def __init__(self, token: str, client: httpx.AsyncClient | None = None) -> None:
        super().__init__(client)
        self.token = token
        # Telegram getUpdates performs a 30-second long poll. The HTTP read timeout
        # must exceed that server-side wait or every healthy empty poll becomes a
        # ReadTimeout before Telegram can return its normal empty result.
        timeout = httpx.Timeout(40.0, connect=10.0, write=10.0, pool=10.0)
        self._client = client or httpx.AsyncClient(base_url=f"{API}/bot{token}", timeout=timeout)

    async def _call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        resp = await self._client.post(f"/{method}", json=params)
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"telegram API error: {redact(str(data))[:300]}")
        return data["result"]

    def _message_thread_id(self, context_key: str) -> int | None:
        # context key may be :topic:<topic>
        parts = context_key.split(":")
        if "topic" in parts:
            return int(parts[parts.index("topic") + 1])
        return None

    async def send(self, payload: OutboundPayload) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": self._chat_id(payload.context_key),
            "text": payload.text,
        }
        thread = self._message_thread_id(payload.context_key)
        if thread is not None:
            params["message_thread_id"] = thread
        if payload.options.get("silent"):
            params["disable_notification"] = True
        if payload.options.get("reply_to_message_id"):
            params["reply_to_message_id"] = int(payload.options["reply_to_message_id"])
        result = await self._call("sendMessage", params)
        return {"message_id": str(result["message_id"]), "chat_id": str(result["chat"]["id"])}

    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        options = {"silent": silent}
        if group and group.get("reply_to_message_id"):
            options["reply_to_message_id"] = group["reply_to_message_id"]
        payload = OutboundPayload(text=chunk, context_key=context_key, options=options)
        return await self.send(payload)

    async def edit_until_limit(self, message_id: int, chat_id: int, text: str) -> dict[str, Any]:
        """Progressive edit used by the ``edit_until_limit`` strategy."""
        return await self._call(
            "editMessageText",
            {"chat_id": chat_id, "message_id": message_id, "text": text},
        )

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        return await self._call("getChat", {"chat_id": int(external_id)})

    def _chat_id(self, context_key: str) -> int:
        key = context_key.split(":")
        return int(key[2])

    def capabilities(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "topics": True,
            "silent_notifications": True,
            "edits": True,
            "documents": True,
        }

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        chat_id = self._chat_id(context_key)
        return await self._call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
