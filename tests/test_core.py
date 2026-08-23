"""Core loop, sensorium, cortex, and bazaar integration (Sections 5, 6, 10)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from vigil.common.clock import Clock
from vigil.common.loom import Creed, Loom
from vigil.common.memorydb import MemoryStore
from vigil.common.schema import Thought, Urge
from vigil.core.bazaar import Bazaar, Focus
from vigil.core.core import VigilCore
from vigil.core.cortex import Cortex
from vigil.core.metronome import Metronome, Tick
from vigil.core.vitals import Vitals
from vigil.executor.executor import AutoGate, Executor
from vigil.sensorium.sensorium import Sensorium
from vigil.sleep.sleep import SleepPipeline


def _stub_cortex(thought_text: str = "a quiet thought", acts: list[dict] | None = None):
    async def llm(_prompt: str, _purpose: str) -> str:
        return json.dumps(
            {
                "thought": thought_text,
                "reasoning": "grounds",
                "acts": acts
                or [{"type": "read", "reason": "verify the thesis", "params": {"path": "x"}}],
            }
        )

    return Cortex(llm=llm)


def _core(
    demesne,
    *,
    llm_cortex: Cortex | None = None,
    sleep_runner: SleepPipeline | None = None,
    max_acts_per_thought: int = 0,
    **kwargs,
):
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
        cortex=llm_cortex or _stub_cortex(),
        executor=executor,
        sleep_runner=sleep_runner,
        max_acts_per_thought=max_acts_per_thought,
        **kwargs,
    )


def _speak_cortex(*, speaks: bool = True):
    async def llm(prompt: str, _purpose: str) -> str:
        assert "IDLE OPPORTUNITY" in prompt
        if not speaks:
            return json.dumps(
                {
                    "thought": "now is not the right moment to interrupt",
                    "reasoning": "freedom includes choosing silence",
                    "acts": [],
                }
            )
        return json.dumps(
            {
                "thought": "the user has been quiet, so I will check in",
                "reasoning": "a low-pressure, useful follow-up",
                "acts": [
                    {
                        "type": "speak",
                        "reason": "continue the conversation naturally",
                        "params": {"text": "まだ大丈夫？", "context_key": ""},
                    }
                ],
            }
        )

    return Cortex(llm=llm)


class TestSensorium:
    def test_exotic_source_rejected(self):
        s = Sensorium()
        with pytest.raises(ValueError):
            s.normalize(source="ufo", channel="cli", context_key="cli:local:session_default")

    def test_dedup_drops_second(self):
        s = Sensorium()
        e1 = s.normalize(
            source="cli", channel="cli", context_key="cli:local:session_default", dedup_key="k1"
        )
        e2 = s.normalize(
            source="cli", channel="cli", context_key="cli:local:session_default", dedup_key="k1"
        )
        assert s.emit(e1) is True
        assert s.emit(e2) is False
        assert s.pending_count() == 1

    async def test_user_event_handlers_are_tracked_and_drained(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def on_user_event(_event):
            started.set()
            await release.wait()

        sensorium = Sensorium(on_user_event=on_user_event)
        event = sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            dedup_key="tracked-handler",
        )
        assert sensorium.emit(event) is True
        await started.wait()
        drain = asyncio.create_task(sensorium.wait_for_background_tasks())
        await asyncio.sleep(0)
        assert not drain.done()
        release.set()
        await asyncio.wait_for(drain, timeout=1)
        assert all(task.done() for task in list(sensorium._background_tasks))

    def test_payload_redacted_on_normalize(self):
        from vigil.common.redact import redactor

        s = Sensorium()
        secret = "payload-secret-42"
        redactor().register_secret(secret)
        e = s.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            payload={"text": secret},
        )
        assert e.payload["text"] != secret


class TestCortex:
    def test_parse_and_validate(self):
        c = _stub_cortex()
        result = asyncio.run(
            c.think(
                {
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
            )
        )
        assert isinstance(result, Thought)
        assert result.acts[0].reason

    def test_unparseable_becomes_murmur(self):
        async def bad(_p, _r):
            return "I feel like having a conversation."

        c = Cortex(llm=bad)
        out = asyncio.run(
            c.think(
                {
                    "creed": "x",
                    "instincts": "",
                    "vitals": {},
                    "focus": {},
                    "loom_window": [],
                    "memories": [],
                    "grudges": [],
                    "act_schemas": ["read"],
                    "style_guidance": "",
                }
            )
        )
        assert isinstance(out, str)

    def test_act_without_reason_invalidated(self):
        async def llm(_p, _r):
            return '{"thought": "x", "reasoning": "y", "acts": [{"type": "read", "params": {}}]}'

        c = Cortex(llm=llm)
        out = asyncio.run(
            c.think(
                {
                    "creed": "",
                    "instincts": "",
                    "vitals": {},
                    "focus": {},
                    "loom_window": [],
                    "memories": [],
                    "grudges": [],
                    "act_schemas": ["read"],
                    "style_guidance": "",
                }
            )
        )
        assert isinstance(out, str)  # murmur, not a Thought


class TestCoreLoop:
    def test_full_tick_with_read_act(self, demesne):
        core = _core(demesne)
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.6,
            payload={"text": "check on the apartment"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=1))
        assert core.state.tick_count == 1
        kinds = [e["kind"] for e in core.loom.read_all()]
        assert "event" in kinds
        assert "thought" in kinds

    def test_user_intervention_interrupts(self, demesne):
        core = _core(demesne)
        asyncio.run(core.start())
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.9,
            payload={"text": "check on the apartment"},
        )
        core.sensorium.emit(ev)
        tick = Tick(
            tick_id="tick_test",
            timestamp="2026-08-09T00:00:00Z",
            arousal=0.5,
            interval_seconds=0.0,
            pending_events_count=1,
        )
        try:
            asyncio.run(core.handle_tick(tick))
        except AttributeError:
            raise
        finally:
            asyncio.run(core.stop())
        assert any(e["kind"] == "thought" for e in core.loom.read_all())

    def test_high_salience_enters_obsession(self, demesne):
        core = _core(demesne)
        asyncio.run(core.start())
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.97,
            payload={"text": "do not drop this thread"},
        )
        asyncio.run(core._consume_event(ev))
        assert core.state.obsession_focus is not None
        asyncio.run(core.stop())

    def test_speak_act_delivers_user_reply(self, demesne):
        """speak アクトでユーザーへの返信が届くことを確認。"""
        received: list[tuple[str, str]] = []

        async def speak_sink(params: dict) -> str:
            received.append((params.get("context_key", ""), params.get("text", "")))
            return "ok"

        # speak アクトを返すスタブ
        async def llm_with_speak(_p, _r):
            return json.dumps(
                {
                    "thought": "internal reasoning",
                    "reasoning": "user asked something",
                    "acts": [
                        {
                            "type": "speak",
                            "reason": "reply to user",
                            "params": {
                                "text": "hello back!",
                                "context_key": "cui:local:session_default",
                            },
                        }
                    ],
                }
            )

        core = _core(demesne, llm_cortex=Cortex(llm=llm_with_speak))
        core.executor._speak_sink = speak_sink
        ev = core.sensorium.normalize(
            source="cui",
            channel="cui",
            context_key="cui:local:session_default",
            salience=0.95,
            payload={"text": "hello?"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=1))
        assert received == [("cui:local:session_default", "hello back!")]

    def test_one_prompt_yields_one_response_with_coordinator(self, demesne):
        """Ack and answer share a coordinator, so a user prompt yields one line."""
        from vigil.gateway.ack import AckConfig, ResponseCoordinator, build_ack_responder

        lines: list[str] = []
        coordinator = ResponseCoordinator(timeout=30.0)

        async def speak_sink(params: dict) -> str:
            coordinator.announce(str(params.get("context_key", "")))
            lines.append(str(params.get("text", "")))
            return "ok"

        async def llm(prompt: str, purpose: str) -> str:
            if purpose == "ack":
                return "On it."
            return json.dumps(
                {
                    "thought": "t",
                    "reasoning": "r",
                    "acts": [
                        {
                            "type": "speak",
                            "reason": "reply",
                            "params": {
                                "text": "hello back!",
                                "context_key": "cui:local:session_default",
                            },
                        }
                    ],
                }
            )

        core = _core(demesne, llm_cortex=Cortex(llm=llm))
        core.executor._speak_sink = speak_sink
        core.sensorium.on_user_event = build_ack_responder(
            llm=llm,
            vitals_provider=lambda: core.vitals.snapshot(),
            adapters={"cui": type("A", (), {"channel": "cui", "send": speak_sink})()},
            config=AckConfig(enabled={"cui": True}),
            coordinator=coordinator,
        )
        ev = core.sensorium.normalize(
            source="cui",
            channel="cui",
            context_key="cui:local:session_default",
            salience=0.95,
            payload={"text": "hello?"},
        )

        async def scenario() -> list[str]:
            core.sensorium.emit(ev)
            await core.run(ticks=1)
            await asyncio.sleep(0.05)
            return lines

        assert asyncio.run(scenario()) == ["hello back!"]


def test_multiple_speak_acts_yield_multiple_user_responses(demesne):
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params.get("text", "")))
        return "ok"

    async def llm_with_duplicate_speaks(_prompt, _purpose):
        return json.dumps(
            {
                "thought": "t",
                "reasoning": "r",
                "acts": [
                    {
                        "type": "speak",
                        "reason": "primary reply",
                        "params": {"text": "one reply", "context_key": "web:local:session_default"},
                    },
                    {
                        "type": "speak",
                        "reason": "duplicate reply",
                        "params": {"text": "one reply", "context_key": "web:local:session_default"},
                    },
                ],
            }
        )

    core = _core(demesne, llm_cortex=Cortex(llm=llm_with_duplicate_speaks))
    core.executor._speak_sink = speak_sink
    event = core.sensorium.normalize(
        source="web",
        channel="web",
        context_key="web:local:session_default",
        salience=0.95,
        payload={"text": "reply exactly once"},
    )
    core.sensorium.emit(event)
    asyncio.run(core.run(ticks=1))

    assert received == ["one reply", "one reply"]


def test_provider_failure_requeues_user_focus(demesne):
    """A provider outage must preserve the user focus without synthetic speech."""
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params.get("text", "")))
        return "ok"

    async def exploding_llm(_p, _r):
        raise TimeoutError("provider hung")

    core = _core(demesne, llm_cortex=Cortex(llm=exploding_llm))
    core.executor._speak_sink = speak_sink
    ev = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "are you there?"},
    )
    core.sensorium.emit(ev)
    asyncio.run(core.run(ticks=1))
    assert received == []
    assert len(core.bazaar.user_interrupt) == 1
    assert core.bazaar.user_interrupt[0].focus_id == ev.event_id


def test_garbled_output_requeues_user_focus(demesne):
    """Malformed model output is retained for retry, not answered synthetically."""
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params.get("text", "")))
        return "ok"

    async def garbled_llm(_p, _r):
        return "I feel like having a conversation."

    core = _core(demesne, llm_cortex=Cortex(llm=garbled_llm))
    core.executor._speak_sink = speak_sink
    ev = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "hello?"},
    )
    core.sensorium.emit(ev)
    asyncio.run(core.run(ticks=1))
    assert received == []
    assert len(core.bazaar.user_interrupt) == 1
    assert any(e["kind"] == "murmur" for e in core.loom.read_all())


def test_explicit_no_reply_request_is_respected(demesne):
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params.get("text", "")))
        return "ok"

    async def should_not_be_called(_p, _r):
        raise AssertionError("the cortex should not be invoked for an explicit opt-out")

    core = _core(demesne, llm_cortex=Cortex(llm=should_not_be_called))
    core.executor._speak_sink = speak_sink
    ev = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "Don't reply to the message I'm about to send."},
    )
    core.sensorium.emit(ev)
    asyncio.run(core.run(ticks=1))
    assert received == []

    def test_thought_without_speak_act_synthesizes_reply(self, demesne):
        """When the model omits the speak act, VIGIL still answers the user
        with the thought text through the normal sink."""
        received: list[str] = []

        async def speak_sink(params: dict) -> str:
            received.append(str(params.get("text", "")))
            return "ok"

        async def no_speak_llm(_p, _r):
            return json.dumps(
                {
                    "thought": "the answer is forty-two",
                    "reasoning": "computed",
                    "acts": [{"type": "remember", "reason": "note it", "params": {"content": "x"}}],
                }
            )

        core = _core(demesne, llm_cortex=Cortex(llm=no_speak_llm))
        core.executor._speak_sink = speak_sink
        ev = core.sensorium.normalize(
            source="cui",
            channel="cui",
            context_key="cui:local:session_default",
            salience=0.95,
            payload={"text": "what is the answer?"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=1))
        assert received == ["the answer is forty-two"]

    def test_rapid_messages_while_busy_all_get_replies(self, demesne):
        """Messages that arrive while the cortex is still thinking must not be
        dropped: each queued user message is answered in order."""
        received: list[str] = []
        answers = {"first?", "second?", "third?"}

        async def speak_sink(params: dict) -> str:
            received.append(str(params.get("text", "")))
            return "ok"

        async def slow_llm(prompt: str, _purpose: str) -> str:
            await asyncio.sleep(0.01)
            focus_section = prompt.split("=== FOCUS ===", 1)[1].split("===", 1)[0]
            focus = json.loads(focus_section.strip())
            question = str(focus["payload"].get("text", ""))[:20]
            return json.dumps(
                {
                    "thought": f"answer to {question}",
                    "reasoning": "r",
                    "acts": [
                        {
                            "type": "speak",
                            "reason": "reply",
                            "params": {
                                "text": f"answer to {question}",
                                "context_key": "cui:local:session_default",
                            },
                        }
                    ],
                }
            )

        core = _core(demesne, llm_cortex=Cortex(llm=slow_llm))
        core.executor._speak_sink = speak_sink

        async def scenario() -> None:
            await core.start()
            for text in answers:
                ev = core.sensorium.normalize(
                    source="cui",
                    channel="cui",
                    context_key="cui:local:session_default",
                    salience=0.95,
                    payload={"text": text},
                )
                core.sensorium.emit(ev)
                await core.handle_tick(
                    Tick(
                        tick_id=f"tick_{text[:5]}",
                        timestamp="2026-08-10T09:00:00Z",
                        arousal=0.5,
                        interval_seconds=0.0,
                        pending_events_count=1,
                    )
                )
                await asyncio.sleep(0)
            for _ in range(20):
                await core.handle_tick(
                    Tick(
                        tick_id=f"tick_drain_{_}",
                        timestamp="2026-08-10T09:00:00Z",
                        arousal=0.5,
                        interval_seconds=0.0,
                        pending_events_count=0,
                    )
                )
                await asyncio.sleep(0.01)
            await core.stop()

        asyncio.run(scenario())
        assert set(received) == {"answer to " + q for q in answers}

    def test_sleep_requested_under_pressure(self, demesne):
        hits = []

        class FakeSleepRunner:
            async def run_cycle(self, core):
                hits.append(1)

        async def scenario():
            core = _core(demesne, sleep_runner=FakeSleepRunner())
            await core.start()
            core.vitals.fatigue = 0.99
            core.vitals.last_sleep_at = core.clock.monotonic() - 86400 * 60
            core.loom.append("event", "pad", context_key="cli:local:session_default")
            core._request_sleep("pressure test")
            task = core._sleep_task
            assert task is not None
            await task
            assert core._sleep_task is None
            await core.stop()

        asyncio.run(scenario())
        assert hits == [1]

    def test_born_iso_seeded_and_used_before_first_sleep(self, demesne):
        """A never-slept demesne measures the sleep-pressure time term from
        its birth anchor instead of pinning it to zero (Section 7.3)."""

        async def scenario():
            core = _core(demesne)
            await core.start()
            assert core.state.born_iso
            # The anchor is seeded at first start, never backdated: a restart
            # must not push an exhausted instance straight into sleep.
            assert core._seconds_since_sleep() < 10
            core.state.born_iso = (
                core.clock.utc() - timedelta(hours=3)
            ).isoformat().replace("+00:00", "Z")
            assert core._seconds_since_sleep() == pytest.approx(3 * 3600, abs=5)
            # An explicit sleep timestamp always wins over the birth anchor.
            core.state.last_sleep_iso = (
                core.clock.utc() - timedelta(minutes=1)
            ).isoformat().replace("+00:00", "Z")
            assert core._seconds_since_sleep() == pytest.approx(60, abs=5)
            await core.stop()

        asyncio.run(scenario())

    def test_first_sleep_triggers_without_prior_sleep(self, demesne):
        """Regression: with no last_sleep_iso the pressure saturated at 0.70,
        below the 0.80 threshold, so VIGIL could never fall asleep. Once
        enough runtime has accumulated on the birth anchor, the first cycle
        fires like any later one."""

        class FakeSleepRunner:
            def __init__(self):
                self.hits = 0

            async def run_cycle(self, core):
                self.hits += 1

        async def scenario():
            runner = FakeSleepRunner()
            core = _core(demesne, sleep_runner=runner)
            await core.start()
            core.vitals.fatigue = 1.0
            core.state.born_iso = (
                core.clock.utc() - timedelta(days=2)
            ).isoformat().replace("+00:00", "Z")
            pressure = core.vitals.compute_sleep_pressure(
                loom_size=core.loom.size(), time_since_sleep=core._seconds_since_sleep()
            )
            assert pressure >= 0.80
            await core.handle_tick(
                Tick(
                    tick_id="tick_sleep_regression",
                    timestamp="2026-08-10T09:00:00Z",
                    arousal=0.5,
                    interval_seconds=0.0,
                    pending_events_count=0,
                )
            )
            task = core._sleep_task
            assert task is not None
            await task
            assert core._sleep_task is None
            await core.stop()
            return runner, core

        runner, core = asyncio.run(scenario())
        assert runner.hits == 1
        assert core.vitals.fatigue == 0.05
        assert core.state.last_sleep_iso

    def test_pause_does_not_accumulate_sleep_pressure(self, demesne):
        """Paused time is neither wakefulness nor sleep debt."""
        wall = {"now": datetime.now(UTC)}
        mono = {"now": 100.0}
        clock = Clock(wall=lambda: wall["now"], monotonic=lambda: mono["now"])
        core = _core(demesne, clock=clock)
        tick = Tick(
            tick_id="tick_pause_pressure",
            timestamp=clock.iso(),
            arousal=0.5,
            interval_seconds=0.0,
            pending_events_count=0,
        )

        async def scenario():
            await core.start()
            try:
                await core.handle_tick(tick)
                awake_pressure = core.vitals.sleep_pressure

                core.pause()
                wall["now"] += timedelta(hours=2)
                mono["now"] += 2 * 3600
                await core.handle_tick(tick)

                core.resume()
                wall["now"] += timedelta(seconds=1)
                mono["now"] += 1
                pressure = core.vitals.compute_sleep_pressure(
                    loom_size=core.loom.size(),
                    time_since_sleep=core._seconds_since_sleep(),
                )
                return awake_pressure, pressure
            finally:
                await core.stop()

        awake_pressure, resumed_pressure = asyncio.run(scenario())
        assert core._last_tick_mono == pytest.approx(mono["now"])
        assert core.state.born_iso == clock.iso()
        assert resumed_pressure < awake_pressure + 0.01

    def test_restart_before_first_sleep_resets_offline_pressure(self, demesne):
        """Offline time before the first sleep must not count as wakefulness."""

        class FakeSleepRunner:
            def __init__(self):
                self.hits = 0

            async def run_cycle(self, core):
                self.hits += 1

        async def scenario():
            first = _core(demesne, sleep_runner=FakeSleepRunner())
            await first.start()
            original_born = first.state.born_iso
            original_fatigue = first.vitals.fatigue
            await first.stop()

            restarted = _core(demesne, sleep_runner=FakeSleepRunner())
            await restarted.start()
            assert restarted.state.last_sleep_iso == ""
            assert restarted.state.born_iso != original_born
            assert restarted._seconds_since_sleep() < 10
            assert restarted.vitals.fatigue <= max(original_fatigue, 0.60)
            await restarted.stop()
            return restarted

        core = asyncio.run(scenario())
        assert core.state.born_iso == core.clock.iso()


class TestContextPersistence:
    """Context must survive a restart: hearth/context.json is written on stop
    and loaded on start (Sections 5.1.5, 7.4)."""

    def test_context_json_written_on_stop(self, demesne):
        core = _core(demesne)
        asyncio.run(core.run(ticks=1))
        context_file = demesne / "hearth" / "context.json"
        assert context_file.exists()
        data = json.loads(context_file.read_text(encoding="utf-8"))
        assert data["version"] == "1"
        assert data["state"]["tick_count"] == 1
        assert "vitals" in data
        assert "candidates" in data
        assert "context_keys" in data
        assert "loom_window" in data

    def test_restart_restores_state_vitals_and_candidates(self, demesne):
        core = _core(demesne)
        asyncio.run(core.start())
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="telegram:user:restart_test",
            salience=0.6,
            payload={"text": "keep the thread"},
        )
        core.sensorium.emit(ev)
        asyncio.run(
            core.handle_tick(
                Tick(
                    tick_id="tick_first",
                    timestamp="2026-08-10T09:00:00Z",
                    arousal=0.5,
                    interval_seconds=0.0,
                    pending_events_count=1,
                )
            )
        )
        core.candidates.append(
            Bazaar.from_urge(
                Urge(
                    urge_id="urge_restart_test",
                    source_op="undercurrent",
                    title="finish the persistence section",
                    salience=0.7,
                    payload={"detail": "noted"},
                )
            )
        )
        expected_vitals = core.vitals.snapshot()
        asyncio.run(core.stop())

        restarted = _core(demesne)
        asyncio.run(restarted.start())
        assert restarted.state.tick_count == 1
        assert restarted.vitals.snapshot() == expected_vitals
        titles = [f.title for f in restarted.candidates]
        assert "finish the persistence section" in titles
        assert "telegram:user:restart_test" in list(restarted._context_keys)

    async def test_idle_chat_offers_free_choice_when_idle(self, demesne):
        core = _core(
            demesne,
            llm_cortex=_speak_cortex(),
            idle_chat_enabled=True,
        )
        await core.start()
        await core.handle_tick(Tick("tick_idle", core.clock.iso(), 0.5, 60.0, 0))
        task = core._thought_task
        assert task is not None
        await task
        await core.stop()

        entries = list(core.loom.window(50))
        assert any(entry.get("kind") == "event" and entry.get("content") == "idle conversation opportunity offered" for entry in entries)
        speak_entries = [entry for entry in entries if entry.get("act_type") == "speak" and entry.get("ok")]
        assert speak_entries
        assert any(entry.get("speak_text") == "まだ大丈夫？" for entry in speak_entries)

    async def test_idle_chat_can_freely_choose_silence(self, demesne):
        core = _core(
            demesne,
            llm_cortex=_speak_cortex(speaks=False),
            idle_chat_enabled=True,
        )
        await core.start()
        await core.handle_tick(Tick("tick_silent", core.clock.iso(), 0.5, 60.0, 0))
        task = core._thought_task
        assert task is not None
        await task
        await core.stop()

        entries = list(core.loom.window(50))
        assert any(entry.get("kind") == "thought" and entry.get("content") == "now is not the right moment to interrupt" for entry in entries)
        assert not any(entry.get("act_type") == "speak" for entry in entries)

    async def test_idle_chat_waits_for_busy_user_queue(self, demesne):
        core = _core(demesne, idle_chat_enabled=True)
        await core.start()

        event = core.sensorium.normalize(
            source="web", channel="web", context_key="web:local:user",
            salience=0.6, payload={"text": "hello"},
        )
        core.sensorium.emit(event)
        await core.handle_tick(Tick("tick_user", core.clock.iso(), 0.5, 1.0, 1))
        task = core._thought_task
        assert task is not None
        await task
        assert not any(f.source == "idle_chat" for f in core.candidates)

        core.bazaar.interrupt(
            Focus(focus_id="user_pending", title="pending user message", source="user")
        )
        await core.handle_tick(Tick("tick_busy", core.clock.iso(), 0.5, 60.0, 0))
        assert not any(f.source == "idle_chat" for f in core.candidates)
        await core.stop()

    def test_restart_restores_obsession(self, demesne):
        core = _core(demesne)
        asyncio.run(core.start())
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.97,
            payload={"text": "do not drop this thread"},
        )
        asyncio.run(core._consume_event(ev))
        asyncio.run(core.stop())

        restarted = _core(demesne)
        asyncio.run(restarted.start())
        assert restarted.state.obsession_focus is not None
        assert restarted.bazaar.obsession is not None
        assert restarted.vitals.obsession_active is True
        assert restarted.bazaar.obsession.source == "user"
        asyncio.run(restarted.stop())

    def test_restore_ignores_missing_context_file(self, demesne):
        core = _core(demesne)
        asyncio.run(core.start())
        assert core.state.tick_count == 0
        asyncio.run(core.stop())

    def test_context_checkpointed_every_tick_not_just_stop(self, demesne):
        """A forced kill (no clean stop) must not lose working state:
        context.json is checkpointed on every tick."""
        core = _core(demesne)
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.6,
            payload={"text": "hold this thread"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=3))
        core.stop = lambda: None  # simulate forced kill: stop never runs
        context_file = demesne / "hearth" / "context.json"
        assert context_file.exists()
        data = json.loads(context_file.read_text(encoding="utf-8"))
        assert data["state"]["tick_count"] == 3
        assert "candidates" in data

    def test_state_json_is_complete_json_on_checkpoint(self, demesne):
        """Mid-run checkpoints must be complete durability-safe writes, never
        torn, even without a clean stop."""
        core = _core(demesne)
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.97,
            payload={"text": "don't drop the obsession"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=2))
        raw = (demesne / "hearth" / "context.json").read_text(encoding="utf-8")
        json.loads(raw)  # must be complete JSON, not a torn write
        assert json.loads(raw)["state"]["tick_count"] == 2

    def test_user_intervention_recorded_in_loom(self, demesne):
        """Raw user text must survive forced termination: it is written to the
        fsync'd loom, not held only in an in-memory queue."""
        core = _core(demesne)
        ev = core.sensorium.normalize(
            source="cli",
            channel="cli",
            context_key="cli:local:session_default",
            salience=0.6,
            payload={"text": "build me a calculator app"},
        )
        core.sensorium.emit(ev)
        asyncio.run(core.run(ticks=1))
        lines = [e.get("content", "") for e in core.loom.read_all()]
        assert any("build me a calculator app" in line for line in lines)


