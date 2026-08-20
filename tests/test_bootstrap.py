"""Bootstrap plan, consent, rollback, config merge (Sections 4.3-4.5)."""

from __future__ import annotations

import pytest

from vigil.bootstrap.plan import (
    MANDATORY_CONSENT,
    BuildRuntime,
    Step,
    execute_plan,
    probe_plan,
    requires_consent,
)
from vigil.common.config import Config
from vigil.common.errors import SetupError


class TestConsentModel:
    def test_yes_only_auto_approves_safe_steps(self):
        safe = Step(id="sX", title="t", description="", scope="user", risk_class="LOW")
        assert requires_consent(safe, allow_yes=True) is False
        assert requires_consent(safe, allow_yes=False) is True

    def test_system_scope_always_consents(self):
        step = Step(id="s4", title="t", description="", scope="system", risk_class="MEDIUM")
        assert requires_consent(step, allow_yes=True) is True

    def test_high_risk_always_consents(self):
        step = Step(id="s8", title="t", description="", scope="user", risk_class="HIGH")
        assert requires_consent(step, allow_yes=True) is True

    def test_mandatory_set_pinned(self):
        assert {"s05.keyring", "s07.services"} >= MANDATORY_CONSENT

    def test_plan_has_ten_steps(self):
        plan = probe_plan(Config())
        assert len(plan) == 11
        ids = [s.id for s in plan]
        assert ids[0] == "s01.python_env"
        assert ids[-1] == "s10.report"


class TestExecutePlan:
    def test_consent_denial_stops_early(self, tmp_path):
        applied: list[str] = []

        def apply_fn():
            applied.append("x")

        plan = [
            Step(
                id="a",
                title="a",
                description="",
                scope="user",
                risk_class="LOW",
                apply=step_fn(applied, "a"),
            ),
            Step(
                id="b",
                title="b",
                description="",
                scope="system",
                risk_class="MEDIUM",
                apply=step_fn(applied, "b"),
            ),
        ]
        runtime = BuildRuntime(tmp_path)
        receipts, code = execute_plan(
            plan, runtime=runtime, allow_yes=True, confirm_fn=lambda s: False
        )
        assert code == 2
        assert receipts[-1]["status"] == "consent_denied"
        assert applied == ["a"]

    def test_rollback_on_failure(self, tmp_path):
        undone: list[str] = []

        def ok_step():
            return None

        def boom_step():
            raise RuntimeError("boom")

        def rollback():
            undone.append("applied_step")

        plan = [
            Step(
                id="a",
                title="a",
                description="",
                scope="user",
                risk_class="LOW",
                apply=ok_step,
                rollback=rollback,
            ),
            Step(
                id="b", title="b", description="", scope="user", risk_class="LOW", apply=boom_step
            ),
        ]
        runtime = BuildRuntime(tmp_path)
        confirm = lambda step: True  # noqa: E731
        with pytest.raises(SetupError, match="step b failed; rolled back 1 step\\(s\\)"):
            execute_plan(plan, runtime=runtime, allow_yes=True, confirm_fn=confirm)
        assert undone == ["applied_step"]
        marker = runtime.read_marker()
        assert marker.startswith("failed_at_")

    def test_satisfied_steps_skipped(self, tmp_path):
        done = Step(
            id="d",
            title="d",
            description="",
            scope="user",
            risk_class="LOW",
            is_done=lambda: True,
            apply=lambda: None,
        )
        runtime = BuildRuntime(tmp_path)
        receipts, code = execute_plan(
            [done], runtime=runtime, allow_yes=True, confirm_fn=lambda s: True
        )
        assert receipts[0]["status"] == "skipped"

    def test_complete_clears_marker(self, tmp_path):
        plan = [
            Step(
                id="c",
                title="c",
                description="",
                scope="user",
                risk_class="LOW",
                apply=lambda: None,
            )
        ]
        runtime = BuildRuntime(tmp_path)
        receipts, code = execute_plan(
            plan, runtime=runtime, allow_yes=True, confirm_fn=lambda s: True
        )
        assert code == 0
        assert not runtime.marker_path.exists()


class TestConfigMerge:
    def test_merge_preserves_user_fields(self, tmp_path):
        from vigil.bootstrap.plan import config_merge_action

        target = tmp_path / "hearth" / "config.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("threshold:\n  max_daily_letters: 2\n", encoding="utf-8")
        result = config_merge_action(tmp_path)
        assert result.get("merged") is True
        loaded = Config.load(target)
        assert loaded.get("threshold", "max_daily_letters") == 2
        assert loaded.get("metronome", "interval_min_seconds") == 2.0


def step_fn(applied: list[str], name: str):
    def _apply():
        applied.append(name)

    return _apply
