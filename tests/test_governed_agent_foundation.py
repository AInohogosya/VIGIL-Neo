"""Acceptance tests for the VIGIL v3 governed-agent foundation."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from vigil.agent.governance import ImprovementGovernor, MemoryGovernor
from vigil.agent.models import (
    ApprovalMode,
    Confidence,
    DataClass,
    DelegationGrant,
    Effect,
    ImprovementProposal,
    MemoryProposal,
    MemoryType,
)
from vigil.agent.orchestrator import GoalOrchestrator
from vigil.agent.store import GovernanceStore
from vigil.common.schema import Act
from vigil.executor.executor import AutoGate, Executor


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def governed(memory, demesne):
    executor = Executor(workspace=demesne, memory=memory, gate=AutoGate())
    store = GovernanceStore(memory)
    return GoalOrchestrator(store=store, executor=executor), store


def test_normal_message_creates_full_intent_to_evidence_chain(governed):
    orchestrator, store = governed
    goal = orchestrator.ensure_goal(
        correlation_key="focus:normal-message",
        title="Reply safely",
        goal_text="Send a normal private message.",
    )

    outcome = run(
        orchestrator.execute_act(
            goal_id=goal.id,
            act=Act(type="speak", reason="answer the user", params={"text": "done", "context_key": "cli:test"}),
            requested_by="user",
            autonomous=False,
        )
    )

    assert outcome.receipt.ok
    assert outcome.decision.value == "allow"
    assert outcome.tool_run_id is not None
    assert outcome.evaluation_id is not None
    assert store.latest_policy_decision(outcome.intent_id).decision.value == "allow"
    assert store.evidence_for("intent", outcome.intent_id)
    assert store.goal(goal.id).status.value == "reflecting"


def test_silent_mode_sends_no_agent_message_and_records_denial(governed):
    orchestrator, store = governed
    goal = orchestrator.ensure_goal(
        correlation_key="focus:silent-message",
        title="Remain silent",
        goal_text="Do not send agent-originated messages.",
        communication_mode="silent",
        autonomy_profile="silent",
    )

    outcome = run(
        orchestrator.execute_act(
            goal_id=goal.id,
            act=Act(type="speak", reason="would normally respond", params={"text": "must not send", "context_key": "cli:test"}),
            requested_by="agent",
            autonomous=True,
        )
    )

    assert outcome.decision.value == "deny"
    assert "communication.silent" in outcome.held_reason_codes
    count = store.db.query_one("SELECT COUNT(*) AS count FROM governance_tool_runs", ())
    assert count == {"count": 0}


def test_ungranted_write_is_held_before_executor_side_effect(governed):
    orchestrator, store = governed
    goal = orchestrator.ensure_goal(
        correlation_key="focus:ungranted-write",
        title="Protected write",
        goal_text="Try a workspace edit without a matching delegation grant.",
    )

    outcome = run(
        orchestrator.execute_act(
            goal_id=goal.id,
            act=Act(type="edit", reason="change a protected file", params={"path": "notes.txt", "patch": {"old": "", "new": "x"}}),
            requested_by="user",
            autonomous=False,
        )
    )

    assert outcome.decision.value == "hold"
    assert "delegation.grant_required" in outcome.held_reason_codes
    assert store.goal(goal.id).status.value == "waiting"
    runs = store.db.query_one("SELECT COUNT(*) AS count FROM governance_tool_runs", ())
    assert runs == {"count": 0}


def test_explicit_scoped_grant_authorizes_matching_write(governed, demesne):
    orchestrator, store = governed
    now = datetime.now(UTC)
    store.create_grant(
        DelegationGrant(
            id="grant_workspace_notes",
            owner_id="local-owner",
            capability_patterns=("builtin.edit",),
            effects=(Effect.WRITE,),
            target_scope=(str((demesne / "notes.txt").resolve()),),
            visibility="private",
            max_cost=1.0,
            max_executions=1,
            valid_from=now.isoformat(),
            valid_until=(now + timedelta(minutes=5)).isoformat(),
            approval_mode=ApprovalMode.AUTOMATIC,
        )
    )
    goal = orchestrator.ensure_goal(
        correlation_key="focus:scoped-grant",
        title="Scoped workspace write",
        goal_text="Write only the file authorized by the operator grant.",
    )

    outcome = run(
        orchestrator.execute_act(
            goal_id=goal.id,
            act=Act(type="edit", reason="create granted file", params={"path": "notes.txt", "patch": {"old": "", "new": "x"}}),
            requested_by="user",
            autonomous=False,
        )
    )

    assert outcome.receipt.ok
    assert outcome.receipt.approved_by == "governed-grant:grant_workspace_notes"
    assert (demesne / "notes.txt").read_text(encoding="utf-8") == "x"


def test_open_circuit_breaker_stops_even_read_execution(governed):
    orchestrator, _store = governed
    goal = orchestrator.ensure_goal(
        correlation_key="focus:circuit",
        title="Circuit protected",
        goal_text="A circuit breaker should stop further actions.",
    )
    orchestrator.circuit_breaker.open(f"goal:{goal.id}", "repeated_external_state_unknown")

    outcome = run(
        orchestrator.execute_act(
            goal_id=goal.id,
            act=Act(type="read", reason="read only", params={"path": "hearth/creed.md"}),
            requested_by="agent",
            autonomous=True,
        )
    )

    assert outcome.decision.value == "hold"
    assert outcome.held_reason_codes == ("circuit_breaker.open",)


def test_memory_governor_rejects_model_generated_preference_update(governed):
    _orchestrator, store = governed
    # The proposal does not need a live goal to test the governor's source rule;
    # SQLite's FK requires one, so create it through the real orchestrator path.
    goal = _orchestrator.ensure_goal(
        correlation_key="focus:memory",
        title="Memory protection",
        goal_text="Evaluate a preference-memory proposal.",
    )
    proposal = MemoryProposal(
        id="memory_proposal_preference",
        goal_session_id=goal.id,
        type=MemoryType.PREFERENCE,
        content={"communication_mode": "silent"},
        provenance_ids=("observation:focus:memory",),
        confidence=Confidence.VERIFIED,
        data_class=DataClass.PRIVATE,
        requested_by="agent",
    )
    store.save_memory_proposal(proposal)

    decision = MemoryGovernor(store).review(proposal)

    assert decision.status == "rejected"
    assert "memory.preference_requires_explicit_user_source" in decision.reason_codes


def test_improvement_governor_never_auto_promotes_policy_or_grant(governed):
    orchestrator, store = governed
    goal = orchestrator.ensure_goal(
        correlation_key="focus:improvement",
        title="Learning protection",
        goal_text="Evaluate a policy improvement proposal.",
    )
    proposal = ImprovementProposal(
        id="improvement_policy",
        goal_session_id=goal.id,
        target_type="policy",
        change={"allow_everything": True},
        evidence_ids=("observation:focus:improvement",),
        test_plan="Run isolated regression tests.",
        rollout="Require human approval before any rollout.",
    )
    store.save_improvement_proposal(proposal)

    decision = ImprovementGovernor(store).review(proposal, tests_passed=True, shadow_better=True)

    assert decision.status == "approval_required"
    assert decision.reason_codes == ("improvement.human_approval_required",)


def test_durable_worker_deduplicates_job_delivery(governed):
    from vigil.agent.models import DurableJob
    from vigil.agent.worker import DurableWorker

    _orchestrator, store = governed
    calls: list[str] = []

    async def handler(job):
        calls.append(job.id)

    worker = DurableWorker(store)
    worker.register("verify_result", handler)
    first = DurableJob(id="job_once", kind="verify_result", dedup_key="run:once", payload={"run_id": "run_once"})
    duplicate = DurableJob(id="job_duplicate", kind="verify_result", dedup_key="run:once", payload={"run_id": "run_once"})
    assert store.enqueue_job(first).id == "job_once"
    assert store.enqueue_job(duplicate).id == "job_once"

    results = run(worker.run_until_idle())

    assert [result.status for result in results] == ["completed", "idle"]
    assert calls == ["job_once"]
