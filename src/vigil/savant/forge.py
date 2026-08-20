"""The Forge and branes (Section 15.1): isolated git worktree experiments.

Brane lifecycle: spawn → experiment → verdict → merge (Reckoning) | tombstone.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vigil.common.errors import BraneError
from vigil.common.log import get_logger
from vigil.common.naming import new_id

log = get_logger("forge")


@dataclass
class Brane:
    brane_id: str
    name: str
    worktree: Path
    base_branch: str
    experiment_branch: str
    status: str = "spawned"  # spawned | experimenting | merged | tombstoned

    @property
    def branch(self) -> str:
        return self.experiment_branch

    @property
    def path(self) -> Path:
        return self.worktree

    def describe(self) -> dict[str, Any]:
        return {
            "brane_id": self.brane_id,
            "name": self.name,
            "worktree": str(self.worktree),
            "experiment_branch": self.experiment_branch,
            "status": self.status,
        }


class Forge:
    def __init__(self, repo: Path, branes_root: Path | None = None, branch: str = "main") -> None:
        self.repo = Path(repo)
        self.branch = branch
        self.branes_root = Path(branes_root) if branes_root else self.repo / "branes"
        self.branes_root.mkdir(parents=True, exist_ok=True)
        self._active: dict[str, Brane] = {}

    def spawn(self, name: str) -> Brane:
        """Create an isolated experiment worktree. ``experiment_branch`` is
        created from the current HEAD of ``branch`` and checked out in the
        worktree, leaving the base branch untouched."""
        self._check_repo()
        brane_id = new_id("brane")
        experiment = f"brane/{brane_id}/{name.replace(' ', '-').lower()}"
        worktree = self.branes_root / brane_id
        result = subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "worktree",
                "add",
                "-b",
                experiment,
                str(worktree),
                self.branch,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise BraneError(f"brane spawn failed: {result.stderr[:200]}")
        brane = Brane(
            brane_id=brane_id,
            name=name,
            worktree=worktree,
            base_branch=self.branch,
            experiment_branch=experiment,
        )
        self._active[brane_id] = brane
        log.info("brane %s spawned at %s", brane_id, worktree)
        return brane

    def commit(self, brane: Brane | str, message: str) -> None:
        brane = self._require(brane)
        add_result = subprocess.run(
            ["git", "-C", str(brane.worktree), "add", "-A"], capture_output=True, text=True, timeout=30
        )
        if add_result.returncode != 0:
            raise BraneError(f"brane stage failed: {add_result.stderr[:200]}")
        result = subprocess.run(
            ["git", "-C", str(brane.worktree), "commit", "-m", message],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise BraneError(f"brane commit failed: {result.stderr[:200]}")
        brane.status = "committed"

    def reckoning(self, brane: Brane | str, message: str | None = None) -> None:
        """Merge the brane into the base branch as a chimera commit."""
        brane = self._require(brane)
        result = subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "merge",
                "--no-ff",
                "-m",
                message or f"chimera: {brane.name} (reckoned)",
                brane.experiment_branch,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise BraneError(f"reckoning merge failed: {result.stderr[:200]}")
        self._release(brane)
        brane.status = "merged"
        log.info("brane %s merged into %s", brane.brane_id, self.branch)

    def tombstone(self, brane: Brane | str, reason: str) -> None:
        """Reject the experiment: remove worktree + branch, log the verdict."""
        brane = self._require(brane)
        subprocess.run(
            ["git", "-C", str(self.repo), "worktree", "remove", "--force", str(brane.worktree)],
            capture_output=True,
            timeout=60,
        )
        subprocess.run(
            ["git", "-C", str(self.repo), "branch", "-D", brane.experiment_branch],
            capture_output=True,
            text=True,
            timeout=60,
        )
        brane.status = "tombstoned"
        log.info("brane %s tombstoned: %s", brane.brane_id, reason)

    def _release(self, brane: Brane) -> None:
        self._active.pop(brane.brane_id)
        subprocess.run(
            ["git", "-C", str(self.repo), "worktree", "remove", "--force", str(brane.worktree)],
            capture_output=True,
            timeout=60,
        )
        subprocess.run(
            ["git", "-C", str(self.repo), "branch", "-D", brane.experiment_branch],
            capture_output=True,
            timeout=60,
        )

    def _require(self, brane: Brane | str) -> Brane:
        if isinstance(brane, Brane):
            return brane
        found = self._active.get(brane)
        if found is None:
            raise BraneError(f"no such active brane {brane}")
        return found

    def _check_repo(self) -> None:
        probe = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if probe.returncode != 0:
            raise BraneError(f"{self.repo} is not a git repository; branes need one")


def next_id(prefix: str = "brane") -> str:
    return new_id(prefix)
