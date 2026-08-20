"""Autonomous local-runtime configuration tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from vigil.common.config import Config
from vigil.common.errors import ConfigRefusedError


def test_default_autonomy_policy_is_safe_and_active() -> None:
    cfg = Config()
    assert cfg.autonomy_enabled is True
    assert cfg.autonomy_interval_seconds() == 120.0
    assert cfg.autonomy_action_policy() == {
        "default": "approval",
        "tools": {"read": "auto", "remember": "auto", "sleep": "auto", "speak": "auto"},
    }


def test_invalid_autonomy_tool_policy_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "autonomy:\n"
        "  action_policy:\n"
        "    tools:\n"
        "      shell: unrestricted\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigRefusedError, match="autonomy.action_policy.tools"):
        Config.load(path)
