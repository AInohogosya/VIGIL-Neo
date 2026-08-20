"""Telegram long-poll intake — companion to the outbound adapter (Section 17).

Polls the Bot API ``getUpdates`` and normalizes inbound messages into
high-salience sensorium events with context keys that follow the gateway
grammar (``telegram:<scope>:<chat_id>``, with ``:thread:<id>`` in
supergroups), so the core loop can reply through the same adapter.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from vigil.common.demesne import atomic_write_text
from vigil.common.log import get_logger
from vigil.common.redact import redact
from vigil.gateway.adapters import OutboundPayload
from vigil.gateway.adapters.telegram import TelegramAdapter
from vigil.sensorium.sensorium import Sensorium

log = get_logger("gateway.telegram_bot")

TELEGRAM_COMMANDS = ("/start", "/hello", "/help")

WELCOME_TEXT = (
    "VIGIL is awake in this Demesne. Send me a message — it becomes an event "
    "in my mind, and I will answer."
)

_CHAT_SCOPES = {
    "private": "user",
    "group": "group",
    "supergroup": "group",
    "channel": "channel",
}


class TelegramBot:
    """Long-poll intake. Each update is acknowledged (offset) before handling."""

    def __init__(
        self,
        adapter: TelegramAdapter,
        sensorium: Sensorium,
        *,
        allowed_chats: set[str] | None = None,
        poll_interval: float = 0.5,
        offset_path: Path | str | None = None,
    ) -> None:
        self.adapter = adapter
        self.sensorium = sensorium
        self.allowed_chats = allowed_chats
        self._poll_interval = poll_interval
        self._offset_path = Path(offset_path) if offset_path else None
        self._offset = self._load_offset()
        self._consecutive_failures = 0
        self._last_error_type = ""

    def _load_offset(self) -> int:
        if self._offset_path is None or not self._offset_path.exists():
            return 0
        try:
            return max(0, int(json.loads(self._offset_path.read_text(encoding="utf-8")).get("offset", 0)))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            log.warning("invalid Telegram offset file; resetting offset")
            return 0

    def _persist_offset(self) -> None:
        if self._offset_path is not None:
            atomic_write_text(self._offset_path, json.dumps({"offset": self._offset}, sort_keys=True))

    # --- intake --------------------------------------------------------------
    async def daemon(self) -> None:
        """Poll forever; transient API errors pause the poll, never kill it."""
        while True:
            try:
                await self._poll_once()
                self._consecutive_failures = 0
                self._last_error_type = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep polling through hiccups
                self._consecutive_failures += 1
                self._last_error_type = type(exc).__name__
                detail = redact(str(exc))[:300] or "no exception message"
                log.warning(
                    "telegram poll failed (%s, consecutive=%d): %s",
                    self._last_error_type,
                    self._consecutive_failures,
                    detail,
                )
                await asyncio.sleep(5.0)
            await asyncio.sleep(self._poll_interval)

    async def _poll_once(self) -> None:
        updates = await self.adapter._call("getUpdates", {"offset": self._offset, "timeout": 30})
        # getUpdates returns a list of update objects
        update_list: list[dict[str, Any]] = updates if isinstance(updates, list) else []
        for update in update_list:
            self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
            self._persist_offset()
            try:
                await self._handle_update(update)
            except Exception as exc:  # noqa: BLE001 - one bad update must not drop the batch
                log.warning("telegram update dropped: %s", redact(str(exc))[:300])

    async def _handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        text = str(message.get("text") or message.get("caption") or "").strip()
        if not chat or not text:
            return
        chat_id = str(chat.get("id", ""))
        if self.allowed_chats is not None and chat_id not in self.allowed_chats:
            log.info("ignoring chat %s (not on the allowlist)", chat_id)
            return
        context_key = self._context_key(chat, message.get("message_thread_id"))
        update_id = update.get("update_id")
        dedup_key = f"telegram:update:{update_id}" if update_id is not None else ""
        if text.strip().lower().split()[0] in TELEGRAM_COMMANDS:
            try:
                await self._welcome(context_key)
            except Exception as exc:  # noqa: BLE001 - a stuck welcome must not kill the poll
                log.warning("telegram welcome failed: %s", redact(str(exc))[:300])
            return
        event = self.sensorium.normalize(
            source="telegram",
            channel="telegram",
            context_key=context_key,
            salience=0.95,
            payload={"text": text, "chat_id": chat_id, "message_id": message.get("message_id"), "update_id": update_id},
            dedup_key=dedup_key,
        )
        self.sensorium.emit(event)
        log.info("telegram inbound from %s: %s", chat_id, redact(text)[:80])

    async def _welcome(self, context_key: str) -> None:
        await self.adapter.send(OutboundPayload(text=WELCOME_TEXT, context_key=context_key))

    @staticmethod
    def _context_key(chat: dict[str, Any], thread: Any = None) -> str:
        scope = _CHAT_SCOPES.get(str(chat.get("type", "private")), "user")
        key = f"telegram:{scope}:{chat['id']}"
        if thread is not None:
            key += f":topic:{thread}"
        return key
