from __future__ import annotations

import asyncio
import concurrent.futures
import io

import pytest

from vigil.common.config import Config
from vigil.web.runtime import (
    WebRuntime,
    _discord_allowlist,
    _telegram_allowlist,
    _wechat_allowlist,
    _whatsapp_allowlist,
)
from vigil.web.server import DashboardHandler, DashboardServer


def _handler(tmp_path):
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    server = DashboardServer(("127.0.0.1", 0), WebRuntime(cfg))
    handler = object.__new__(DashboardHandler)
    handler.server = server
    handler.requestline = "test"
    handler.request_version = "HTTP/1.1"
    handler.client_address = ("127.0.0.1", 0)
    handler.command = "GET"
    handler.rfile = io.BytesIO()
    handler.wfile = io.BytesIO()
    return handler, server


def test_empty_channel_allowlists_fail_closed():
    cfg = Config()
    assert _telegram_allowlist(cfg) == set()
    assert _whatsapp_allowlist(cfg) == set()
    assert _discord_allowlist(cfg) == set()
    assert _wechat_allowlist(cfg) == set()


def test_webhook_receipt_is_persisted_only_after_success(tmp_path):
    handler, server = _handler(tmp_path)
    try:
        assert handler._begin_webhook_event("whatsapp", "event-1") is True
        assert not server._webhook_seen_path.exists()
        handler._abandon_webhook_event("whatsapp", "event-1")
        assert handler._begin_webhook_event("whatsapp", "event-1") is True
        assert handler._complete_webhook_event("whatsapp", "event-1") is True
        assert server._webhook_seen_path.read_text(encoding="utf-8") == "whatsapp:event-1\n"
        assert handler._begin_webhook_event("whatsapp", "event-1") is False
    finally:
        server.server_close()


def test_webhook_timeout_releases_inflight_delivery(tmp_path):
    handler, server = _handler(tmp_path)
    try:

        async def slow_handler():
            await asyncio.sleep(1)

        class FakeFuture:
            def __init__(self):
                self.cancelled = False

            def result(self, timeout=None):
                raise concurrent.futures.TimeoutError()

            def cancel(self):
                self.cancelled = True
                return True

        class FakeLoop:
            def is_closed(self):
                return False

        future = FakeFuture()
        submitted = []
        def submit(coro, loop):
            submitted.append(loop)
            return future

        with pytest.MonkeyPatch.context() as patch_context:
            patch_context.setattr(asyncio, "run_coroutine_threadsafe", submit)
            server.runtime._loop = FakeLoop()
            handler._run_async_webhook(slow_handler())

        assert submitted == [server.runtime._loop]
        assert future.cancelled is True
    finally:
        server.server_close()