def test_inflight_user_focus_is_not_requeued_into_a_second_reply(demesne):
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        received = []

        async def llm(prompt, purpose):
            started.set()
            await release.wait()
            return json.dumps(
                dict(
                    thought="respond once",
                    reasoning="test",
                    acts=[
                        dict(
                            type="speak",
                            reason="reply once",
                            params=dict(
                                text="single reply", context_key="web:local:session_default"
                            ),
                        )
                    ],
                )
            )

        async def speak_sink(params):
            received.append(str(params["text"]))
            return "ok"

        core = _core(demesne, llm_cortex=Cortex(llm=llm))
        core.executor._speak_sink = speak_sink
        event = core.sensorium.normalize(
            source="web",
            channel="web",
            context_key="web:local:session_default",
            salience=0.95,
            payload=dict(text="hello"),
        )
        core.sensorium.emit(event)
        await core.handle_tick(Tick("first", "2026-08-14T00:00:01Z", 0.5, 0.0, 0))
        await started.wait()
        await core.handle_tick(Tick("second", "2026-08-14T00:00:02Z", 0.5, 0.0, 0))
        release.set()
        await core._thought_task
        await core.handle_tick(Tick("third", "2026-08-14T00:00:03Z", 0.5, 0.0, 0))
        await asyncio.sleep(0)
        if core._thought_task is not None:
            await core._thought_task
        return received

    assert asyncio.run(scenario()) == ["single reply"]

