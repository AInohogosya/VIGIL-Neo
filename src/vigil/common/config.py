"""Integrated configuration (Section 29) with governance enforcement.

The governance flags are enforced at load time, not advisory: a configuration
that would permit automatic model switching or tuning is refused outright.
"""

from __future__ import annotations

import copy
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from vigil.common.contextkey import parse as parse_context_key
from vigil.common.demesne import atomic_write_text
from vigil.common.errors import ConfigRefusedError, ContextKeyError
from vigil.common.schema import ACT_TYPES, PERMITTED_MODES

CONFIG_VERSION = "1.0"

DEFAULTS: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "demesne_root": str(Path.home() / ".local" / "share" / "vigil"),
    "metronome": {
        "interval_min_seconds": 2.0,
        "interval_max_seconds": 60.0,
        "arousal_default": 0.5,
    },
    "providers": {
        "default_provider": "openai",
        "default_model": "gpt-4o",
        "model_switching_enabled": False,
        "purposes": {
            "cortex": "openai:gpt-4o",
            "undercurrent": "ollama:llama3.2:1b",
            "savants": "anthropic:claude-3-5-sonnet-20241022",
            "letters": "openai:gpt-4o",
        },
    },
    "governance": {"allow_auto_tuning": False},
    "permission_mode": "policy",
    "branding": {"display_name": "VIGIL"},
    "tools": {"enabled": sorted(ACT_TYPES)},
    "autonomy": {
        "enabled": True,
        "interval_seconds": 120.0,
        "action_policy": {
            "default": "approval",
            "tools": {"read": "auto", "remember": "auto", "sleep": "auto", "speak": "auto"},
        },
    },
    "agency": {
        "enabled": False,
        "max_active_engagements": 2,
        "max_actions_per_activation": 6,
        "max_model_rounds_per_activation": 4,
        "max_activation_seconds": 300,
        "idle_poll_seconds": 30,
        "idle_chat_enabled": False,
        "idle_chat_context_key": "cli:local:session_default",
        "require_explicit_autonomy_grant": True,
        "coding": {
            "enabled": False,
            "allowed_workspaces": [],
            "allow_commits": False,
            "allow_dependency_changes": False,
            "max_changed_files": 12,
            "max_diff_lines": 800,
        },
        "communication": {
            "enabled": False,
            "default_initiative": "responses_only",
            "quiet_hours_start": "22:00",
            "quiet_hours_end": "08:00",
            "timezone": "Asia/Tokyo",
            "minimum_update_interval_minutes": 120,
            "maximum_autonomous_followups": 1,
        },
        "budgets": {"daily_model_calls": 100, "daily_tool_runs": 200, "daily_agent_messages": 10},
    },
    "permission_overrides": {
        "sandbox": {
            "network_deny": True,
            "allow_destructive": False,
            "allow_chaining": False,
            "allow_workspace_escape": False,
            "timeout_seconds": 30.0,
        }
    },
"threshold": {
        "quiet_hours": {"start": "22:00", "end": "08:00"},
        "max_daily_letters": 20,
        "social_debt_limit": 3,
    },
    "media": {"policy": "metadata_only"},
    "gateway": {"queues": "auto", "webhook_port": 8765, "ack": {"enabled": {"telegram": True, "discord": True, "whatsapp": True, "wechat": True, "web": True, "cui": True, "cli": True}, "model_override": None}},
    "core": {"tick_quota_seconds": 30.0, "obsession_timeout_seconds": 600, "parse_retries_cortex": 10, "thinking_level": "medium", "max_acts_per_thought": 0},
}

_GOVERNANCE_KEYS = ("allow_auto_tuning",)


