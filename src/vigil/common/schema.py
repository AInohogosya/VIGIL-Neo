"""Normative schemas from the specification: SensorEvent, Tick, Urge, Thought, Act, Receipt.

Field names are normative and must match Section 6.2, 8.2, 10.2 exactly.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class PermissionMode(StrEnum):
    """Operator permission modes governing act approval and sandbox strictness."""

    POLICY = "policy"
    AUTO = "auto"
    GOD = "god"


PERMITTED_MODES = {m.value for m in PermissionMode}


@dataclass(slots=True)
class SensorEvent:
    """Unified inbound event (Section 5.2)."""

    source: str
    channel: str
    context_key: str
    timestamp: str
    salience: float
    payload: dict[str, Any] = field(default_factory=dict)
    dedup_key: str = ""
    event_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SensorEvent:
        return cls(**data)


@dataclass(slots=True)
class Tick:
    """Metronome tick (Section 6.2 — field names normative)."""

    tick_id: str
    timestamp: str
    arousal: float
    interval_seconds: float
    pending_events_count: int
    active_obsession: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Urge:
    """Undercurrent output (Section 8.2 — field names normative)."""

    urge_id: str
    source_op: str
    title: str
    salience: float
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Act:
    """An act proposed by the cortex (Section 10.3 — reason is mandatory)."""

    type: str
    reason: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Thought:
    """Structured cortex thought (Section 10.2 — field names normative)."""

    thought: str
    reasoning: str
    acts: list[Act] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "thought": self.thought,
            "reasoning": self.reasoning,
            "acts": [a.to_dict() for a in self.acts],
        }


@dataclass(slots=True)
class Receipt:
    """Execution receipt (Section 11.3)."""

    receipt_id: str
    act: Act | None = None
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    output: str = ""
    duration_ms: int = 0
    diff_hashes: dict[str, str] = field(default_factory=dict)
    risk_class: str = "LOW"
    approved_by: str | None = None
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.act is not None:
            data["act"] = self.act.to_dict()
        return data

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.error

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)


MURMUR_KIND = "murmur"
LOOM_KINDS = frozenset(
    {
        "thought",
        "act",
        "event",
        "setup",
        "deed",
        "urge",
        "obsession_enter",
        "obsession_exit",
        "letter",
        "letter_rejected",
        "sleep",
        "dream",
        "vitals",
        "murmur",
        "identity_link",
        "grudge",
        "brane",
        "tombstone",
    }
)


def validate_act(act: Act) -> None:
    """Reject incomplete, unsafe, or non-concrete action payloads."""
    if not act.reason or not act.reason.strip():
        raise ValueError(f"act of type {act.type!r} is missing the mandatory reason field")
    if act.type not in ACT_TYPES:
        raise ValueError(f"unknown act type {act.type!r}")
    if act.type == "shell":
        command = act.params.get("command")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("shell act requires a non-empty command")
        if "..." in command or "<code>" in command or "complete implementation" in command.lower() or "/* implementation */" in command.lower() or "/* read nvidia nim" in command.lower() or "/* save nvidia nim" in command.lower() or "/* new task details" in command.lower() or "/* full node esm source" in command.lower():
            raise ValueError("shell act contains a code placeholder instead of concrete source")
    if act.type == "coding_edit":
        path = str(act.params.get("path") or "")
        patch = act.params.get("patch")
        if not path or not isinstance(patch, dict) or not isinstance(patch.get("new"), str):
            raise ValueError("coding_edit requires a path and structured patch")
        if not str(act.params.get("engagement_id") or "") or not str(act.params.get("expected_hash") or ""):
            raise ValueError("coding_edit requires engagement_id and expected_hash")
    if act.type == "coding_test" and (
        not str(act.params.get("engagement_id") or "")
        or not str(act.params.get("command_name") or "")
    ):
        raise ValueError("coding_test requires engagement_id and command_name")
    if act.type == "edit":
        path = str(act.params.get("path") or "")
        patch = act.params.get("patch")
        if not path or not patch:
            raise ValueError("edit act requires path and patch")
        patch_text = str(patch.get("new", patch.get("value", ""))) if isinstance(patch, dict) else str(patch)
        structured_replacement = (
            isinstance(patch, dict)
            and isinstance(patch.get("old"), str)
            and bool(patch.get("old"))
            and isinstance(patch.get("new"), str)
            and bool(patch.get("new"))
        )
        source_suffixes = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".py")
        if path.endswith(source_suffixes):
            if path.endswith((".js", ".mjs", ".cjs")) and not isinstance(patch, dict):
                raise ValueError("JavaScript source edit must use a structured object patch")

            markers = ("export ", "import ", "const ", "let ", "function ", "class ", "def ")
            if "..." in patch_text or "<code>" in patch_text or "complete implementation" in patch_text.lower() or "/* implementation */" in patch_text.lower() or "// implementation" in patch_text.lower() or "todo" in patch_text.lower() or "/* read nvidia nim" in patch_text.lower() or "/* save nvidia nim" in patch_text.lower() or "/* new task details" in patch_text.lower() or "/* full node esm source" in patch_text.lower() or (not structured_replacement and not any(marker in patch_text for marker in markers)):
                raise ValueError("source edit must contain concrete code, not a description or placeholder")
            if path.endswith((".js", ".mjs", ".cjs")) and ("require(" in patch_text or "Promise<" in patch_text or ": string" in patch_text or ": void" in patch_text):
                raise ValueError("JavaScript source must use ESM and must not contain TypeScript annotations")
            if path.endswith((".js", ".mjs", ".cjs")) and (patch_text.count("{") != patch_text.count("}") or patch_text.count("(") != patch_text.count(")")):
                raise ValueError("JavaScript source edit has unbalanced delimiters")
            if path.endswith((".js", ".mjs", ".cjs")):
                with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as source_file:
                    source_file.write(patch_text)
                    source_path = source_file.name
                try:
                    node = shutil.which("node")
                    if node is None:
                        raise ValueError("JavaScript syntax checking requires node on PATH")
                    syntax = subprocess.run([node, "--check", source_path], capture_output=True, text=True, timeout=3)
                finally:
                    Path(source_path).unlink(missing_ok=True)
                if syntax.returncode != 0:
                    raise ValueError("JavaScript source edit has invalid syntax")

            if path.endswith((".js", ".mjs", ".cjs")) and "fs.promises" in patch_text and "node:fs" not in patch_text:
                raise ValueError("Node source using fs.promises must import the Node fs module")
            if path.endswith("src/nim.js"):
                required_nim = ("https://integrate.api.nvidia.com/v1/chat/completions", "apiKey", "Authorization", "max_tokens", "choices")
                if any(item not in patch_text for item in required_nim) or "token_limit" in patch_text or "export default" in patch_text:
                    raise ValueError("NVIDIA NIM module must include authenticated chat-completions, max_tokens, and choice-content extraction")

            if path.endswith((".js", ".mjs", ".cjs")) and "export " not in patch_text and not (path.startswith("public/") or "/public/" in path):
                raise ValueError("ESM source edit must export its public API")
ACT_TYPES = frozenset(
    {
        "shell",
        "edit",
        "coding_edit",
        "coding_test",
        "read",
        "remember",
        "spawn_deed",
        "spawn_savant",
        "delegate_specialist",
        "speak",
        "withhold_reply",
        "draft_letter",
        "schedule",
        "sleep",
        "git",
        "kill",
    }
)