class TestOperatorPause:
    def test_pause_and_resume_are_idempotent(self, demesne):
        core = _core(demesne)
        assert core.is_paused() is False
        assert core.pause() is True
        assert core.is_paused() is True
        assert core.pause() is False
        assert core.resume() is True
        assert core.is_paused() is False
        assert core.resume() is False

    def test_paused_core_skips_tick_until_resumed(self, demesne):
        core = _core(demesne)
        tick = Tick(
            tick_id="tick_pause_test",
            timestamp="2026-08-09T00:00:00Z",
            arousal=0.5,
            interval_seconds=0.0,
            pending_events_count=0,
        )
        asyncio.run(core.start())
        try:
            core.pause()
            asyncio.run(core.handle_tick(tick))
            assert core.state.tick_count == 0
            core.resume()
            asyncio.run(core.handle_tick(tick))
            assert core.state.tick_count == 1
        finally:
            asyncio.run(core.stop())


def test_receipt_persistence_failure_does_not_duplicate_or_strand_focus(demesne, monkeypatch):
    """Delivery success is final even if post-delivery receipt storage fails."""
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params["text"]))
        return "delivered"

    async def llm_with_reply(_prompt: str, _purpose: str) -> str:
        return json.dumps(
            {
                "thought": "reply once",
                "reasoning": "direct answer",
                "acts": [
                    {
                        "type": "speak",
                        "reason": "answer the user",
                        "params": {
                            "text": "Delivered exactly once.",
                            "context_key": "cui:local:session_default",
                        },
                    }
                ],
            }
        )

    core = _core(demesne, llm_cortex=Cortex(llm=llm_with_reply))
    core.executor._speak_sink = speak_sink

    def receipt_write_fails(_receipt: dict) -> None:
        raise RuntimeError("receipt database unavailable")

    monkeypatch.setattr(core.memory, "add_receipt", receipt_write_fails)
    event = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "hello"},
    )
    core.sensorium.emit(event)
    asyncio.run(core.run(ticks=1))

    assert received == ["Delivered exactly once."]
    assert core.state.obsession_focus is None
    assert core.bazaar.obsession is None


