"""Read-only bridge to the checked-in ai-provider-kit catalog."""
from __future__ import annotations

import json
import logging
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def providers() -> list[dict[str, Any]]:
    """Return the provider catalog used by the bundled ai-kit CLI."""
    kit = Path(__file__).resolve().parents[3] / "ai-provider-kit"
    command = ["node", str(kit / "src" / "index.js"), "list", "--json"]
    try:
        result = subprocess.run(
            command,
            cwd=kit,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        log.warning(
            "provider catalog unavailable (is Node.js installed and on PATH?) "
            "- falling back to built-in secret fields",
            exc_info=True,
        )
        return []
    return [
        {
            "id": item.get("id", ""),
            "name": item.get("name", item.get("id", "")),
            "apiStyle": item.get("apiStyle", "unknown"),
            "baseUrl": item.get("baseUrl"),
            "envVars": item.get("envVars", []),
            "docs": item.get("docs"),
        }
        for item in data
        if item.get("id")
    ]


def secret_key(provider_id: str, env_var: str) -> str:
    """Return the encrypted-vault key for a provider environment value."""
    legacy_keys = {
        ("openai", "OPENAI_API_KEY"): "openai:api_key",
        ("anthropic", "ANTHROPIC_API_KEY"): "anthropic:api_key",
        ("nvidia-nim", "NVIDIA_API_KEY"): "nim:api_key",
        ("mistral", "MISTRAL_API_KEY"): "mistral:api_key",
        ("openrouter", "OPENROUTER_API_KEY"): "openrouter:api_key",
    }
    return legacy_keys.get((provider_id, env_var), provider_id + ":" + env_var.lower())


def secret_fields() -> list[dict[str, Any]]:
    """Build dashboard credential fields directly from the CLI catalog."""
    fields: list[dict[str, Any]] = []
    for provider in providers():
        provider_id = str(provider["id"])
        provider_name = str(provider["name"])
        for raw_env_var in provider.get("envVars", []):
            env_var = str(raw_env_var)
            upper = env_var.upper()
            sensitive = any(
                token in upper
                for token in ("KEY", "TOKEN", "SECRET", "PAT")
            )
            fields.append(
                {
                    "key": secret_key(provider_id, env_var),
                    "label": provider_name + " / " + env_var,
                    "secret": sensitive,
                    "provider": provider_id,
                    "providerName": provider_name,
                    "envVar": env_var,
                }
            )
    return fields


def models(
    provider_id: str,
    secret_values: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch models through the kit CLI using one-shot environment injection."""
    kit = Path(__file__).resolve().parents[3] / "ai-provider-kit"
    env = None
    if secret_values:
        import os

        env = os.environ.copy()
        env.update({key: value for key, value in secret_values.items() if value})
    command = [
        "node",
        str(kit / "src" / "index.js"),
        "models",
        provider_id,
        "--json",
        "--yes",
    ]
    try:
        result = subprocess.run(
            command,
            cwd=kit,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            env=env,
        )
        payload = json.loads(result.stdout)
        return [
            {"provider": provider_id, "model": str(model), "tier": "unknown"}
            for model in payload.get("models", [])
        ]
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []
