"""Tool registry — the acts VIGIL may use, grouped by operator capability.

The operator chooses which tools VIGIL may use (shell commands, file edits,
messaging, …) per surface. Every act type has metadata here so the CUI and
localhost dashboard can render a consistent capability picker, and so the
executor can refuse acts that are disabled by the operator's policy.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from vigil.common.schema import ACT_TYPES

# Capability groups. These are the coarse switches the operator understands:
#   system     — run shell commands, version control, background-deed control
#   files      — read and edit files inside the Demesne workspace
#   messaging  — send messages and letters to people or channels
#   memory     — write experiences into long-term memory
#   cognition  — schedule, spawn savants and background deeds
TOOL_GROUPS: dict[str, str] = {
    "shell": "system",
    "git": "system",
    "kill": "system",
    "coding_test": "system",
    "read": "files",
    "edit": "files",
    "coding_edit": "files",
    "speak": "messaging",
    "draft_letter": "messaging",
    "withhold_reply": "messaging",
    "remember": "memory",
    "schedule": "cognition",
    "spawn_savant": "cognition",
    "delegate_specialist": "cognition",
    "spawn_deed": "cognition",
    "sleep": "cognition",
}

TOOL_LABELS: dict[str, str] = {
    "shell": "shell commands",
    "git": "version control",
    "kill": "cancel background work",
    "read": "read files",
    "edit": "edit files",
    "coding_edit": "apply code changes",
    "coding_test": "run declared tests",
    "speak": "send messages",
    "draft_letter": "send letters",
    "remember": "remember experiences",
    "schedule": "schedule tasks",
    "spawn_savant": "spawn savants",
    "delegate_specialist": "delegate to specialist",
    "spawn_deed": "spawn background work",
    "sleep": "sleep now",
    "withhold_reply": "stay silent",
}

TOOL_DESCRIPTIONS: dict[str, str] = {
    "shell": "execute shell commands in the workspace",
    "git": "run git operations (status, log, add, commit, …)",
    "kill": "terminate a running background deed",
    "read": "read files inside the workspace",
    "edit": "create and modify files inside the workspace",
    "coding_edit": "apply reviewed code changes inside a coding engagement",
    "coding_test": "run verification commands declared in the coding manifest",
    "speak": "reply through the active channel",
    "draft_letter": "compose and send a Threshold letter",
    "remember": "persist a fact or experience to memory",
    "schedule": "register a delayed task (vow)",
    "spawn_savant": "dispatch a specialist savant agent",
    "delegate_specialist": "run a bounded VIGIL product specialist task",
    "spawn_deed": "start a background execution task",
    "sleep": "start VIGIL's sleep/consolidation cycle",
    "withhold_reply": "deliberately not answer an inbound message",
}

GROUP_LABELS: dict[str, str] = {
    "system": "system access",
    "files": "file work",
    "messaging": "messaging",
    "memory": "memory",
    "cognition": "cognition",
}


def tool_catalog() -> list[dict[str, Any]]:
    """Return metadata for every act type, sorted by group then type."""
    catalog = [
        {
            "type": act_type,
            "label": TOOL_LABELS.get(act_type, act_type),
            "description": TOOL_DESCRIPTIONS.get(act_type, ""),
            "group": TOOL_GROUPS.get(act_type, "cognition"),
        }
        for act_type in ACT_TYPES
    ]
    return sorted(catalog, key=lambda item: (item["group"], item["type"]))


def normalize_tools(enabled: Any) -> set[str]:
    """Coerce a raw list to a validated set of act types.

    Unknown names are dropped; names are normalized to the canonical act type.
    A value of ``None`` keeps every tool enabled (backwards compatible).
    """
    if enabled is None:
        return set(ACT_TYPES)
    if isinstance(enabled, str):
        enabled = [enabled]
    if not isinstance(enabled, Iterable):
        raise ValueError("tools.enabled must be a list of act types")
    tools: set[str] = set()
    for name in enabled:
        name = str(name).strip()
        if name in ACT_TYPES:
            tools.add(name)
    return tools


def valid_tool_name(name: str) -> bool:
    return str(name).strip() in ACT_TYPES


def tool_options() -> list[tuple[str, str]]:
    """CUI picker rows: (tool type, label)."""
    return [(item["type"], item["label"]) for item in tool_catalog()]


def tools_summary(enabled: set[str]) -> str:
    """Compact terminal summary of the enabled tools, grouped."""
    if not enabled:
        return "no tools enabled — VIGIL cannot act"
    groups: dict[str, list[str]] = {}
    for item in tool_catalog():
        if item["type"] in enabled:
            groups.setdefault(GROUP_LABELS.get(item["group"], item["group"]), []).append(
                item["label"]
            )
    return " · ".join(
        f"{group}: {', '.join(labels)}" for group, labels in sorted(groups.items())
    )
