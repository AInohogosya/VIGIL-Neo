"""First-class coding capability manifests and deterministic pre-flight checks."""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vigil.agency.models import CodingManifest
from vigil.agency.store import AgencyStore


class CodingPolicyViolation(PermissionError):
    """A requested coding effect exceeds the user-owned coding manifest."""


class WorktreeInspectionError(RuntimeError):
    """The repository state cannot be measured reliably enough for a coding policy."""


@dataclass(frozen=True, slots=True)
class WorktreeState:
    """Repository-local changes measured against HEAD, including staged work."""

    changed_paths: tuple[str, ...]
    diff_lines: int


_VIGIL_INTERNAL_PATH_PREFIXES = ("hearth/audit/",)


_DEPENDENCY_PATHS = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "poetry.lock",
        "requirements.txt",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
    }
)


def inspect_worktree(workspace: Path) -> WorktreeState:
    """Return a fail-closed snapshot of all working-tree changes.

    ``git diff HEAD`` intentionally includes both index and working-tree changes.
    Untracked files are not part of Git diff output, so their text lines are counted
    explicitly. Git's NUL-delimited porcelain format avoids ambiguous paths with
    whitespace or special characters.
    """

    root = Path(workspace).resolve()
    try:
        status = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "color.ui=false",
                "status",
                "--porcelain=v1",
                "--untracked-files=all",
                "-z",
            ],
            capture_output=True,
            timeout=15,
        )
        diff = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "color.ui=false",
                "diff",
                "--no-ext-diff",
                "--numstat",
                "-z",
                "--no-renames",
                "HEAD",
                "--",
            ],
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WorktreeInspectionError("unable to inspect repository state") from exc

    if status.returncode != 0:
        raise WorktreeInspectionError("workspace is not a readable Git repository")
    if diff.returncode != 0:
        raise WorktreeInspectionError("workspace has no readable Git baseline")

    records = [record for record in status.stdout.split(b"\0") if record]
    changed: list[str] = []
    untracked: list[str] = []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if len(record) < 4 or record[2:3] != b" ":
            raise WorktreeInspectionError("Git returned an unreadable status record")
        xy = record[:2]
        path = _relative_status_path(root, record[3:])
        if not _is_vigil_internal_path(path):
            changed.append(path)
            if xy == b"??":
                untracked.append(path)
        if b"R" in xy or b"C" in xy:
            if index >= len(records):
                raise WorktreeInspectionError("Git returned an incomplete rename status record")
            original_path = _relative_status_path(root, records[index])
            if not _is_vigil_internal_path(original_path):
                changed.append(original_path)
            index += 1

    tracked_lines = 0
    for record in (item for item in diff.stdout.split(b"\0") if item):
        added, separator, remainder = record.partition(b"\t")
        removed, separator, raw_path = remainder.partition(b"\t") if separator else (b"", b"", b"")
        if not separator or not raw_path or added == b"-" or removed == b"-":
            raise WorktreeInspectionError("tracked binary or unreadable diff cannot be included in coding scope")
        path = _relative_status_path(root, raw_path)
        if not _is_vigil_internal_path(path):
            try:
                tracked_lines += int(added) + int(removed)
            except ValueError as exc:
                raise WorktreeInspectionError("Git returned an unreadable diff statistic") from exc
    untracked_lines = sum(_untracked_text_lines(root, path) for path in untracked)
    return WorktreeState(changed_paths=tuple(dict.fromkeys(changed)), diff_lines=tracked_lines + untracked_lines)


def _relative_status_path(root: Path, raw_path: bytes) -> str:
    path = os.fsdecode(raw_path)
    if not path:
        raise WorktreeInspectionError("Git returned an empty changed path")
    candidate = (root / path).resolve()
    if not candidate.is_relative_to(root):
        raise WorktreeInspectionError("Git returned a path outside the workspace")
    return candidate.relative_to(root).as_posix()


def _is_vigil_internal_path(relative_path: str) -> bool:
    return any(relative_path.startswith(prefix) for prefix in _VIGIL_INTERNAL_PATH_PREFIXES)


def _untracked_text_lines(root: Path, relative_path: str) -> int:
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise WorktreeInspectionError("untracked directory or unreadable file cannot be included in coding scope")
    try:
        return len(candidate.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError) as exc:
        raise WorktreeInspectionError("untracked binary or unreadable file cannot be included in coding scope") from exc


