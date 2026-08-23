"""Tests for the Discord interaction webhook: routing, signatures, isolation."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vigil.common.config import Config
from vigil.providers.secrets import SecretStore
from vigil.web import runtime as web_runtime
from vigil.web.runtime import WebRuntime
from vigil.web.server import DashboardServer


def _cfg_for(demesne: Path) -> Config:
    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.path = demesne / "hearth" / "config.yaml"
    return cfg


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def discord_runtime(demesne):
    store = SecretStore(backend=None, fallback_dir=demesne / "vault")
    private_key = Ed25519PrivateKey.generate()
    public_hex = private_key.public_key().public_bytes_raw().hex()
    store.set("discord:public_key", public_hex)
    rt = WebRuntime(_cfg_for(demesne), secrets=store)
    rt._discord_allowed = {"111222333444555666"}
    yield rt, private_key


@pytest.fixture
def core_loop(discord_runtime):
    """A running event loop on the runtime, as ``start()`` would provide."""
    rt, _ = discord_runtime
    loop = asyncio.new_event_loop()

    def run_loop():
        asyncio.set_event_loop(loop)
        loop.run_forever()

    thread = threading.Thread(target=run_loop, name="test-core-loop", daemon=True)
    thread.start()
    rt._loop = loop
    yield
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=2.0)
    loop.close()
    rt._loop = None


def _serve(rt, *, webhook_only: bool):
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt, auth_token="", webhook_only=webhook_only)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    thread.start()
    url = f"http://127.0.0.1:{port}"
    return server, url


@pytest.fixture
def dashboard(discord_runtime):
    rt, _ = discord_runtime
    server, url = _serve(rt, webhook_only=False)
    yield url
    server.shutdown()
    server.server_close()


@pytest.fixture
def receiver(discord_runtime):
    rt, _ = discord_runtime
    server, url = _serve(rt, webhook_only=True)
    yield url
    server.shutdown()
    server.server_close()


def _signed_headers(private_key: Ed25519PrivateKey, payload: dict) -> tuple[dict, bytes]:
    timestamp = "1700000000"
    raw = json.dumps(payload).encode()
    signature = private_key.sign(timestamp.encode() + raw).hex()
    headers = {
        "Content-Type": "application/json",
        "X-Signature-Ed25519": signature,
        "X-Signature-Timestamp": timestamp,
    }
    return headers, raw


class TestDiscordWebhookRouting:
    def test_get_verification_endpoint_answers_post_only_notice(self, dashboard):
        r = httpx.get(f"{dashboard}/webhook/discord")
        assert r.status_code == 200
        assert r.json() == {"status": "discord uses POST only"}

    def test_signed_ping_handshake_succeeds(self, dashboard, core_loop, discord_runtime):
        _, private_key = discord_runtime
        headers, raw = _signed_headers(private_key, {"type": 1})
        r = httpx.post(f"{dashboard}/webhook/discord", content=raw, headers=headers)
        assert r.status_code == 200
        assert r.json() == {"type": 1}

    def test_unsigned_or_forged_signature_is_rejected(self, dashboard, core_loop, discord_runtime):
        _, private_key = discord_runtime
        headers, raw = _signed_headers(private_key, {"type": 1})
        r = httpx.post(f"{dashboard}/webhook/discord", content=raw)
        assert r.status_code == 401
        forged = dict(headers, **{"X-Signature-Ed25519": "00" * 64})
        r = httpx.post(f"{dashboard}/webhook/discord", content=raw, headers=forged)
        assert r.status_code == 401

    def test_signed_message_without_gateway_fails_closed_and_releases_receipt(
        self, dashboard, core_loop, discord_runtime, demesne
    ):
        web_runtime.set_gateway(None)
        rt, private_key = discord_runtime
        payload = {
            "type": 0,
            "id": "event-9",
            "channel_id": "111222333444555666",
            "content": "status report",
            "author": {"id": "987654321"},
        }
        headers, raw = _signed_headers(private_key, payload)
        r = httpx.post(f"{dashboard}/webhook/discord", content=raw, headers=headers)
        assert r.status_code == 503
        seen_path = demesne / "hearth" / "loom" / "webhook_seen.txt"
        if seen_path.exists():
            assert "discord:event-9" not in seen_path.read_text(encoding="utf-8")

    def test_message_from_unlisted_channel_is_ignored(self, dashboard, core_loop, discord_runtime):
        web_runtime.set_gateway(None)
        _, private_key = discord_runtime
        payload = {
            "type": 0,
            "id": "event-10",
            "channel_id": "000000000000000000",
            "content": "intrude",
            "author": {"id": "987654321"},
        }
        headers, raw = _signed_headers(private_key, payload)
        r = httpx.post(f"{dashboard}/webhook/discord", content=raw, headers=headers)
        assert r.status_code == 200
        assert r.json() == {"status": "ignored"}


class TestIsolatedReceiver:
    def test_receiver_exposes_discord_webhook(self, receiver, discord_runtime):
        r = httpx.get(f"{receiver}/webhook/discord")
        assert r.status_code == 200
        assert r.json() == {"status": "discord uses POST only"}

    def test_receiver_still_refuses_unknown_paths(self, receiver):
        for path in ("/", "/api/status", "/webhook/telegram"):
            r = httpx.get(f"{receiver}{path}")
            assert r.status_code == 404

    def test_receiver_delivers_signed_ping(self, receiver, core_loop, discord_runtime):
        _, private_key = discord_runtime
        headers, raw = _signed_headers(private_key, {"type": 1})
        r = httpx.post(f"{receiver}/webhook/discord", content=raw, headers=headers)
        assert r.status_code == 200
        assert r.json() == {"type": 1}