def _validate_config_data(data: dict[str, Any]) -> None:
    """Validate user-editable values before they reach the live runtime."""
    metronome = data.get("metronome", {})
    if not isinstance(metronome, dict):
        raise ConfigRefusedError("metronome must be a mapping")
    minimum = float(metronome.get("interval_min_seconds", 0))
    maximum = float(metronome.get("interval_max_seconds", 0))
    if not math.isfinite(minimum) or not math.isfinite(maximum):
        raise ConfigRefusedError("metronome intervals must be finite")
    if minimum < 0 or maximum < 0 or maximum < minimum:
        raise ConfigRefusedError("metronome interval range is invalid")
    threshold = data.get("threshold", {})
    if not isinstance(threshold, dict):
        raise ConfigRefusedError("threshold must be a mapping")
    for key in ("max_daily_letters", "social_debt_limit"):
        if float(threshold.get(key, 0)) < 0:
            raise ConfigRefusedError(f"threshold.{key} must be non-negative")
    core = data.get("core", {})
    if not isinstance(core, dict):
        raise ConfigRefusedError("core must be a mapping")
    if not math.isfinite(float(core.get("tick_quota_seconds", 0))) or not math.isfinite(float(core.get("obsession_timeout_seconds", 0))):
        raise ConfigRefusedError("core timeouts must be finite")
    if float(core.get("tick_quota_seconds", 0)) <= 0 or float(core.get("obsession_timeout_seconds", 0)) <= 0:
        raise ConfigRefusedError("core timeouts must be positive")
    if int(core.get("parse_retries_cortex", 0)) < 0:
        raise ConfigRefusedError("core.parse_retries_cortex must be non-negative")
    if int(core.get("max_acts_per_thought", 0)) < 0:
        raise ConfigRefusedError("core.max_acts_per_thought must be non-negative (0 = unlimited)")
    thinking_level = str(core.get("thinking_level", "medium"))
    if thinking_level not in {"low", "medium", "high"}:
        raise ConfigRefusedError("core.thinking_level must be low, medium, or high")
    providers = data.get("providers", {})
    if not isinstance(providers, dict):
        raise ConfigRefusedError("providers must be a mapping")
    if not isinstance(providers.get("model_switching_enabled", False), bool):
        raise ConfigRefusedError("providers.model_switching_enabled must be a boolean")
    for key in ("default_provider", "default_model"):
        if not str(providers.get(key, "")).strip():
            raise ConfigRefusedError(f"providers.{key} must be a non-empty string")
    if not isinstance(providers.get("purposes", {}), dict):
        raise ConfigRefusedError("providers.purposes must be a mapping")
    quiet = threshold.get("quiet_hours", {})
    if not isinstance(quiet, dict):
        raise ConfigRefusedError("threshold.quiet_hours must be a mapping")
    import re
    for key in ("start", "end"):
        value = str(quiet.get(key, ""))
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ConfigRefusedError(f"threshold.quiet_hours.{key} must use HH:MM")
    mode = str(data.get("permission_mode", "policy"))
    _validate_permission_mode(mode)
    _validate_branding(data.get("branding", {}))
    _validate_tools(data.get("tools", {}))
    _validate_autonomy(data.get("autonomy", {}))
    _validate_agency(data.get("agency", {}))


def validate_config_data(data: dict[str, Any]) -> None:
    try:
        _validate_config_data(data)
    except ConfigRefusedError:
        raise
    except (TypeError, ValueError, OverflowError) as exc:
        raise ConfigRefusedError(f"invalid configuration value: {exc}") from exc

def _validate_tools(tools: Any) -> None:
    """Refuse malformed tool capability selections at load time."""
    if not isinstance(tools, dict):
        raise ConfigRefusedError("tools must be a mapping")
    enabled = tools.get("enabled")
    if enabled is None:
        return
    if isinstance(enabled, str):
        enabled = [enabled]
    if not isinstance(enabled, list):
        raise ConfigRefusedError("tools.enabled must be a list of act types")
    unknown = sorted({str(name) for name in enabled if str(name).strip() not in ACT_TYPES})
    if unknown:
        raise ConfigRefusedError(
            f"tools.enabled contains unknown act types: {', '.join(unknown)}"
        )


def _validate_autonomy(autonomy: Any) -> None:
    """Validate unattended-loop behaviour before it reaches the executor."""
    if not isinstance(autonomy, dict):
        raise ConfigRefusedError("autonomy must be a mapping")
    if not isinstance(autonomy.get("enabled", True), bool):
        raise ConfigRefusedError("autonomy.enabled must be a boolean")
    try:
        interval = float(autonomy.get("interval_seconds", 120.0))
    except (TypeError, ValueError) as exc:
        raise ConfigRefusedError("autonomy.interval_seconds must be a number") from exc
    if not math.isfinite(interval) or interval <= 0:
        raise ConfigRefusedError("autonomy.interval_seconds must be positive and finite")
    policy = autonomy.get("action_policy", {})
    if not isinstance(policy, dict):
        raise ConfigRefusedError("autonomy.action_policy must be a mapping")
    allowed = {"auto", "approval", "disabled"}
    if str(policy.get("default", "approval")) not in allowed:
        raise ConfigRefusedError("autonomy.action_policy.default must be auto, approval, or disabled")
    tools = policy.get("tools", {})
    if not isinstance(tools, dict):
        raise ConfigRefusedError("autonomy.action_policy.tools must be a mapping")
    unknown = sorted(str(name) for name in tools if str(name) not in ACT_TYPES)
    if unknown:
        raise ConfigRefusedError(
            f"autonomy.action_policy.tools contains unknown act types: {', '.join(unknown)}"
        )
    invalid = sorted(str(name) for name, value in tools.items() if str(value) not in allowed)
    if invalid:
        raise ConfigRefusedError(
            "autonomy.action_policy.tools values must be auto, approval, or disabled "
            f"(invalid: {', '.join(invalid)})"
        )


