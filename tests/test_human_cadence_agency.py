"""Acceptance tests for VIGIL's durable human-cadence agency layer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vigil.agency.coding import CodingGuard, CodingPolicyViolation
from vigil.agency.communication import CommunicationSteward
from vigil.agency.initiative import InitiativeEngine
from vigil.agency.lifecycle import EngagementLifecycle
from vigil.agency.models import (
    CodingManifest,
    CommunicationClass,
    CommunicationContract,
    EngagementStatus,
    EngagementStep,
    StepStatus,
    WakeCondition,
)
from vigil.agency.store import AgencyStore, ConcurrentEngagementUpdate
from vigil.agent.models import new_domain_id
from vigil.agent.orchestrator import GoalOrchestrator
from vigil.agent.store import GovernanceStore
from vigil.executor.executor import Executor


def _services(memory, demesne: Path):
    governance = GovernanceStore(memory)
    executor = Executor(workspace=demesne, memory=memory)
    orchestrator = GoalOrchestrator(store=governance, executor=executor)
    store = AgencyStore(governance)
    lifecycle = EngagementLifecycle(store=store, orchestrator=orchestrator)
    return store, lifecycle, orchestrator


def _engagement(lifecycle: EngagementLifecycle):
    engagement = lifecycle.create(
        correlation_key=f"test:{new_domain_id('corr')}", title="Bounded work", desired_outcome="A verified bounded result.",
        completion_criteria=("A deterministic check passes.",), origin={"type": "user", "context_key": "cui:test"},
        authorized_scope={"paths": ["src/**"]}, budget={"tool_runs": 3, "model_calls": 2},
        communication_mode="milestones_and_blockers",
    )
    lifecycle.accept(engagement.id)
    lifecycle.plan(
        engagement.id,
        (
            EngagementStep(
                id=new_domain_id("estep"), engagement_id=engagement.id, revision=1, ordinal=0,
                title="Read approved source", kind="inspect", depends_on=(), expected_paths=("src/**",),
                invariants=("No outside workspace access.",), verification={"checks": ["read receipt"]},
                risk_level="low", rollback="none",
            ),
        ),
    )
    return lifecycle.store.engagement(engagement.id)


def test_due_wake_creates_one_initiative_proposal(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    wake = WakeCondition(
        id=new_domain_id("wake"), engagement_id=engagement.id, type="time",
        payload={"at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()},
        dedup_key="due-work",
    )
    store.create_wake_condition(wake)
    engine = InitiativeEngine(store=store, enabled=True)

    first = engine.run_once()
    second = engine.run_once()

    assert len(first) == 1
    assert second == []
    assert len(store.open_initiative_proposals()) == 1


def test_stale_revision_cannot_advance_engagement(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    stale = engagement.revision
    lifecycle.pause(engagement.id)

    with pytest.raises(ConcurrentEngagementUpdate):
        store.transition_engagement(engagement.id, EngagementStatus.PLANNING, expected_revision=stale)


def test_global_autonomy_pause_suppresses_new_proposals(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    store.create_wake_condition(
        WakeCondition(
            id=new_domain_id("wake"), engagement_id=engagement.id, type="time",
            payload={"at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()}, dedup_key="paused-due",
        )
    )
    store.governance.set_preference("local-owner", "agency_paused", True, source="user")
    assert InitiativeEngine(store=store, enabled=True).run_once() == []
    assert store.open_initiative_proposals() == []


def test_unknown_active_step_is_not_retried_after_restart(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    step = lifecycle.next_runnable_step(engagement.id)
    assert step is not None
    lifecycle.activate_step(engagement.id, step.id, idempotency_key="uncertain-operation")

    lifecycle.recover_after_restart()

    recovered_step = store.step(step.id)
    recovered = store.engagement(engagement.id)
    assert recovered_step is not None and recovered_step.status is StepStatus.OUTCOME_UNKNOWN
    assert recovered is not None and recovered.status is EngagementStatus.BLOCKED


def test_silent_contract_and_duplicate_content_do_not_spam(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    steward = CommunicationSteward(store=store, enabled=True)
    silent = CommunicationContract(
        id="contract-silent", owner_id="local-owner", channel="cui", recipient_scope="owner", initiative="silent",
        quiet_hours_start="22:00", quiet_hours_end="08:00", timezone="Asia/Tokyo", minimum_update_interval_minutes=10,
        follow_up_limit=1, urgent_bypass=False, allowed_content=(CommunicationClass.COMPLETION_REPORT.value,),
    )
    store.save_communication_contract(silent)
    assert steward.propose(
        engagement_id=engagement.id, contract_id=silent.id, communication_class=CommunicationClass.COMPLETION_REPORT,
        context_key="cui:test", text="done",
    ) is None

    active = CommunicationContract(
        id="contract-active", owner_id="local-owner", channel="cui", recipient_scope="owner", initiative="all_allowed",
        quiet_hours_start="00:00", quiet_hours_end="00:00", timezone="Asia/Tokyo", minimum_update_interval_minutes=10,
        follow_up_limit=1, urgent_bypass=False, allowed_content=(CommunicationClass.COMPLETION_REPORT.value,),
    )
    store.save_communication_contract(active)
    first = steward.propose(
        engagement_id=engagement.id, contract_id=active.id, communication_class=CommunicationClass.COMPLETION_REPORT,
        context_key="cui:test", text="done",
    )
    second = steward.propose(
        engagement_id=engagement.id, contract_id=active.id, communication_class=CommunicationClass.COMPLETION_REPORT,
        context_key="cui:test", text="done",
    )
    assert first is not None
    assert second is None


def test_coding_guard_rejects_outside_scope_and_stale_anchor(memory, demesne: Path):
    store, lifecycle, _ = _services(memory, demesne)
    engagement = _engagement(lifecycle)
    source = demesne / "src" / "safe.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("def safe():\n    return 1\n", encoding="utf-8")
    manifest = CodingManifest(
        id=new_domain_id("coding"), engagement_id=engagement.id, workspace_root=str(demesne),
        repository_identity="test-repo", branch="main", permitted_paths=("src/**",), prohibited_paths=(".env",),
        commands={"unit": ("pytest", "-q")}, allow_commits=False, allow_dependency_changes=False,
        max_changed_files=3, max_diff_lines=100,
    )
    store.save_coding_manifest(manifest)
    guard = CodingGuard(store=store)

    with pytest.raises(CodingPolicyViolation):
        guard.validate_edit(
            {"engagement_id": engagement.id, "path": "../outside.py", "expected_hash": "x", "patch": {"old": "", "new": "x"}}
        )
    with pytest.raises(CodingPolicyViolation):
        guard.validate_edit(
            {"engagement_id": engagement.id, "path": "src/safe.py", "expected_hash": "stale", "patch": {"old": "return 1", "new": "return 2"}}
        )
