"""Fail-closed readiness checks shared by runtime startup and diagnostics."""

from __future__ import annotations

import os
from typing import Any

_CHANNELS = {
    "telegram": {
        "secrets": ("telegram:api_key",),
        "config": ("telegram", "allowed_chats"),
        "environment": "VIGIL_TELEGRAM_CHATS",
    },
    "whatsapp": {
        "secrets": ("whatsapp:access_token", "whatsapp:phone_number_id", "whatsapp:app_secret"),
        "config": ("whatsapp", "allowed_numbers"),
        "environment": "VIGIL_WHATSAPP_NUMBERS",
    },
    "discord": {
        "secrets": ("discord:api_key",),
        "config": ("discord", "allowed_channels"),
        "environment": "VIGIL_DISCORD_CHANNELS",
    },
    "wechat": {
        "secrets": ("wechat:api_key", "wechat:access_token", "wechat:aes_key_b64", "wechat:app_id"),
        "config": ("wechat", "allowed_users"),
        "environment": "VIGIL_WECHAT_USERS",
    },
}


def channel_readiness(config: Any, secrets: Any) -> dict[str, dict[str, Any]]:
    """Return non-sensitive full-duplex readiness for every supported channel."""
    result: dict[str, dict[str, Any]] = {}
    for channel, spec in _CHANNELS.items():
        section, field = spec["config"]
        environment_key = str(spec["environment"])
        raw_allowlist = str(config.get(section, field, default="") or os.environ.get(environment_key, ""))
        allowed = {entry.strip() for entry in raw_allowlist.split(",") if entry.strip()}
        present = {key for key in spec["secrets"] if (secrets.get(key) or "").strip()}
        enabled = bool(present or allowed)
        missing = [key for key in spec["secrets"] if key not in present]
        if not allowed:
            missing.append("allowlist")
        result[channel] = {
            "configured": enabled,
            "active": enabled and not missing,
            "missing": tuple(missing),
            "allowed": allowed,
        }
    return result