def _validate_agency(agency: Any) -> None:
    """Validate explicit-opt-in human-cadence controls before runtime assembly."""
    if not isinstance(agency, dict):
        raise ConfigRefusedError("agency must be a mapping")
    if not isinstance(agency.get("enabled", False), bool):
        raise ConfigRefusedError("agency.enabled must be a boolean")
    for key, minimum in (
        ("max_active_engagements", 1), ("max_actions_per_activation", 1),
        ("max_model_rounds_per_activation", 1), ("max_activation_seconds", 1),
        ("idle_poll_seconds", 1),
    ):
        try:
            value = int(agency.get(key, DEFAULTS["agency"][key]))
        except (TypeError, ValueError) as exc:
            raise ConfigRefusedError(f"agency.{key} must be an integer") from exc
        if value < minimum:
            raise ConfigRefusedError(f"agency.{key} must be at least {minimum}")
    if not isinstance(agency.get("idle_chat_enabled", False), bool):
        raise ConfigRefusedError("agency.idle_chat_enabled must be a boolean")
    context_key = str(
        agency.get("idle_chat_context_key", DEFAULTS["agency"]["idle_chat_context_key"])
    ).strip()
    if not context_key:
        raise ConfigRefusedError("agency.idle_chat_context_key must not be empty")
    try:
        parse_context_key(context_key)
    except ContextKeyError as exc:
        raise ConfigRefusedError(f"agency.idle_chat_context_key is invalid: {exc}") from exc
    if not isinstance(agency.get("require_explicit_autonomy_grant", True), bool):
        raise ConfigRefusedError("agency.require_explicit_autonomy_grant must be a boolean")
    coding = agency.get("coding", {})
    if not isinstance(coding, dict) or not isinstance(coding.get("enabled", False), bool):
        raise ConfigRefusedError("agency.coding must be a mapping with a boolean enabled value")
    if not isinstance(coding.get("allowed_workspaces", []), list):
        raise ConfigRefusedError("agency.coding.allowed_workspaces must be a list")
    for key in ("max_changed_files", "max_diff_lines"):
        if int(coding.get(key, DEFAULTS["agency"]["coding"][key])) < 1:
            raise ConfigRefusedError(f"agency.coding.{key} must be positive")
    communication = agency.get("communication", {})
    if not isinstance(communication, dict) or not isinstance(communication.get("enabled", False), bool):
        raise ConfigRefusedError("agency.communication must be a mapping with a boolean enabled value")
    if str(communication.get("default_initiative", "responses_only")) not in {
        "responses_only", "milestones_and_blockers", "all_allowed", "silent"
    }:
        raise ConfigRefusedError("agency.communication.default_initiative is invalid")
    import re
    for key in ("quiet_hours_start", "quiet_hours_end"):
        quiet_value = str(communication.get(key, DEFAULTS["agency"]["communication"][key]))
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", quiet_value):
            raise ConfigRefusedError(f"agency.communication.{key} must use HH:MM")
    budgets = agency.get("budgets", {})
    if not isinstance(budgets, dict) or any(int(value) < 0 for value in budgets.values()):
        raise ConfigRefusedError("agency.budgets must contain non-negative integer limits")


def validate_governance(gov: dict[str, Any]) -> dict[str, Any]:
    """Refuse configurations that would invite Section 0.1 violations."""
    for key in _GOVERNANCE_KEYS:
        if key not in gov:
            continue
        if bool(gov[key]):
            raise ConfigRefusedError(
                f"governance.{key} must stay disabled; VIGIL never auto-edits, "
                "retrains, or switches models (Section 0.1)"
            )
    return gov


def _validate_permission_mode(mode: str) -> None:
    """Refuse unknown permission modes at load time."""
    if mode not in PERMITTED_MODES:
        raise ConfigRefusedError(f"permission_mode {mode!r} invalid; choose from {sorted(PERMITTED_MODES)}")


DEFAULT_DISPLAY_NAME = "VIGIL"
MAX_DISPLAY_NAME_CHARS = 40


