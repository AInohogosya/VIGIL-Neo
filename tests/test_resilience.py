"""Resilience: sessions must survive errors and try again instead of dying
(one bad tick, update, chunk, or sleep cycle never ends the run)."""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from vigil.cli import _ChatBridge
from vigil.common.config import Config
from vigil.common.loom import Creed, Loom
from vigil.common.memorydb import MemoryStore
from vigil.common.schema import Thought
from vigil.core.bazaar import Bazaar, Focus
from vigil.core.core import VigilCore
from vigil.core.cortex import Cortex
from vigil.core.metronome import Metronome
from vigil.core.vitals import Vitals
from vigil.executor.executor import AutoGate, Executor
from vigil.gateway.adapters import Adapter, OutboundPayload
from vigil.gateway.adapters.telegram import TelegramAdapter
from vigil.gateway.gateway import Gateway
from vigil.gateway.telegram_bot import TelegramBot
from vigil.gateway.threshold import Letter, Threshold
from vigil.providers.registry import ProviderRegistry
from vigil.sensorium.sensorium import Sensorium


def _core(demesne, *, llm_cortex: Cortex | None = None, sleep_runner=None):
    memory = MemoryStore(demesne / "memory" / "memory.db")
    sensorium = Sensorium()
    loom = Loom(demesne)
    creed = Creed(demesne)
    metro = Metronome(interval_min=0.0, interval_max=0.0)
    executor = Executor(workspace=demesne, memory=memory, gate=AutoGate(critical_channel=None))
    return VigilCore(
        demesne_root=demesne,
        memory=memory,
        sensorium=sensorium,
        loom=loom,
        creed=creed,
        metronome=metro,
        vitals=Vitals(),
        bazaar=Bazaar(),
        cortex=llm_cortex,
        executor=executor,
        sleep_runner=sleep_runner,
    )


class TestCortexParseRetry:
    PROMPT = {
        "creed": "c",
        "instincts": "i",
        "vitals": {},
        "focus": {},
        "loom_window": [],
        "memories": [],
        "grudges": [],
        "act_schemas": ["read"],
        "style_guidance": "terse",
    }

    def test_garbled_then_valid_recovers(self):
        calls = {"n": 0}

        async def llm(_prompt, _purpose):
            calls["n"] += 1
            if calls["n"] == 1:
                return "I feel like having a conversation."
            return json.dumps(
                {"thought": "t", "reasoning": "r", "acts": [{"type": "read", "reason": "verify", "params": {"path": "x"}}]}
            )

        out = asyncio.run(Cortex(llm=llm, parse_retries=1).think(self.PROMPT))
        assert isinstance(out, Thought)
        assert calls["n"] == 2

    def test_garbled_twice_degrades_to_murmur(self):
        calls = {"n": 0}

        async def llm(_prompt, _purpose):
            calls["n"] += 1
            return "still not json at all"

        out = asyncio.run(Cortex(llm=llm, parse_retries=1).think(self.PROMPT))
        assert isinstance(out, str)
        assert calls["n"] == 2

    def test_parse_retries_disabled_single_call(self):
        calls = {"n": 0}

        async def llm(_prompt, _purpose):
            calls["n"] += 1
            return "not json at all"

        out = asyncio.run(Cortex(llm=llm, parse_retries=0).think(self.PROMPT))
        assert isinstance(out, str)
        assert calls["n"] == 1


class TestMetronomeResilience:
    def test_resilient_ticks_survive_handler_failure(self):
        state = {"ticks": 0}

        async def handler(_tick):
            state["ticks"] += 1
            if state["ticks"] == 1:
                raise RuntimeError("tick handler exploded")
            return None

        async def scenario():
            metro = Metronome(interval_min=0.0, interval_max=0.0)
            await metro.run(handler, stop_when=lambda: state["ticks"] >= 3, resilient=True)

        asyncio.run(scenario())
        assert state["ticks"] == 3

    def test_default_mode_propagates_failure(self):
        async def handler(_tick):
            raise RuntimeError("boom")

        async def scenario():
            metro = Metronome(interval_min=0.0, interval_max=0.0)
            with pytest.raises(RuntimeError):
                await metro.run(handler)

        asyncio.run(scenario())


