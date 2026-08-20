"""Savants (Section 15.4): specialist sub-processes returning structured distillates.

Distillate schema is explicit — claim, evidence, confidence, caveats — and
transcript-shaped returns are rejected outright (guardrail 6).
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any

from vigil.common.errors import DistillateRejectedError
from vigil.common.log import get_logger
from vigil.common.naming import new_id

log = get_logger("savant")

CHARGE_KINDS = (
    "test_debug",
    "code",
    "refactor",
    "research",
    "memory_audit",
    "letter_draft",
)

# Seven was exposed in earlier VIGIL prompts as the coding sub-agent. Keep it
# as a compatibility alias, but run the actual `code` savant.
SAVANT_KIND_ALIASES = {"seven": "code"}


def normalize_savant_kind(kind: str) -> str:
    """Map public aliases to the validated internal savant kind."""
    normalized = str(kind).strip().lower()
    return SAVANT_KIND_ALIASES.get(normalized, normalized)


def validate_distillate(data: dict[str, Any]) -> dict[str, Any]:
    """Enforce the distilled schema: claim, evidence, confidence, caveats.

    A transcript-shaped return (a list of message turns) is rejected."""
    if not isinstance(data, dict):
        raise DistillateRejectedError(
            f"savant returned {type(data).__name__}, expected a distillate object"
        )
    if "claim" not in data or "evidence" not in data:
        raise DistillateRejectedError("distillate missing normative fields 'claim'/'evidence'")
    if not isinstance(data["claim"], str) or not data["claim"].strip() or len(data["claim"]) > 20000:
        raise DistillateRejectedError("distillate claim must be a non-empty bounded string")
    if not isinstance(data["evidence"], list) or len(data["evidence"]) > 200:
        raise DistillateRejectedError("distillate evidence must be a bounded list")
    if any(not isinstance(item, str) or len(item) > 10000 for item in data["evidence"]):
        raise DistillateRejectedError("distillate evidence items must be strings")
    if "confidence" not in data:
        data["confidence"] = 0.5
    try:
        confidence = float(data["confidence"])
    except (TypeError, ValueError, OverflowError) as exc:
        raise DistillateRejectedError("distillate confidence must be numeric") from exc
    if not math.isfinite(confidence):
        raise DistillateRejectedError("distillate confidence must be finite")
    data["confidence"] = max(0.0, min(1.0, confidence))
    data.setdefault("caveats", [])
    if not isinstance(data["caveats"], list) or any(not isinstance(item, str) for item in data["caveats"]):
        raise DistillateRejectedError("distillate caveats must be a list of strings")

    # Code savants may return bounded file artifacts. They remain data until an
    # executor materializes an explicitly requested target.
    artifacts = data.get("artifacts", [])
    if artifacts is None:
        artifacts = []
    if not isinstance(artifacts, list) or len(artifacts) > 8:
        raise DistillateRejectedError("distillate artifacts must be a bounded list")
    normalized_artifacts: list[dict[str, str]] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise DistillateRejectedError("every artifact must be an object")
        path = artifact.get("path", "")
        content = artifact.get("content", "")
        if not isinstance(path, str) or not path.strip() or len(path) > 1024:
            raise DistillateRejectedError("artifact path must be a bounded non-empty string")
        if not isinstance(content, str) or not content or len(content) > 120_000:
            raise DistillateRejectedError("artifact content must be a bounded non-empty string")
        normalized_artifacts.append({"path": path, "content": content})
    if normalized_artifacts:
        data["artifacts"] = normalized_artifacts
    return dict(data)


class SavantSupervisor:
    """Spawn savants as isolated sub-processes running ``vigil savant``.

    In MVP mode an in-process callable (used by tests and one-shot runs) is
    also supported through the same interface."""

    def __init__(
        self,
        *,
        python: str | None = None,
        executable: str | None = None,
        spawn_timeout: float = 60.0,
        in_process_impl: Any | None = None,
        demesne_root: Path | None = None,
    ) -> None:
        self.python = python or sys.executable
        self.executable = executable
        self.spawn_timeout = spawn_timeout
        self._in_process = in_process_impl
        self._demesne_root = Path(demesne_root) if demesne_root else None
        self._trust: dict[str, dict] = {}

    async def spawn(self, kind: str, charge: str, payload: dict | None = None) -> str:
        """Dispatch a savant; returns the distillate id. Never inherits the
        core's mood."""
        kind = normalize_savant_kind(kind)
        if kind not in CHARGE_KINDS:
            raise DistillateRejectedError(f"unknown savant kind {kind!r}")
        if self._in_process is not None:
            data = self._in_process(kind=kind, charge=charge, payload=payload or {})
            return await self._store_accept(data)
        cmd = [self.python, "-m", "vigil.savant.cli", kind, charge]
        if payload:
            cmd += ["--payload-json", json.dumps(payload, ensure_ascii=False)]
        if self._demesne_root is not None:
            cmd += ["--demesne", str(self._demesne_root)]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(Path(__file__).resolve().parents[3]),
            )
        except OSError as exc:
            raise DistillateRejectedError(
                f"could not start the savant subprocess ({exc}); "
                "ensure the `vigil` package is installed for the current Python"
            ) from exc
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=self.spawn_timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise DistillateRejectedError(f"savant {kind} exceeded {self.spawn_timeout}s") from None
        returncode = getattr(proc, "returncode", 0)
        if returncode != 0:
            detail = stderr_b.decode(errors="replace")[:500]
            raise DistillateRejectedError(f"savant {kind} failed with exit code {returncode}: {detail}")
        try:
            data = json.loads(stdout_b.decode(errors="replace"))
        except json.JSONDecodeError as exc:
            raise DistillateRejectedError(
                "savant returned a non-JSON payload (transcript-shaped?)"
            ) from exc
        return await self._store_accept(data)

    async def _store_accept(self, data: dict[str, Any]) -> str:
        distillate = validate_distillate(data)
        distillate_id = new_id("distillate")
        self._trust[distillate_id] = distillate
        log.info("distillate %s accepted: %s", distillate_id, distillate["claim"][:80])
        return distillate_id

    def fetch(self, distillate_id: str) -> dict[str, Any] | None:
        return self._trust.get(distillate_id)
