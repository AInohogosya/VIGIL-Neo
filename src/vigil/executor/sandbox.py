"""Sandboxed act execution (Section 11)."""

from __future__ import annotations

import asyncio
import math
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, TypeAlias

from vigil.common.log import get_logger
from vigil.common.redact import redact
from vigil.executor.audit import AuditTrail

log = get_logger("executor")

DESTRUCTIVE = re.compile(
    r"(rm\s+-rf\s+/?\s*$|mkfs|dd\s+if=/dev/zero|:\(\)\s*\{.*\};|chown\s+.*-R|mv\s+.*/\s+/)",
    re.IGNORECASE,
)

ALLOWED_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "USER", "SHELL", "TERM", "VIRTUAL_ENV")


class SandboxError(RuntimeError):
    pass


class Sandbox:
    """Restricted shell execution: sanitized environment, mandatory timeout,
    workspace confinement, destructive-pattern rejection."""

    def __init__(self, workspace: Path, timeout: float = 30.0, network_deny: bool = True) -> None:
        self.workspace = Path(workspace).resolve()
        self.timeout = timeout
        self.network_deny = network_deny
        self.allow_destructive = False
        self.allow_chaining = False
        self.allow_workspace_escape = False
        # Operator-managed additional work areas: (path, "ro"|"rw") pairs.
        self._work_areas: tuple[tuple[Path, str], ...] = ()

    def set_work_areas(self, areas: Any) -> None:
        """Replace the operator-managed work areas used for confinement."""
        clean: list[tuple[Path, str]] = []
        for entry in areas or ():
            path, mode = entry
            clean.append((Path(path).resolve(), str(mode)))
        self._work_areas = tuple(clean)

    def area_mode_for(self, target: Path) -> str | None:
        """The registered work-area mode governing ``target``, if any."""
        try:
            resolved = Path(target).resolve()
        except OSError:  # pragma: no cover - unresolvable paths stay outside
            return None
        best: tuple[int, str] | None = None
        for path, mode in self._work_areas:
            if resolved == path or resolved.is_relative_to(path):
                length = len(path.parts)
                if best is None or length > best[0]:
                    best = (length, mode)
        return best[1] if best else None

    def confined(self, target: Path) -> bool:
        """True when ``target`` is the workspace, inside it, or inside a
        registered work area."""
        try:
            resolved = Path(target).resolve()
        except OSError:
            return False
        if resolved == self.workspace or resolved.is_relative_to(self.workspace):
            return True
        return self.area_mode_for(resolved) is not None

    def apply_overrides(self, overrides: dict[str, Any]) -> None:
        if "network_deny" in overrides:
            self.network_deny = bool(overrides["network_deny"])
        if "timeout_seconds" in overrides:
            value = float(overrides["timeout_seconds"])
            if value <= 0 or not math.isfinite(value):
                raise SandboxError("timeout_seconds must be a finite positive number")
            self.timeout = value
        if "allow_destructive" in overrides:
            self.allow_destructive = bool(overrides["allow_destructive"])
        if "allow_chaining" in overrides:
            self.allow_chaining = bool(overrides["allow_chaining"])
        if "allow_workspace_escape" in overrides:
            self.allow_workspace_escape = bool(overrides["allow_workspace_escape"])

    def _validate_command(self, command: str, cwd: Path) -> None:
        if DESTRUCTIVE.search(command) and not self.allow_destructive:
            raise SandboxError("destructive command pattern rejected")
        if not self.allow_chaining and (
            "$(" in command
            or "`" in command
            or ";" in command
            or "&&" in command
            or "||" in command
            or "|" in command
            or "&" in command
            or "\n" in command
            or ">" in command
            or "<" in command
        ):
            raise SandboxError("command chaining is not allowed in the sandbox")
        if not self.allow_workspace_escape and not self.confined(cwd):
            raise SandboxError(f"cwd {cwd} is outside the workspace")

    def validate(self, command: str, cwd: Path | None = None) -> None:
        """Pre-flight safety check, run before any approval gate."""
        self._validate_command(command, cwd or self.workspace)

    def _env(self, extra: dict[str, str] | None) -> dict[str, str]:
        env: dict[str, str] = {}
        for key in ALLOWED_ENV:
            if os.environ.get(key):
                env[key] = os.environ[key]
        env.update(extra or {})
        node_paths: list[str] = []
        if node := shutil.which("node"):
            node_paths.append(str(Path(node).resolve().parent))
        else:
            home = Path.home()
            version_dirs = sorted(
                (home / ".nvm" / "versions" / "node").glob("v*"),
                key=lambda path: path.name,
            )
            for candidate in (
                home / ".local" / "bin",
                home / ".nodebrew" / "current" / "bin",
                home / ".volta" / "bin",
            ):
                if (candidate / "node").is_file():
                    node_paths.append(str(candidate))
            if version_dirs and (version_dirs[-1] / "bin" / "node").is_file():
                node_paths.append(str(version_dirs[-1] / "bin"))

        if node_paths:
            env["PATH"] = os.pathsep.join(node_paths + [env.get("PATH", "")])

        if self.network_deny:
            env["VIGIL_SANDBOX_NETWORK_DENIED"] = "1"
            env["NO_PROXY"] = "*"
            env["no_proxy"] = "*"
        return env

    async def run_argv(
        self,
        argv: tuple[str, ...],
        cwd: Path | None = None,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> tuple[int, str, str, int]:
        """Run a prevalidated argv without reparsing it as a shell string."""
        if not argv or any(not isinstance(item, str) or not item.strip() for item in argv):
            raise SandboxError("argv must contain non-empty string arguments")
        cwd = (cwd or self.workspace).resolve()
        if not self.allow_workspace_escape and not self.confined(cwd):
            raise SandboxError(f"cwd {cwd} is outside the workspace")
        timeout = timeout or self.timeout
        start = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=self._env(env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            self._terminate_process_group(proc)
            await proc.wait()
            duration = int((time.monotonic() - start) * 1000)
            return 124, "", f"timed out after {timeout}s", duration
        duration = int((time.monotonic() - start) * 1000)
        return proc.returncode or 0, stdout_b.decode(errors="replace"), stderr_b.decode(errors="replace"), duration

    async def run(
        self,
        command: str,
        cwd: Path | None = None,
        timeout: float | None = None,
        env: dict[str, str] | None = None,
    ) -> tuple[int, str, str, int]:
        cwd = (cwd or self.workspace).resolve()
        self._validate_command(command, cwd)
        timeout = timeout or self.timeout
        start = time.monotonic()
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=cwd,
            env=self._env(env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            self._terminate_process_group(proc)
            await proc.wait()
            duration = int((time.monotonic() - start) * 1000)
            return 124, "", f"timed out after {timeout}s", duration
        duration = int((time.monotonic() - start) * 1000)
        return (
            proc.returncode or 0,
            stdout_b.decode(errors="replace"),
            stderr_b.decode(errors="replace"),
            duration,
        )

    @staticmethod
    def _terminate_process_group(proc: asyncio.subprocess.Process) -> None:
        try:
            group_id = os.getpgid(proc.pid)
        except ProcessLookupError:
            group_id = None
        try:
            if group_id is not None:
                os.killpg(group_id, signal.SIGKILL)
            else:
                proc.kill()
        except ProcessLookupError:
            pass
        finally:
            proc.kill()


EditPatch: TypeAlias = str | dict[str, str]


def apply_edit(file_path: Path, patch: EditPatch, *, workspace: Path) -> str:
    """Apply a unified diff or {old,new} replacement to a file inside the workspace."""
    target = (
        (workspace / file_path).resolve() if not file_path.is_absolute() else file_path.resolve()
    )
    if not target.is_relative_to(workspace.resolve()):
        raise SandboxError(f"edit target {target} escapes the workspace")
    audit = AuditTrail(workspace)
    before = target.read_bytes() if target.exists() else b""
    content = before.decode("utf-8")
    if isinstance(patch, str) and ("--- " in patch and "+++ " in patch):
        diff_paths = _extract_paths(patch, target.name)
        for p in diff_paths:
            resolved = (workspace / p).resolve() if not Path(p).is_absolute() else Path(p).resolve()
            if not resolved.is_relative_to(workspace.resolve()):
                raise SandboxError(f"diff touches {p} outside the workspace")
        stage = target.parent / f".{target.name}.vigil-patch"
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = subprocess.run(
                ["patch", "-p0", "-d", str(workspace), "-o", str(stage)],
                input=patch,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode != 0:
                raise SandboxError(f"patch failed: {redact(result.stderr)[:400]}")
            audit.replace_if_unchanged(target, before, stage.read_bytes(), operation="unified_diff")
            return redact(result.stdout)
        finally:
            stage.unlink(missing_ok=True)
    # dict-style replacement: params {"old": ..., "new": ...}
    if isinstance(patch, dict):
        old, new = patch.get("old", ""), patch.get("new", "")
        if old not in content:
            raise SandboxError("replacement anchor not found in target file")
        updated = content.replace(old, new, 1).encode("utf-8")
        audit.replace_if_unchanged(target, before, updated, operation="replacement")
        return "replaced one occurrence"
    raise SandboxError("unsupported patch format; expected unified diff or {old,new}")


def _extract_paths(patch: str, fallback: str) -> list[str]:
    paths: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++ "):
            paths.append(line[4:].strip())
    return paths or [fallback]