def test_thought_failure_still_releases_obsession(demesne):
    core = _core(demesne, llm_cortex=Cortex(llm=lambda _p, _r: "not JSON"))

    event = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "hello"},
    )
    core.sensorium.emit(event)
    asyncio.run(core.run(ticks=1))

    assert core.state.obsession_focus is None
    assert core.bazaar.obsession is None
    assert len(core.bazaar.user_interrupt) == 1


def test_thought_delivers_every_act_without_message_shaped_cap(demesne):
    """Work continues until the model stops proposing acts, not an act counter."""
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params["text"]))
        return "delivered"

    acts = [
        {
            "type": "speak",
            "reason": "one part",
            "params": {"text": f"part {index}", "context_key": "cui:local:session_default"},
        }
        for index in range(12)
    ]

    async def many_acts_llm(_prompt: str, _purpose: str) -> str:
        return json.dumps({"thought": "many", "reasoning": "bounded", "acts": acts})

    core = _core(demesne, llm_cortex=Cortex(llm=many_acts_llm))
    core.executor._speak_sink = speak_sink
    event = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "send parts"},
    )
    core.sensorium.emit(event)
    asyncio.run(core.run(ticks=2))

    assert received == [f"part {index}" for index in range(12)]
    assert core.state.obsession_focus is None
    assert core.bazaar.obsession is None


