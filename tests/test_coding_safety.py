"""Regression tests for manifest-bound coding safety controls."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from vigil.agency.coding import CodingGuard, CodingPolicyViolation
from vigil.agency.lifecycle import EngagementLifecycle
from vigil.agency.models import CodingManifest, VerificationStatus
from vigil.agency.store import AgencyStore
from vigil.agency.verification import VerificationEngine
from vigil.agent.orchestrator import GoalOrchestrator
from vigil.agent.store import GovernanceStore
from vigil.common.schema import Act
from vigil.executor.executor import AutoGate, Executor


class ManifestStore:
    """Small store adapter for guard-only tests."""

    def __init__(self, manifest: CodingManifest) -> None:
        self.manifest = manifest

    def coding_manifest(self, engagement_id: str) -> CodingManifest:
        assert engagement_id == self.manifest.engagement_id
        return self.manifest


def _git_repo(tmp_path: Path) -> Path:
    workspace = tmp_path / "repo"
    workspace.mkdir()
    commands = (
        ("git", "init", "-q", str(workspace)),
        ("git", "-C", str(workspace), "config", "user.email", "tests@example.invalid"),
        ("git", "-C", str(workspace), "config", "user.name", "VIGIL tests"),
    )
    for command in commands:
        subprocess.run(command, check=True)
    return workspace


def _commit_baseline(workspace: Path, relative_path: str, content: str) -> Path:
    target = workspace / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    subprocess.run(("git", "-C", str(workspace), "add", relative_path), check=True)
    subprocess.run(("git", "-C", str(workspace), "commit", "-qm", "baseline"), check=True)
    return target


def _manifest(workspace: Path, *, max_diff_lines: int = 100) -> CodingManifest:
    return CodingManifest(
        id="coding-safety",
        engagement_id="engagement-safety",
        workspace_root=str(workspace),
        repository_identity="tests",
        branch="main",
        permitted_paths=("src/*.py",),
        prohibited_paths=(),
        commands={"unit": ("pytest", "-q")},
        allow_commits=False,
        allow_dependency_changes=False,
        max_changed_files=2,
        max_diff_lines=max_diff_lines,
    )


def _agency_context(memory, demesne: Path) -> tuple[AgencyStore, str]:
    governance = GovernanceStore(memory)
    executor = Executor(workspace=demesne, memory=memory)
    orchestrator = GoalOrchestrator(store=governance, executor=executor)
    store = AgencyStore(governance)
    lifecycle = EngagementLifecycle(store=store, orchestrator=orchestrator)
    engagement = lifecycle.create(
        correlation_key="test:coding-safety",
        title="Coding safety verification",
        desired_outcome="A bounded code change is verified.",
        completion_criteria=("A deterministic check passes.",),
        origin={"type": "test"},
        authorized_scope={"paths": ["src/*.py"]},
        budget={"tool_runs": 3},
        communication_mode="silent",
    )
    return store, engagement.id


def test_coding_guard_counts_staged_changes_in_diff_budget(tmp_path: Path):
    workspace = _git_repo(tmp_path)
    source = _commit_baseline(workspace, "src/app.py", "before = 1\n" * 20)
    source.write_text("after = 2\n" * 20, encoding="utf-8")
    subprocess.run(("git", "-C", str(workspace), "add", "src/app.py"), check=True)

    guard = CodingGuard(store=ManifestStore(_manifest(workspace, max_diff_lines=5)))

    with pytest.raises(CodingPolicyViolation, match="diff-line budget exceeded"):
        guard.preflight_review("engagement-safety")


def test_coding_edit_still_succeeds_through_manifest_channel(tmp_path: Path, memory):
    workspace = _git_repo(tmp_path)
    source = _commit_baseline(workspace, "src/app.py", "before = 1\n")
    guard = CodingGuard(store=ManifestStore(_manifest(workspace)))
    executor = Executor(workspace=workspace, memory=memory, gate=AutoGate(), coding_guard=guard)
    act = Act(
        type="coding_edit",
        reason="apply the approved source change",
        params={
            "engagement_id": "engagement-safety",
            "path": "src/app.py",
            "expected_hash": guard._hash_file(source),
            "patch": {"old": "before = 1", "new": "after = 2"},
        },
    )

    receipt = asyncio.run(executor.execute(act))

    assert receipt.ok
    assert source.read_text(encoding="utf-8") == "after = 2\n"


@pytest.mark.parametrize(
    ("act_type", "params"),
    (
        ("edit", {"path": "src/app.py", "patch": {"old": "before", "new": "after"}}),
        ("shell", {"command": "echo harmless"}),
        ("git", {"op": "add src/app.py"}),
        ("spawn_savant", {"kind": "code", "payload": {"path": "src/app.py"}}),
    ),
)
def test_coding_policy_blocks_generic_mutation_channels(demesne: Path, memory, act_type: str, params: dict):
    executor = Executor(workspace=demesne, memory=memory, gate=AutoGate(), coding_guard=object())

    receipt = asyncio.run(executor.execute(Act(type=act_type, reason="attempt a generic code change", params=params)))

    assert not receipt.ok
    assert "PermissionError" in receipt.error
    assert "coding policy is active" in receipt.error


def test_coding_review_blocks_non_git_workspace(demesne: Path, memory):
    store, engagement_id = _agency_context(memory, demesne)

    review = VerificationEngine(store=store).coding_review(
        engagement_id=engagement_id,
        workspace=demesne / "not-a-repository",
        expected_paths=("src/*.py",),
        max_changed_files=1,
        max_diff_lines=1,
        evidence_ids=("evidence:test",),
        test_checks=[{"name": "unit", "status": "passed"}],
    )

    assert review.status is VerificationStatus.BLOCKED
    assert review.checks[0]["name"] == "git_review"
    assert review.checks[0]["status"] == "blocked"


def test_coding_review_counts_staged_changes_and_honors_globs(tmp_path: Path, demesne: Path, memory):
    workspace = _git_repo(tmp_path)
    source = _commit_baseline(workspace, "src/app.py", "before = 1\n")
    source.write_text("after = 2\n", encoding="utf-8")
    subprocess.run(("git", "-C", str(workspace), "add", "src/app.py"), check=True)
    store, engagement_id = _agency_context(memory, demesne)

    review = VerificationEngine(store=store).coding_review(
        engagement_id=engagement_id,
        workspace=workspace,
        expected_paths=("src/*.py",),
        max_changed_files=1,
        max_diff_lines=2,
        evidence_ids=("evidence:test",),
        test_checks=[{"name": "unit", "status": "passed"}],
    )

    assert review.status is VerificationStatus.VERIFIED
    line_budget = next(check for check in review.checks if check["name"] == "diff_line_budget")
    assert line_budget["detail"]["diff_lines"] == 2
