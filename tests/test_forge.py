"""Forge (brane lifecycle) tests (Section 15.5)."""

from __future__ import annotations

import shutil
import subprocess

import pytest


def _git_available() -> bool:
    return shutil.which("git") is not None


pytestmark = pytest.mark.skipif(not _git_available(), reason="git is required")


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "vigil@test"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "VIGIL"], check=True, capture_output=True
    )
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "seed"], check=True, capture_output=True
    )
    return repo


class TestForge:
    def test_brane_lifecycle(self, git_repo):
        from vigil.savant.forge import Forge

        forge = Forge(repo=git_repo)
        brane = forge.spawn("experiment-alpha")
        assert brane.branch.startswith("brane/")
        (brane.path / "change.txt").write_text("delta\n", encoding="utf-8")
        forge.commit(brane, "experiment results")
        forge.reckoning(brane.brane_id, message="merging experiment")
        out = subprocess.run(
            ["git", "-C", str(git_repo), "log", "--oneline", "-3"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "merging experiment" in out.stdout

    def test_tombstone_removes_brane(self, git_repo):
        from vigil.savant.forge import Forge

        forge = Forge(repo=git_repo)
        brane = forge.spawn("doomed")
        forge.tombstone(brane.brane_id, "idea superseded")
        assert not brane.path.exists()
