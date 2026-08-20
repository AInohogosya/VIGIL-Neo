"""Telegram long-poll intake tests (Section 17)."""

from __future__ import annotations

import asyncio

import httpx

from vigil.gateway.adapters.telegram import TelegramAdapter
from vigil.gateway.telegram_bot import WELCOME_TEXT, TelegramBot
from vigil.sensorium.sensorium import Sensorium


def _bot(sensorium: Sensorium, handler, **kwargs) -> TelegramBot:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://api.telegram.org/bottest-token",
    )
    adapter = TelegramAdapter(token="test-token", client=client)
    return TelegramBot(adapter, sensorium, **kwargs)


def _update(update_id: int, chat_id: int, text: str, *, chat_type: str = "private", thread: int | None = None):
    message: dict = {"message_id": 1, "chat": {"id": chat_id, "type": chat_type}, "text": text}
    if thread is not None:
        message["message_thread_id"] = thread
    return {"update_id": update_id, "message": message}


class TestIntake:
    def test_message_becomes_sensor_event(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True, "result": [_update(1, 123, "hello vigil")]})

        bot = _bot(sensorium, handler)
        asyncio.run(bot._poll_once())
        assert sensorium.pending_count() == 1
        event = asyncio.run(sensorium.drain_once())[0]
        assert event.source == "telegram"
        assert event.context_key == "telegram:user:123"
        assert event.payload["text"] == "hello vigil"
        assert event.salience > 0.9

    def test_duplicate_update_is_emitted_once(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True, "result": []})

        bot = _bot(sensorium, handler)
        update = _update(1, 123, "hello vigil")
        asyncio.run(bot._handle_update(update))
        asyncio.run(bot._handle_update(update))

        assert sensorium.pending_count() == 1
        event = asyncio.run(sensorium.drain_once())[0]
        assert event.payload["update_id"] == 1
        assert event.dedup_key == "telegram:update:1"

    def test_supergroup_topic_key(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [_update(1, 456, "topic msg", chat_type="supergroup", thread=77)],
                },
            )

        bot = _bot(sensorium, handler)
        asyncio.run(bot._poll_once())
        event = asyncio.run(sensorium.drain_once())[0]
        assert event.context_key == "telegram:group:456:topic:77"

    def test_allowlist_ignores_unknown_chat(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, json={"ok": True, "result": [_update(1, 999, "ignored")]}
            )

        bot = _bot(sensorium, handler, allowed_chats={"123"})
        asyncio.run(bot._poll_once())
        assert sensorium.pending_count() == 0

    def test_start_command_sends_welcome(self):
        sensorium = Sensorium()
        sent: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/getUpdates"):
                return httpx.Response(
                    200, json={"ok": True, "result": [_update(1, 123, "/start")]}
                )
            sent.append(request.content.decode())
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {"message_id": 1, "chat": {"id": 123}},
                },
            )

        bot = _bot(sensorium, handler)
        asyncio.run(bot._poll_once())
        assert sensorium.pending_count() == 0
        assert sent and WELCOME_TEXT in sent[0]

    def test_offset_advances(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [_update(5, 123, "a"), _update(6, 123, "b")],
                },
            )

        bot = _bot(sensorium, handler)
        asyncio.run(bot._poll_once())
        assert bot._offset == 7