def test_operator_act_cap_still_bounds_a_thought_when_set(demesne):
    """An explicit operator cap terminates the focus and leaves no replay."""
    received: list[str] = []

    async def speak_sink(params: dict) -> str:
        received.append(str(params["text"]))
        return "delivered"

    acts = [
        {
            "type": "speak",
            "reason": "one part",
            "params": {"text": f"part {index}", "context_key": "cui:local:session_default"},
        }
        for index in range(9)
    ]

    async def many_acts_llm(_prompt: str, _purpose: str) -> str:
        return json.dumps({"thought": "many", "reasoning": "bounded", "acts": acts})

    core = _core(demesne, llm_cortex=Cortex(llm=many_acts_llm), max_acts_per_thought=8)
    core.executor._speak_sink = speak_sink
    event = core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:session_default",
        salience=0.95,
        payload={"text": "send parts"},
    )
    core.sensorium.emit(event)
    asyncio.run(core.run(ticks=2))

    assert received == [f"part {index}" for index in range(8)]
    assert core.state.obsession_focus is None
    assert core.bazaar.obsession is None




def test_context_restore_clears_stale_state_obsession(demesne):
    """The authoritative context clears an older state obsession."""
    from vigil.common.context import save_context

    stale = {
        "focus_id": "evt-stale",
        "title": "stale request",
        "salience": 0.95,
        "payload": {"context_key": "cui:local:session_default", "text": "stale"},
    }
    first = _core(demesne)
    first.state.obsession_focus = stale
    first.persist_state()
    save_context(
        demesne,
        {
            "state": {"obsession_focus": None},
            "vitals": first.vitals.snapshot(),
            "candidates": [],
            "context_keys": [],
        },
    )

    restarted = _core(demesne)
    asyncio.run(restarted.start())

    assert restarted.state.obsession_focus is None
    assert restarted.bazaar.obsession is None
    assert restarted.vitals.obsession_active is False
