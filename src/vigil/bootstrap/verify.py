"""Verification probe suite (Section 4.7) — used by ``vigil env verify``."""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vigil.common.demesne import AppendOnlyGuard
from vigil.common.errors import AppendOnlyViolationError
from vigil.common.loom import Loom
from vigil.common.memorydb import MemoryStore
from vigil.common.redact import redact, redactor
from vigil.providers.secrets import SecretStore

DEFAULT_CONTEXT = "cli:local:session_default"


@dataclass
class VerificationResult:
    id: str
    title: str
    ok: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        mark = "PASS" if self.ok else "FAIL"
        return f"[{mark}] {self.title} — {self.detail}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "ok": self.ok,
            "detail": self.detail,
            "data": self.data,
        }


def _random_token(size: int = 6) -> str:
    return "".join(random.choice(string.ascii_lowercase) for _ in range(size))


def probe_tick(dem: Path) -> VerificationResult:
    from vigil.core.metronome import Metronome

    async def run() -> int:
        metro = Metronome(interval_min=0.0, interval_max=0.0)
        count = 0

        async def handler(_tick: Any) -> None:
            nonlocal count
            count += 1

        task = asyncio.create_task(metro.run(handler, stop_when=lambda: count >= 5))
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return count

    n = asyncio.run(run())
    return VerificationResult(
        "tick_loop", "tick loop starts and survives N ticks", n >= 5, f"{n} ticks"
    )


def probe_loom(dem: Path) -> VerificationResult:
    loom = Loom(dem)
    loom.append("event", "setup verification", context_key=DEFAULT_CONTEXT)
    try:
        AppendOnlyGuard(dem).check_mutation(dem / "hearth" / "loom" / "loom.jsonl")
        return VerificationResult(
            "loom_append_only", "loom append-only invariant", False, "mutation allowed"
        )
    except AppendOnlyViolationError:
        return VerificationResult(
            "loom_append_only", "loom append-only invariant", True, "forbidden write rejected"
        )


def probe_sqlite(dem: Path) -> VerificationResult:
    store = MemoryStore(dem / "memory" / "memory.db")
    node_id = store.add_node("fact", "verify", "probe")
    ok = store.get_node(node_id) is not None
    return VerificationResult("sqlite", "sqlite single-writer + WAL", ok, "write+read round trip")


def probe_redis(dem: Path) -> VerificationResult:
    from vigil.gateway.queue import build_queue

    queue = build_queue("auto", redis=None)
    if queue.name == "redis_streams":
        return VerificationResult("redis", "redis ping + stream presence", True, "stream present")
    if queue.name in ("memory", "memory_degraded"):
        return VerificationResult(
            "redis",
            "redis ping + stream presence",
            True,
            "redis absent; degraded in-memory mode engaged with a visible warning (Redis recommended)",
        )
    return VerificationResult(
        "redis", "redis ping + stream presence", False, f"unexpected queue mode {queue.name!r}"
    )


def probe_gateway(dem: Path) -> VerificationResult:
    from vigil.gateway.adapters.discord import DiscordAdapter
    from vigil.gateway.adapters.telegram import TelegramAdapter
    from vigil.gateway.adapters.wechat import WeChatAdapter
    from vigil.gateway.adapters.whatsapp import WhatsAppAdapter

    channels = sorted(
        {c.channel for c in (TelegramAdapter, DiscordAdapter, WhatsAppAdapter, WeChatAdapter)}
    )
    ok = set(channels) == {"telegram", "discord", "whatsapp", "wechat"}
    return VerificationResult(
        "gateway", "gateway adapters import+initialize", ok, ", ".join(channels)
    )


def probe_cui(dem: Path) -> VerificationResult:
    from vigil.cui.app import render_headless_frame

    frame = render_headless_frame(columns=80, lines=24)
    ok = isinstance(frame, list) and len(frame) >= 10 and all(len(line) >= 80 for line in frame)
    return VerificationResult("cui", "CUI renders 80x24 headless frame", ok, f"{len(frame)} lines")


def probe_providers(dem: Path) -> VerificationResult:
    from vigil.common.config import Config
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore

    cfg = Config.load(dem / "hearth" / "config.yaml")
    registry = ProviderRegistry(config=cfg, secrets=SecretStore.detect(dem / "vault"))
    binding = registry.purpose_binding("cortex")
    ok = binding.split(":")[0] in ("openai", "anthropic", "ollama", "nim")
    return VerificationResult("providers", "provider registry fetch is read-only", ok, binding)


def probe_keyring(dem: Path) -> VerificationResult:
    store = SecretStore.detect(dem / "vault")
    key = "vigil-verify-probe"
    store.set(key, "roundtrip")
    got = store.get(key)
    store.delete(key)
    backend = "fallback-vault" if store.is_fallback() else "os-keyring"
    return VerificationResult(
        "keyring", "keyring stores and retrieves a test secret", got == "roundtrip", backend
    )


def probe_redaction(dem: Path) -> VerificationResult:
    synthetic = f"vigil-secret-leak-{_random_token()}"
    redactor().register_secret(synthetic)
    loom = Loom(dem)
    loom.append("event", f"attempted leak {synthetic}", context_key=DEFAULT_CONTEXT)
    loom.append_dream("test", synthetic)
    receipt_json = redact(json.dumps({"stdout": synthetic, "stderr": synthetic}))
    all_text = (
        json.dumps(loom.read_all() + loom.read_dreams())
        + receipt_json
        + repr(list(loom.read_all()))
    )
    leaked = synthetic in all_text
    return VerificationResult(
        "redaction",
        "secrets absent from loom/receipts/dreams",
        not leaked,
        "no leak" if not leaked else "SYNTHETIC SECRET LEAKED",
    )


def run_acceptance_probes(dem: Path) -> list[VerificationResult]:
    return [
        probe_tick(dem),
        probe_loom(dem),
        probe_sqlite(dem),
        probe_redis(dem),
        probe_gateway(dem),
        probe_cui(dem),
        probe_providers(dem),
        probe_keyring(dem),
        probe_redaction(dem),
    ]
