"""CUI headless frame, metrics presence, approval bridge and chat bridge tests
(Sections 23, 26, 27)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace

from vigil.cli import _ChatBridge
from vigil.common.config import Config
from vigil.common.metrics import (
    gateway_chunk_groups_total,
    gateway_inbound_total,
    provider_model_fetch_total,
    vigil_arousal,
    vigil_sleep_pressure,
)
from vigil.cui.app import render_headless_frame
from vigil.cui.approvals import ApprovalCenter


class TestHeadlessFrame:
    def test_default_shape(self):
        frame = render_headless_frame()
        assert isinstance(frame, list)
        assert len(frame) == 24
        assert all(len(line) == 80 for line in frame)

    def test_custom_dimensions_minimum(self):
        frame = render_headless_frame(columns=40, lines=5)
        assert len(frame) == 6  # clamps to the minimum
        assert all(len(line) >= 16 for line in frame)

    def test_contains_identity_line(self):
        frame = render_headless_frame(columns=80, lines=8)
        assert any("VIGIL" in line for line in frame)

    def test_contains_hint_line(self):
        frame = render_headless_frame(columns=80, lines=8)
        assert any("/help" in line for line in frame)


class TestMetricPresence:
    def test_required_metrics_exist(self):
        for metric in (
            vigil_arousal,
            vigil_sleep_pressure,
            gateway_inbound_total,
            gateway_chunk_groups_total,
            provider_model_fetch_total,
        ):
            assert metric is not None


class TestApprovalCenter:
    def _await_in_thread(self, center: ApprovalCenter, risk: str = "HIGH") -> list[bool]:
        outcome: list[bool] = []

        def waiter() -> None:
            act = SimpleNamespace(type="shell", reason="test act", params={"cwd": "/tmp"})
            outcome.append(center.await_decision(act, risk))

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        return outcome, thread

    def test_approve_roundtrip(self):
        center = ApprovalCenter()
        outcome, thread = self._await_in_thread(center)
        deadline = time.monotonic() + 5
        while not center.pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert center.pending(), "proposal never surfaced"
        proposal_id = center.pending()[0]["proposal_id"]
        assert center.pending()[0]["act_type"] == "shell"
        assert center.decide(proposal_id, True) is True
        thread.join(timeout=5)
        assert outcome == [True]
        assert center.pending() == []

    def test_deny_roundtrip(self):
        center = ApprovalCenter()
        outcome, thread = self._await_in_thread(center)
        deadline = time.monotonic() + 5
        while not center.pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        center.decide(center.pending()[0]["proposal_id"], False)
        thread.join(timeout=5)
        assert outcome == [False]

    def test_stale_decide_is_rejected(self):
        center = ApprovalCenter()
        assert center.decide("does-not-exist", True) is False

    def test_pending_redacts_sensitive_params(self):
        center = ApprovalCenter()
        outcome, thread = self._await_in_thread(center)
        deadline = time.monotonic() + 5
        while not center.pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        pending = center.pending()[0]
        assert "command" not in pending["params"]
        assert "cwd" in pending["params"]
        center.decide(pending["proposal_id"], True)
        thread.join(timeout=5)

    def test_clear_wakes_waiters_with_deny(self):
        center = ApprovalCenter()
        outcome, thread = self._await_in_thread(center, risk="CRITICAL")
        deadline = time.monotonic() + 5
        while not center.pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        center.clear()
        thread.join(timeout=5)
        assert outcome == [False]


class TestChatBridge:
    def _fake_runtime(self):
        class FakeLoom:
            def __init__(self) -> None:
                self._entries: list[dict] = []

            def window(self, n: int) -> list[dict]:
                return self._entries[-n:]

            def size(self) -> int:
                return len(self._entries)

        class FakeCore:
            def __init__(self) -> None:
                self.state = SimpleNamespace(tick_count=7)
                self.loom = FakeLoom()
                self.vitals = SimpleNamespace(
                    snapshot=lambda: {
                        "mood": "curious",
                        "arousal": 0.5,
                        "fatigue": 0.2,
                        "sleep_pressure": 0.1,
                        "obsession_active": False,
                    }
                )
                self.sensorium = SimpleNamespace(
                    normalize=lambda **kw: {"event": kw}, emit=lambda event: None
                )

        class FakeRegistry:
            def purpose_model(self, purpose: str) -> tuple[str, str]:
                return ("openai", "gpt-4o")

            def purposes(self) -> dict[str, str]:
                return {"cortex": "openai:gpt-4o"}

        class FakeStore:
            def get(self, key: str) -> str:
                return "sk-test"

        loom = FakeLoom()
        core = FakeCore()
        core.loom = loom
        return (
            SimpleNamespace(
                registry=FakeRegistry(), store=FakeStore(), core=core, root=Path("/tmp")
            ),
            loom,
        )

    def _bridge(self) -> _ChatBridge:
        cfg = Config()
        return _ChatBridge(cfg)

    def test_status_without_runtime_is_graceful(self):
        state = self._bridge().status()
        assert state["phase"] == "idle"
        assert state["ticks"] == 0

    def test_status_with_runtime(self):
        runtime, _ = self._fake_runtime()
        bridge = self._bridge()
        bridge.attach(runtime)
        state = bridge.status()
        assert state["provider"] == "openai"
        assert state["model"] == "gpt-4o"
        assert state["ticks"] == 7
        assert state["warnings"] == []

    def test_deliver_speak_emits_and_clears_busy(self):
        import asyncio

        runtime, _ = self._fake_runtime()
        bridge = self._bridge()
        bridge.attach(runtime)
        bridge.cui_input("hello")
        assert bridge.status()["busy"] is True
        asyncio.run(
            bridge.deliver_speak(
                {"context_key": "cui:local:session_default", "text": "hi"}
            )
        )
        messages = bridge.pending_lines()
        assert messages[-1] == {"kind": "vigil", "text": "hi"}
        assert bridge.status()["busy"] is False

    def test_cui_input_feeds_sensorium(self):
        runtime, _ = self._fake_runtime()
        bridge = self._bridge()
        bridge.attach(runtime)
        bridge.cui_input("hello VIGIL")
        state = bridge.status()
        assert state["phase"] == "thinking"

    def test_transcript_filters_context(self):
        runtime, loom = self._fake_runtime()
        bridge = self._bridge()
        bridge.attach(runtime)
        loom._entries = [
            {
                "kind": "event",
                "content": "user (telegram): other channel",
                "context_key": "telegram:local:abc",
            },
            {
                "kind": "event",
                "content": "user (cui): hi",
                "context_key": "cui:local:session_default",
            },
            {
                "kind": "act",
                "content": "speak → exit 0 (12ms)",
                "context_key": "cui:local:session_default",
                "act_type": "speak",
                "speak_text": "hello back",
            },
            {
                "kind": "act",
                "content": "read → exit 0 (3ms)",
                "context_key": "cui:local:session_default",
                "act_type": "read",
            },
        ]
        transcript = bridge.transcript()
        assert transcript == [
            {"kind": "user", "text": "hi"},
            {"kind": "vigil", "text": "hello back"},
            {"kind": "act", "text": "read → exit 0 (3ms)"},
        ]

    def test_approval_decisions_emit_system_lines(self):
        center = ApprovalCenter()
        bridge = _ChatBridge(Config(), approvals=center)
        outcome: list[bool] = []

        def waiter() -> None:
            act = SimpleNamespace(type="edit", reason="r", params={})
            outcome.append(center.await_decision(act, "HIGH"))

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not bridge.pending_approvals() and time.monotonic() < deadline:
            time.sleep(0.01)
        pending = bridge.pending_approvals()
        assert pending
        bridge.decide_approval(pending[0]["proposal_id"], True)
        thread.join(timeout=5)
        assert outcome == [True]
        messages = bridge.pending_lines()
        assert any("approval granted" in m["text"] for m in messages)


class TestChatBridgePermissions:
    def _bridge_with_executor(self, tmp_path):
        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"
                self.overrides: dict = {}
                self.sandbox = SimpleNamespace()

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                self.overrides = overrides

        executor = FakeExecutor()
        core = SimpleNamespace(executor=executor)
        runtime = SimpleNamespace(core=core)
        cfg = Config()
        cfg.data["demesne_root"] = str(tmp_path)
        bridge = _ChatBridge(cfg)
        bridge.attach(runtime)
        return bridge, executor, cfg

    def test_permission_mode_defaults_to_config(self, tmp_path):
        bridge, _, cfg = self._bridge_with_executor(tmp_path)
        assert bridge.permission_mode() == cfg.permission_mode

    def test_set_permission_mode_updates_executor_and_config(self, tmp_path):
        bridge, executor, cfg = self._bridge_with_executor(tmp_path)
        mode = bridge.set_permission_mode("auto")
        assert mode == "auto"
        assert executor.mode == "auto"
        assert cfg.permission_mode == "auto"
        messages = bridge.pending_lines()
        assert any("permission mode set to auto" in m["text"] for m in messages)

    def test_set_permission_mode_persists_to_config_file(self, tmp_path):
        """A CUI mode change must survive a restart like any web change."""
        bridge, _, _ = self._bridge_with_executor(tmp_path)
        bridge.set_permission_mode("auto")
        reloaded = Config.load(Path(tmp_path) / "hearth" / "config.yaml")
        assert reloaded.permission_mode == "auto"

    def test_set_permission_mode_applies_sandbox_overrides(self, tmp_path):
        bridge, executor, cfg = self._bridge_with_executor(tmp_path)
        cfg.set_sandbox_override("network_deny", False)
        bridge.set_permission_mode("god")
        assert executor.overrides.get("network_deny") is False

    def test_set_permission_mode_invalid_raises(self, tmp_path):
        bridge, _, _ = self._bridge_with_executor(tmp_path)
        try:
            bridge.set_permission_mode("nonsense")
        except ValueError:
            return
        raise AssertionError("expected ValueError for an unknown mode")

    def test_permission_mode_graceful_without_runtime(self):
        bridge = _ChatBridge(Config())
        assert bridge.permission_mode() == "policy"

    def test_status_exposes_permission_mode(self, tmp_path):
        bridge, _, _ = self._bridge_with_executor(tmp_path)
        assert bridge.status()["permission_mode"] == "policy"


class TestChatBridgeTools:
    def _bridge_with_executor(self, tmp_path):
        from vigil.common.schema import ACT_TYPES

        class FakeExecutor:
            def __init__(self) -> None:
                # mirrors _build_core_runtime: executor seeded from config
                self.tools: set[str] = set(ACT_TYPES)

            def set_tools(self, tools: set[str]) -> None:
                self.tools = set(tools)

            def enabled_tools(self) -> set[str]:
                return set(self.tools)

        executor = FakeExecutor()
        core = SimpleNamespace(executor=executor)
        runtime = SimpleNamespace(core=core)
        cfg = Config()
        cfg.data["demesne_root"] = str(tmp_path)
        bridge = _ChatBridge(cfg)
        bridge.attach(runtime)
        return bridge, executor, cfg

    def test_tools_enabled_defaults_to_full_config(self, tmp_path):
        from vigil.common.schema import ACT_TYPES

        bridge, _, _ = self._bridge_with_executor(tmp_path)
        assert bridge.tools_enabled() == set(ACT_TYPES)

    def test_set_tools_updates_executor_and_config(self, tmp_path):
        bridge, executor, cfg = self._bridge_with_executor(tmp_path)
        result = bridge.set_tools(["shell", "edit", "speak"])
        assert result["tools"] == ["edit", "shell", "speak"]
        assert executor.tools == {"shell", "edit", "speak"}
        assert cfg.tools_enabled() == {"shell", "edit", "speak"}
        messages = bridge.pending_lines()
        assert any("tools updated" in m["text"] for m in messages)

    def test_set_tools_persists_to_config_file(self, tmp_path):
        """A CUI tool grant must survive a restart; it used to be memory-only."""
        bridge, _, _ = self._bridge_with_executor(tmp_path)
        bridge.set_tools(["shell", "edit", "speak"])
        reloaded = Config.load(Path(tmp_path) / "hearth" / "config.yaml")
        assert reloaded.tools_enabled() == {"shell", "edit", "speak"}

    def test_tools_report_reflects_selection(self, tmp_path):
        bridge, _, _ = self._bridge_with_executor(tmp_path)
        bridge.set_tools(["shell", "edit", "speak"])
        assert "shell commands" in bridge.tools_report()

    def test_tools_fallback_without_executor_tools_api(self):
        cfg = Config()
        cfg.set_tools_enabled(["read"])
        bridge = _ChatBridge(cfg)
        assert bridge.tools_enabled() == {"read"}


class TestChatBridgeThinking:
    def _bridge(self, tmp_path):
        cfg = Config()
        cfg.data["demesne_root"] = str(tmp_path)
        return _ChatBridge(cfg), cfg

    def test_thinking_level_defaults_to_medium(self, tmp_path):
        bridge, _ = self._bridge(tmp_path)
        assert bridge.thinking_level() == "medium"

    def test_options_mark_current_level(self, tmp_path):
        bridge, _ = self._bridge(tmp_path)
        options = dict(bridge.thinking_options())
        assert set(options) == {"low", "medium", "high"}
        assert "(current)" in options["medium"]
        assert "(current)" not in options["low"]

    def test_select_thinking_level_updates_and_persists(self, tmp_path):
        bridge, cfg = self._bridge(tmp_path)
        bridge.select_thinking_level("high")
        assert bridge.thinking_level() == "high"
        assert cfg.get("core", "thinking_level") == "high"
        messages = bridge.pending_lines()
        assert any("thinking level set to high" in m["text"] for m in messages)

    def test_select_thinking_level_survives_restart(self, tmp_path):
        bridge, _ = self._bridge(tmp_path)
        bridge.select_thinking_level("low")
        reloaded = Config.load(Path(tmp_path) / "hearth" / "config.yaml")
        assert reloaded.get("core", "thinking_level") == "low"

    def test_select_thinking_level_invalid_raises(self, tmp_path):
        bridge, _ = self._bridge(tmp_path)
        try:
            bridge.select_thinking_level("maximum")
        except ValueError:
            return
        raise AssertionError("expected ValueError for an unknown thinking level")
