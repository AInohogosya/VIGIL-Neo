"""PermissionCenter — the operator's permission settings for the localhost dashboard.

Rebuilt from scratch as the single source of truth for the three permission
axes the dashboard exposes:

  mode      — ``policy`` | ``auto`` | ``god`` (executor gate selection)
  sandbox   — network denial, destructive commands, chaining, workspace
              escape, and the per-act timeout
  tools     — per-act-type grants (shell, edit, messaging, …)

Design rules that the previous implementation lacked:

* The whole request is validated before any live state is touched, so a
  rejected save can never leave a half-applied policy behind.
* A save that changes anything persists exactly once, and a dashboard
  restart re-reads the persisted decision instead of silently reverting it.
* Snapshots always describe the *effective* sandbox (defaults merged with
  stored overrides), so the UI can only render what is actually in force.
"""

from __future__ import annotations

from typing import Any

from vigil.common.config import DEFAULTS

VALID_MODES: tuple[str, ...] = ("policy", "auto", "god")

MODE_DESCRIPTIONS: dict[str, str] = {
    "policy": "HIGH/CRITICAL acts require explicit operator approval (default)",
    "auto": "HIGH acts auto-approved, CRITICAL requires named channel",
    "god": "all acts approved without operator consent",
}

BOOL_OVERRIDE_KEYS: tuple[str, ...] = (
    "network_deny",
    "allow_destructive",
    "allow_chaining",
    "allow_workspace_escape",
)
NUMERIC_OVERRIDE_KEYS: tuple[str, ...] = ("timeout_seconds",)
OVERRIDE_KEYS: tuple[str, ...] = BOOL_OVERRIDE_KEYS + NUMERIC_OVERRIDE_KEYS


class PermissionRequestError(ValueError):
    """An invalid permission payload; the dashboard maps this to HTTP 400."""


def normalize_mode(mode: Any) -> str:
    """Return a validated mode name, or ``""`` when the request omits it."""
    if mode is None:
        return ""
    wanted = str(mode).strip().lower()
    if not wanted:
        return ""
    if wanted not in VALID_MODES:
        raise PermissionRequestError(
            f"mode must be one of {list(VALID_MODES)}; got {wanted!r}"
        )
    return wanted


def normalize_overrides(raw: Any) -> dict[str, Any]:
    """Validate a sandbox override payload; ``{}`` when the request omits it."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise PermissionRequestError("overrides must be a JSON object")
    unknown = sorted(str(key) for key in raw if key not in OVERRIDE_KEYS)
    if unknown:
        raise PermissionRequestError(
            f"unknown sandbox overrides: {', '.join(unknown)}; "
            f"valid keys are {', '.join(OVERRIDE_KEYS)}"
        )
    clean: dict[str, Any] = {}
    for key in BOOL_OVERRIDE_KEYS:
        if key in raw:
            value = raw[key]
            if not isinstance(value, bool):
                raise PermissionRequestError(f"overrides.{key} must be a boolean")
            clean[key] = value
    if "timeout_seconds" in raw:
        try:
            timeout = float(raw["timeout_seconds"])
        except (TypeError, ValueError):
            raise PermissionRequestError(
                "overrides.timeout_seconds must be a number"
            ) from None
        if not timeout > 0 or timeout == float("inf"):
            raise PermissionRequestError(
                "overrides.timeout_seconds must be a positive finite number"
            )
        clean["timeout_seconds"] = timeout
    return clean


def default_sandbox() -> dict[str, Any]:
    """The shipped sandbox defaults, straight from the config defaults."""
    return dict(DEFAULTS.get("permission_overrides", {}).get("sandbox", {}))


def effective_sandbox(stored: dict[str, Any]) -> dict[str, Any]:
    """Merge stored operator overrides over the shipped defaults."""
    merged = default_sandbox()
    merged.update(stored or {})
    return merged


def build_snapshot(
    *,
    mode: str,
    catalog: list[dict[str, Any]],
    enabled: list[str] | set[str],
    stored_overrides: dict[str, Any],
) -> dict[str, Any]:
    """The GET/POST response payload describing live permission state."""
    return {
        "mode": mode,
        "valid_modes": list(VALID_MODES),
        "sandbox_overrides": effective_sandbox(stored_overrides),
        "tools": {"catalog": catalog, "enabled": sorted(enabled)},
        "description": dict(MODE_DESCRIPTIONS),
    }
