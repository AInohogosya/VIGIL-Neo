"""First-class coding capability manifests and deterministic pre-flight checks."""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import subprocess
from pathlib import Path
from typing import Any

from vigil.agency.models import CodingManifest
from vigil.agency.store import AgencyStore


class CodingPolicyViolation(PermissionError):
    """A requested coding effect exceeds the user-owned coding manifest."""


_DEPENDENCY_PATHS = frozenset(
    {
        "pyproject.toml", "uv.lock", "poetry.lock", "requirements.txt", "package.json", "package-lock.json",
        "pnpm-lock.yaml", "yarn.lock", "Cargo.toml", "Cargo.lock", "go.mod", "go.sum",
    }
)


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
        if target.relative_to(Path(manifest.workspace_root).resolve()).as_posix() in _DEPENDENCY_PATHS and not manifest.allow_dependency_changes:
            raise CodingPolicyViolation("dependency or lockfile change requires explicit approval")
        self._validate_change_budget(manifest)
        patch = params.get("patch")
        if not isinstance(patch, dict) or not isinstance(patch.get("old"), str) or not isinstance(patch.get("new"), str):
            raise CodingPolicyViolation("coding edit requires a structured old/new patch")
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if patch["old"] not in current:
            raise CodingPolicyViolation("stale edit anchor: replacement anchor is absent")
        updated = current.replace(patch["old"], patch["new"], 1)
        projected_delta = self._line_changes(current, updated)
        root = Path(manifest.workspace_root).resolve()
        if self._diff_lines(root) + projected_delta > manifest.max_diff_lines:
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
        forbidden = (";", "&&", "||", "|", "&", "`", "$(`", ">", "<", "\n")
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
        self._validate_change_budget(manifest)
        root = Path(manifest.workspace_root).resolve()
        changed = self._changed_paths(root)
        return {"changed_files": len(changed), "diff_lines": self._diff_lines(root)}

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
        if any(fnmatch.fnmatch(relative, pattern) for pattern in manifest.prohibited_paths):
            raise CodingPolicyViolation("coding edit targets a prohibited path")
        if not any(fnmatch.fnmatch(relative, pattern) for pattern in manifest.permitted_paths):
            raise CodingPolicyViolation("coding edit targets a path outside the approved scope")

    def _validate_change_budget(self, manifest: CodingManifest) -> None:
        root = Path(manifest.workspace_root).resolve()
        changed = self._changed_paths(root)
        if len(changed) > manifest.max_changed_files:
            raise CodingPolicyViolation("changed-file budget exceeded")
        if self._diff_lines(root) > manifest.max_diff_lines:
            raise CodingPolicyViolation("diff-line budget exceeded")
        for path in changed:
            if path in _DEPENDENCY_PATHS and not manifest.allow_dependency_changes:
                raise CodingPolicyViolation("unapproved dependency change is already present")
            # Existing unrelated dirty files must not be silently absorbed into a
            # coding engagement's scope or completion claim.
            if not any(fnmatch.fnmatch(path, pattern) for pattern in manifest.permitted_paths):
                raise CodingPolicyViolation("unrelated dirty file is outside coding scope")

    @staticmethod
    def _changed_paths(root: Path) -> list[str]:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=15
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CodingPolicyViolation("unable to inspect repository status") from exc
        if result.returncode != 0:
            raise CodingPolicyViolation("workspace is not a readable Git repository")
        return [line[3:] for line in result.stdout.splitlines() if len(line) >= 4]

    @staticmethod
    def _diff_lines(root: Path) -> int:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "diff", "--no-ext-diff", "--unified=0"],
                capture_output=True, text=True, timeout=15,
            )
            status = subprocess.run(
                ["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=15
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CodingPolicyViolation("unable to inspect repository diff") from exc
        if result.returncode not in (0, 1) or status.returncode != 0:
            raise CodingPolicyViolation("unable to inspect repository diff")
        tracked = sum(
            1 for line in result.stdout.splitlines()
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        )
        untracked = 0
        for row in status.stdout.splitlines():
            if not row.startswith("?? "):
                continue
            candidate = root / row[3:]
            try:
                untracked += len(candidate.read_text(encoding="utf-8").splitlines())
            except (OSError, UnicodeDecodeError):
                raise CodingPolicyViolation("untracked binary or unreadable file cannot be included in coding scope") from None
        return tracked + untracked

    @staticmethod
    def _line_changes(before: str, after: str) -> int:
        return sum(
            1 for line in difflib.unified_diff(before.splitlines(), after.splitlines(), n=0)
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        )