class CodingGuard:
    """Validates coding effects before they reach generic edit/shell adapters."""

    def __init__(self, *, store: AgencyStore) -> None:
        self.store = store

    def manifest_for(self, engagement_id: str) -> CodingManifest:
        manifest = self.store.coding_manifest(engagement_id)
        if manifest is None:
            raise CodingPolicyViolation("coding manifest required")
        return manifest

    def validate_edit(self, params: dict[str, Any]) -> Path:
        engagement_id = str(params.get("engagement_id", ""))
        manifest = self.manifest_for(engagement_id)
        target = self._resolve(manifest, str(params.get("path", "")))
        self._validate_path(manifest, target)
        expected_hash = str(params.get("expected_hash", ""))
        actual_hash = self._hash_file(target)
        if not expected_hash or expected_hash != actual_hash:
            raise CodingPolicyViolation("stale edit anchor: file content hash does not match")
        relative_path = target.relative_to(Path(manifest.workspace_root).resolve()).as_posix()
        if relative_path in _DEPENDENCY_PATHS and not manifest.allow_dependency_changes:
            raise CodingPolicyViolation("dependency or lockfile change requires explicit approval")
        state = self._worktree_state(Path(manifest.workspace_root).resolve())
        self._validate_change_budget(manifest, state)
        patch = params.get("patch")
        if not isinstance(patch, dict) or not isinstance(patch.get("old"), str) or not isinstance(patch.get("new"), str):
            raise CodingPolicyViolation("coding edit requires a structured old/new patch")
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if patch["old"] not in current:
            raise CodingPolicyViolation("stale edit anchor: replacement anchor is absent")
        updated = current.replace(patch["old"], patch["new"], 1)
        projected_delta = self._line_changes(current, updated)
        if state.diff_lines + projected_delta > manifest.max_diff_lines:
            raise CodingPolicyViolation("projected diff-line budget exceeded")
        return target

    def command_argv(self, params: dict[str, Any]) -> tuple[Path, tuple[str, ...], float]:
        engagement_id = str(params.get("engagement_id", ""))
        manifest = self.manifest_for(engagement_id)
        name = str(params.get("command_name", ""))
        if name not in manifest.commands:
            raise CodingPolicyViolation("test command is not declared in the coding manifest")
        extra = params.get("args", [])
        if not isinstance(extra, list) or any(not isinstance(item, str) or not item.strip() for item in extra):
            raise CodingPolicyViolation("test command arguments must be a non-empty argv list")
        # Narrowing test targets is allowed, but shell operators, redirection, and
        # interpreter snippets cannot smuggle arbitrary execution into a named command.
        forbidden = (";", "&&", "||", "|", "&", "`", "$(", ">", "<", "\n")
        if any(any(token in item for token in forbidden) for item in extra):
            raise CodingPolicyViolation("test command arguments may not contain shell syntax")
        command = (*manifest.commands[name], *tuple(extra))
        self._validate_change_budget(manifest)
        timeout = float(params.get("timeout", 60.0))
        if timeout <= 0 or timeout > 600:
            raise CodingPolicyViolation("coding test timeout must be between 1 and 600 seconds")
        return Path(manifest.workspace_root).resolve(), command, timeout

    def preflight_review(self, engagement_id: str) -> dict[str, int]:
        manifest = self.manifest_for(engagement_id)
        state = self._worktree_state(Path(manifest.workspace_root).resolve())
        self._validate_change_budget(manifest, state)
        return {"changed_files": len(state.changed_paths), "diff_lines": state.diff_lines}

    @staticmethod
    def _resolve(manifest: CodingManifest, raw_path: str) -> Path:
        if not raw_path.strip():
            raise CodingPolicyViolation("coding edit requires a target path")
        root = Path(manifest.workspace_root).resolve()
        requested = Path(raw_path).expanduser()
        target = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
        if not target.is_relative_to(root):
            raise CodingPolicyViolation("coding edit escapes the authorized workspace")
        return target

    @staticmethod
    def _hash_file(path: Path) -> str:
        content = path.read_bytes() if path.exists() else b""
        return hashlib.sha256(content).hexdigest()

    def _validate_path(self, manifest: CodingManifest, target: Path) -> None:
        root = Path(manifest.workspace_root).resolve()
        relative = target.relative_to(root).as_posix()
        if any(fnmatch.fnmatchcase(relative, pattern) for pattern in manifest.prohibited_paths):
            raise CodingPolicyViolation("coding edit targets a prohibited path")
        if not any(fnmatch.fnmatchcase(relative, pattern) for pattern in manifest.permitted_paths):
            raise CodingPolicyViolation("coding edit targets a path outside the approved scope")

    def _validate_change_budget(self, manifest: CodingManifest, state: WorktreeState | None = None) -> None:
        state = state or self._worktree_state(Path(manifest.workspace_root).resolve())
        if len(state.changed_paths) > manifest.max_changed_files:
            raise CodingPolicyViolation("changed-file budget exceeded")
        if state.diff_lines > manifest.max_diff_lines:
            raise CodingPolicyViolation("diff-line budget exceeded")
        for path in state.changed_paths:
            if path in _DEPENDENCY_PATHS and not manifest.allow_dependency_changes:
                raise CodingPolicyViolation("unapproved dependency change is already present")
            # Existing unrelated dirty files must not be silently absorbed into a
            # coding engagement's scope or completion claim.
            if not any(fnmatch.fnmatchcase(path, pattern) for pattern in manifest.permitted_paths):
                raise CodingPolicyViolation("unrelated dirty file is outside coding scope")

    @staticmethod
    def _worktree_state(root: Path) -> WorktreeState:
        try:
            return inspect_worktree(root)
        except WorktreeInspectionError as exc:
            raise CodingPolicyViolation(str(exc)) from exc

    @staticmethod
    def _line_changes(before: str, after: str) -> int:
        return sum(
            1
            for line in difflib.unified_diff(before.splitlines(), after.splitlines(), n=0)
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        )