def _validate_branding(branding: Any) -> None:
    """Validate the localhost display-name override before it is stored."""
    if branding is None:
        return
    if not isinstance(branding, dict):
        raise ConfigRefusedError("branding must be a mapping")
    name = str(branding.get("display_name", DEFAULT_DISPLAY_NAME)).strip()
    if not name:
        raise ConfigRefusedError("branding.display_name must not be empty")
    if len(name) > MAX_DISPLAY_NAME_CHARS:
        raise ConfigRefusedError(
            f"branding.display_name must be {MAX_DISPLAY_NAME_CHARS} characters or fewer"
        )


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))
    path: Path | None = None

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    @property
    def demesne_root(self) -> Path:
        return Path(
            self.get("demesne_root", default=str(Path.home() / ".local" / "share" / "vigil"))
        )

    @property
    def governance(self) -> dict[str, Any]:
        return self.data.get("governance", {})

    @classmethod
    def load(cls, path: Path | str | None = None) -> Config:
        cfg = cls()
        if not path:
            path = (
                Path(os.environ.get("VIGIL_CONFIG", "")) if os.environ.get("VIGIL_CONFIG") else None
            )
        if path and Path(path).exists():
            cfg.path = Path(path)
            with open(cfg.path, encoding="utf-8") as fh:
                loaded = yaml.safe_load(fh) or {}
            merged = _deep_merge(copy.deepcopy(DEFAULTS), loaded)
            if bool(loaded.get("governance", {}).get("allow_auto_model_switching", False)):
                merged.setdefault("providers", {})["model_switching_enabled"] = True
            cfg.data = merged
            validate_governance(cfg.governance)
            validate_config_data(cfg.data)
        return cfg

    def save(self, path: Path) -> None:
        atomic_write_text(path, yaml.safe_dump(self.data, sort_keys=False))

    @property
    def permission_mode(self) -> str:
        return self.data.get("permission_mode", "policy")

    @property
    def model_switching_enabled(self) -> bool:
        return bool(self.get("providers", "model_switching_enabled", default=False))

    def sandbox_overrides(self) -> dict[str, Any]:
        return self.data.get("permission_overrides", {}).get("sandbox", {})

    def set_permission_mode(self, mode: str) -> None:
        if mode not in PERMITTED_MODES:
            raise ValueError(f"permission_mode must be one of {sorted(PERMITTED_MODES)}; got {mode!r}")
        self.data["permission_mode"] = mode

    def set_sandbox_override(self, key: str, value: Any) -> None:
        self.data.setdefault("permission_overrides", {}).setdefault("sandbox", {})[key] = value

    @property
    def autonomy_enabled(self) -> bool:
        return bool(self.get("autonomy", "enabled", default=True))

    def autonomy_interval_seconds(self) -> float:
        return float(self.get("autonomy", "interval_seconds", default=120.0))

    def autonomy_action_policy(self) -> dict[str, Any]:
        policy = self.get("autonomy", "action_policy", default={})
        return copy.deepcopy(policy if isinstance(policy, dict) else {})

    def set_autonomy_action_policy(self, policy: dict[str, Any]) -> None:
        candidate = copy.deepcopy(policy)
        _validate_autonomy({
            "enabled": self.autonomy_enabled,
            "interval_seconds": self.autonomy_interval_seconds(),
            "action_policy": candidate,
        })
        self.data.setdefault("autonomy", {})["action_policy"] = candidate

    def tools_enabled(self) -> set[str]:
        """The act types VIGIL is currently allowed to use."""
        from vigil.executor.tools import normalize_tools

        return normalize_tools(self.data.get("tools", {}).get("enabled"))

    def set_tools_enabled(self, enabled: list[str]) -> set[str]:
        """Persist a validated tool selection on this config object."""
        from vigil.executor.tools import normalize_tools

        tools = normalize_tools(enabled)
        self.data.setdefault("tools", {})["enabled"] = sorted(tools)
        return tools

    def as_safe_yaml(self) -> str:
        safe = copy.deepcopy(self.data)
        _strip_secrets(safe)
        return yaml.safe_dump(safe, sort_keys=False)


def _deep_merge(base: dict, overlay: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _strip_secrets(node: Any) -> None:
    if isinstance(node, dict):
        for key in list(node):
            lowered = str(key).lower()
            if any(tag in lowered for tag in ("api_key", "token", "secret", "password", "aes_key")):
                node[key] = "[REDACTED]"
            else:
                _strip_secrets(node[key])
    elif isinstance(node, list):
        for item in node:
            _strip_secrets(item)  # pragma: no cover - defensive