class TestSleepCycleSurvivesFailure:
    def test_broken_sleep_cycle_does_not_kill_session(self, demesne):
        class BrokenSleepRunner:
            async def run_cycle(self, core):
                raise RuntimeError("bed is on fire")

        async def scenario():
            core = _core(demesne, sleep_runner=BrokenSleepRunner())
            await core.start()
            core.vitals.fatigue = 0.99
            core.vitals.last_sleep_at = core.clock.monotonic() - 86400 * 60
            core.loom.append("event", "pad", context_key="cli:local:session_default")
            core._request_sleep("pressure test")
            task = core._sleep_task
            assert task is not None
            await task
            assert core._sleep_task is None
            assert core.vitals.fatigue == 0.99
            await core.stop()

        asyncio.run(scenario())


class TestFailingActKeepsTheRest:
    def test_failing_act_does_not_drop_later_acts(self, demesne):
        received: list[str] = []

        async def speak_sink(params):
            received.append(str(params.get("text", "")))
            return "ok"

        async def llm(_prompt, _purpose):
            return json.dumps(
                {
                    "thought": "t",
                    "reasoning": "r",
                    "acts": [
                        {"type": "read", "reason": "inspect", "params": {"path": "x"}},
                        {
                            "type": "speak",
                            "reason": "reply",
                            "params": {"text": "still here", "context_key": "cui:local:session_default"},
                        },
                    ],
                }
            )

        class ExplodingExecutor(Executor):
            async def execute(self, act):
                if act.type == "read":
                    raise RuntimeError("disk on fire")
                return await super().execute(act)

        core = _core(demesne, llm_cortex=Cortex(llm=llm))
        core.executor = ExplodingExecutor(
            workspace=demesne, memory=core.memory, gate=AutoGate(critical_channel=None)
        )
        core.executor._speak_sink = speak_sink
        focus = Focus(
            focus_id="f1", title="survive", salience=0.6, drive_alignment=0.5, urgency=0.4,
            cost=0.1, source="user",
        )
        asyncio.run(core._run_thought(focus))
        acts = [e for e in core.loom.read_all() if e["kind"] == "act"]
        assert any("failure:" in e.get("content", "") for e in acts)
        assert received == ["still here"]


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://example.invalid/v1/chat/completions")
    return httpx.HTTPStatusError(
        "http failure", request=request, response=httpx.Response(status, request=request)
    )


class _FlakyClient:
    def __init__(self, *, post_failures: int = 2, post_status: int = 503, get_failures: int = 0):
        self.post_failures = post_failures
        self.post_status = post_status
        self.get_failures = get_failures
        self.posts = 0
        self.gets = 0

    async def post(self, url, *args, **kwargs):
        self.posts += 1
        if self.posts <= self.post_failures:
            raise _http_error(self.post_status)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "done"}}]},
            request=httpx.Request("POST", url),
        )

    async def get(self, url, *args, **kwargs):
        self.gets += 1
        if self.gets <= self.get_failures:
            raise _http_error(503)
        return httpx.Response(
            200, json={"data": [{"id": "gpt-4o"}]}, request=httpx.Request("GET", url)
        )

    async def aclose(self):
        pass


class _FakeSecrets:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str) -> None:
        pass

    def is_fallback(self) -> bool:
        return False


def _registry(demesne, client) -> ProviderRegistry:
    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
    reg.bind(purpose="cortex", provider="nim", model_id="gpt-4o", consent_channel="cli")
    return reg


class TestProviderRetry:
    def test_complete_retries_transient_5xx(self, demesne, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        client = _FlakyClient(post_failures=2)
        reg = _registry(demesne, client)
        out = asyncio.run(reg.complete("cortex", "hi"))
        assert out == "done"
        assert client.posts == 3

    def test_complete_fails_fast_on_client_error(self, demesne, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        client = _FlakyClient(post_failures=99, post_status=400)
        reg = _registry(demesne, client)
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(reg.complete("cortex", "hi"))
        assert client.posts == 1

    def test_complete_raises_after_attempts_exhausted(self, demesne, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        client = _FlakyClient(post_failures=99)
        reg = _registry(demesne, client)
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(reg.complete("cortex", "hi"))
        assert client.posts == 4

    def test_complete_stops_after_two_consecutive_timeouts(self, demesne, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        class TimeoutClient(_FlakyClient):
            async def post(self, url, *args, **kwargs):
                self.posts += 1
                raise httpx.ReadTimeout("provider did not respond")

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        client = TimeoutClient()
        reg = _registry(demesne, client)
        with pytest.raises(httpx.ReadTimeout):
            asyncio.run(reg.complete("cortex", "hi"))
        assert client.posts == 2

    def test_fetch_models_retries_transient_failure(self, demesne, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        client = _FlakyClient(get_failures=2)
        reg = _registry(demesne, client)
        models = asyncio.run(reg.fetch_models("openai"))
        assert any(m.model_id == "gpt-4o" for m in models)
        assert client.gets == 3


class TestGatewayChunkRetry:
    class FlakyAdapter(Adapter):
        channel = "cui"

        def __init__(self, fail_first: int = 2):
            super().__init__()
            self.fail_first = fail_first
            self.calls = 0

        async def send(self, payload: OutboundPayload) -> dict[str, Any]:
            return {}

        async def send_chunk(self, chunk, *, context_key, silent=False, group=None):
            self.calls += 1
            if self.calls <= self.fail_first:
                raise RuntimeError("channel cut")
            return {"ok": True}

        async def get_profile(self, external_id: str) -> dict[str, Any]:
            return {}

    def _gateway(self, demesne, memory, adapter) -> Gateway:
        threshold = Threshold(memory=memory, clock=_FakeClock("2026-08-09T12:00:00Z"))
        gateway = Gateway(sensorium=object(), memory=memory, threshold=threshold)
        gateway.register_adapter(adapter)
        return gateway

    def test_chunk_delivery_retries_then_succeeds(self, demesne, memory, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        adapter = self.FlakyAdapter(fail_first=2)
        gateway = self._gateway(demesne, memory, adapter)
        letter = Letter(
            letter_id="l1", context_key="cui:local:session_default",
            subject="s", body="hello there", pressure=["gift"],
        )
        memory.create_letter(letter.letter_id, letter.context_key, letter.subject, letter.body, letter.pressure)
        result = asyncio.run(gateway.deliver(letter))
        assert adapter.calls == 3
        assert result["parts"] >= 1
        row = memory.letter_by_id("l1")
        assert row is not None
        assert row["attempts"] == 2

    def test_chunk_delivery_raises_after_exhaustion(self, demesne, memory, monkeypatch):
        async def _no_sleep(*_a, **_k):
            return None

        monkeypatch.setattr(asyncio, "sleep", _no_sleep)
        adapter = self.FlakyAdapter(fail_first=99)
        gateway = self._gateway(demesne, memory, adapter)
        letter = Letter(
            letter_id="l2", context_key="cui:local:session_default",
            subject="s", body="hello there", pressure=["gift"],
        )
        memory.create_letter(letter.letter_id, letter.context_key, letter.subject, letter.body, letter.pressure)
        with pytest.raises(RuntimeError):
            asyncio.run(gateway.deliver(letter))
        assert adapter.calls == 10


class TestTelegramUpdateIsolation:
    def test_bad_update_does_not_drop_the_batch(self):
        sensorium = Sensorium()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {"update_id": 1, "message": {"message_id": 1, "chat": {"id": 123, "type": "private"}, "text": "first"}},
                        {"update_id": 2, "message": {"message_id": 2, "chat": {"id": 123, "type": "private"}, "text": "second"}},
                    ],
                },
            )

        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://api.telegram.org/bottest-token",
        )
        bot = TelegramBot(TelegramAdapter(token="test-token", client=client), sensorium)
        real = bot.sensorium.normalize
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("context key exploded")
            return real(*args, **kwargs)

        bot.sensorium.normalize = flaky
        asyncio.run(bot._poll_once())
        assert calls["n"] == 2
        assert sensorium.pending_count() == 1
        assert bot._offset == 3


class TestMemoryDecayNoClobber:
    def test_decay_does_not_wipe_salience(self, memory):
        hot = memory.add_node("concept", "hot", "a", salience=0.9)
        cold = memory.add_node("concept", "cold", "b", salience=0.05)
        memory.decay_salience(0.02)
        assert memory.get_node(hot)["salience"] == pytest.approx(0.9 * math.exp(-0.02), abs=0.0001)
        assert memory.get_node(hot)["salience"] > 0.5
        assert memory.get_node(cold)["salience"] >= 0.01

    def test_decay_floor_never_drops_below_minimum(self, memory):
        node = memory.add_node("concept", "faint", "c", salience=0.02)
        memory.decay_salience(0.5)
        assert memory.get_node(node)["salience"] >= 0.01


class TestLoomDreamsTolerance:
    def test_read_dreams_skips_corrupt_line(self, demesne):
        loom = Loom(demesne)
        loom.append_dream("recombination", "a dream")
        with open(loom.dreams_path, "a", encoding="utf-8") as fh:
            fh.write("{corrupt json\n")
        dreams = loom.read_dreams()
        assert len(dreams) == 1


class TestChatBridgeSurvival:
    def _crash_runtime(self):
        class FakeCore:
            def __init__(self) -> None:
                self.state = SimpleNamespace(tick_count=7)
                self.loom = SimpleNamespace(size=lambda: 0, window=lambda n: [])
                self.vitals = SimpleNamespace(snapshot=lambda: {})
                self.sensorium = SimpleNamespace(
                    normalize=lambda **kw: None, emit=lambda event: None
                )

            async def run(self):
                raise RuntimeError("core loop exploded")

            async def stop(self):
                pass

        class FakeRegistry:
            def purpose_model(self, purpose: str) -> tuple[str, str]:
                return ("openai", "gpt-4o")

            def purposes(self) -> dict[str, str]:
                return {"cortex": "openai:gpt-4o"}

        class FakeStore:
            def get(self, key: str) -> str:
                return "sk-test"

        return SimpleNamespace(
            core=FakeCore(), registry=FakeRegistry(), store=FakeStore(), root=Path("/tmp")
        )

    def test_start_loop_survives_core_crash(self):
        bridge = _ChatBridge(Config())
        bridge.attach(self._crash_runtime())
        asyncio.run(bridge.start_loop())
        assert bridge._running is False
        lines = bridge.pending_lines()
        assert any(line["kind"] == "system" and "hit an error" in line["text"] for line in lines)

    def test_deliver_speak_clears_busy_on_failure(self):
        bridge = _ChatBridge(Config())
        bridge.attach(self._crash_runtime())

        def boom(_kind, _text):
            raise RuntimeError("ui sink exploded")

        bridge.emit_message = boom
        bridge._busy = True
        with pytest.raises(RuntimeError):
            asyncio.run(
                bridge.deliver_speak(
                    {"context_key": "cui:local:session_default", "text": "hi"}
                )
            )
        assert bridge._busy is False


class _FakeClock:
    def __init__(self, iso: str) -> None:
        self._iso = iso

    def iso(self) -> str:
        return self._iso

    def now(self) -> str:
        return self._iso

    def utc(self):
        from datetime import datetime

        return datetime.fromisoformat(self._iso.replace("Z", "+00:00"))

    def monotonic(self) -> float:
        return 0.0
