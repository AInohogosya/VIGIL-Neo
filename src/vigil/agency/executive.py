"""Bounded executive activation for an Engagement."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from vigil.agency.communication import CommunicationSteward
from vigil.agency.lifecycle import EngagementLifecycle
from vigil.agency.models import (
    CommunicationClass,
    EngagementStatus,
    InitiativeProposal,
    ProposalStatus,
    StepStatus,
    VerificationStatus,
    WakeCondition,
)
from vigil.agency.store import AgencyStore, future_iso
from vigil.agency.verification import VerificationEngine
from vigil.agent.models import Decision, new_domain_id, stable_digest
from vigil.agent.orchestrator import GoalOrchestrator
from vigil.common.schema import Act


class ExecutiveController:
    """Advance one proposal through a bounded, governed activation.

    The controller owns no blanket authority.  Its model call may propose the
    next action, but each action is still created as an Intent and evaluated by
    the existing PolicyEngine before the Executor is reached.
    """

    def __init__(
        self,
        *,
        store: AgencyStore,
        lifecycle: EngagementLifecycle,
        orchestrator: GoalOrchestrator,
        cortex: Any,
        verification: VerificationEngine,
        communication: CommunicationSteward | None = None,
        max_actions: int = 6,
        max_model_rounds: int = 4,
        max_seconds: int = 300,
    ) -> None:
        self.store = store
        self.lifecycle = lifecycle
        self.orchestrator = orchestrator
        self.cortex = cortex
        self.verification = verification
        self.communication = communication
        self.max_actions = max_actions
        self.max_model_rounds = max_model_rounds
        self.max_seconds = max_seconds

    async def activate(self, proposal_id: str) -> dict[str, Any]:
        if self.store.autonomy_paused("local-owner"):
            return {"status": "suppressed", "reason": "autonomy_paused"}
        proposal = self.store.proposal(proposal_id)
        if proposal is None or proposal.status is not ProposalStatus.OPEN:
            return {"status": "ignored", "reason": "proposal_not_open"}
        engagement = self.store.engagement(proposal.engagement_id)
        if engagement is None or engagement.status in {
            EngagementStatus.PAUSED, EngagementStatus.COMPLETED,
            EngagementStatus.ABANDONED, EngagementStatus.FAILED,
        }:
            self.store.set_proposal_status(proposal_id, ProposalStatus.SUPPRESSED)
            return {"status": "suppressed", "reason": "engagement_not_runnable"}
        holder = new_domain_id("lease")
        lease = self.store.acquire_attention_lease(engagement.id, holder, engagement.revision, future_iso(self.max_seconds))
        if lease is None:
            return {"status": "deferred", "reason": "attention_lease_held"}
        try:
            return await asyncio.wait_for(self._activate_locked(proposal), timeout=self.max_seconds)
        except TimeoutError:
            return {"status": "deferred", "reason": "activation_timeout"}
        finally:
            self.store.release_attention_lease(engagement.id, holder)

    async def _activate_locked(self, proposal: InitiativeProposal) -> dict[str, Any]:
        engagement = self.store.engagement(proposal.engagement_id)
        assert engagement is not None
        if engagement.status in {EngagementStatus.WAITING, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL}:
            engagement = self.lifecycle.resume(engagement.id)
        step = self.lifecycle.next_runnable_step(engagement.id)
        if step is None:
            return self._verify_or_yield(proposal, engagement.id)
        try:
            thought = await self.cortex.think(self._prompt(engagement, step, proposal))
        except Exception as exc:  # noqa: BLE001
            self.lifecycle.checkpoint_step(
                engagement.id, step.id, status=StepStatus.BLOCKED, evidence_ids=(),
                summary=f"Cortex next-step proposal failed: {type(exc).__name__}",
                wake=WakeCondition(
                    id=new_domain_id("wake"), engagement_id=engagement.id, type="time",
                    payload={"at": future_iso(300), "urgency": 0.4}, not_before=future_iso(300), dedup_key=f"cortex_retry:{step.id}",
                ),
            )
            return {"status": "blocked", "reason": "model_failure"}
        if isinstance(thought, str):
            self.lifecycle.checkpoint_step(
                engagement.id, step.id, status=StepStatus.BLOCKED, evidence_ids=(),
                summary="Cortex output was not a valid structured action proposal.",
            )
            return {"status": "blocked", "reason": "invalid_model_output"}
        acts = list(thought.acts)[: self.max_actions]
        if not acts:
            self.lifecycle.checkpoint_step(
                engagement.id, step.id, status=StepStatus.BLOCKED, evidence_ids=(),
                summary="No next action was proposed; an explicit human decision may be required.",
            )
            return {"status": "blocked", "reason": "no_action"}
        results: list[dict[str, Any]] = []
        for act in acts:
            result = await self._execute_step_act(engagement.id, step.id, proposal, act)
            results.append(result)
            if result["status"] != "completed":
                break
            # A plan step is deliberately single-effect by default.  A model
            # cannot turn one planned step into an unbounded edit/test loop.
            break
        self.store.set_proposal_status(proposal.id, ProposalStatus.CONSUMED)
        return {"status": "activated", "engagement_id": engagement.id, "step_id": step.id, "results": results}

    async def _execute_step_act(
        self,
        engagement_id: str,
        step_id: str,
        proposal: InitiativeProposal,
        act: Act,
    ) -> dict[str, Any]:
        idempotency = stable_digest({"step": step_id, "proposal": proposal.id, "act": act.to_dict()})
        self.lifecycle.activate_step(engagement_id, step_id, idempotency_key=idempotency)
        engagement = self.store.engagement(engagement_id)
        assert engagement is not None
        result = await self.orchestrator.execute_act(
            goal_id=engagement.goal_session_id, act=act, requested_by="agent", autonomous=True,
            engagement_id=engagement_id, initiative_proposal_id=proposal.id,
            wake_condition_id=proposal.wake_condition_id,
        )
        evidence = (result.tool_run_id,) if result.tool_run_id else ()
        if result.decision is not Decision.ALLOW:
            self.lifecycle.checkpoint_step(
                engagement_id, step_id, status=StepStatus.BLOCKED, evidence_ids=evidence,
                summary=f"Policy held action: {', '.join(result.held_reason_codes) or result.decision.value}",
            )
            self.lifecycle.transition(engagement_id, EngagementStatus.NEEDS_APPROVAL, force=True)
            return {"status": "held", "intent_id": result.intent_id, "reasons": result.held_reason_codes}
        if result.receipt.ok:
            self.store.consume_budget(engagement_id, "tool_runs", 1.0)
            self.lifecycle.checkpoint_step(
                engagement_id, step_id, status=StepStatus.COMPLETED, evidence_ids=evidence,
                summary="Governed action completed with an executor receipt.",
            )
            return {"status": "completed", "intent_id": result.intent_id, "tool_run_id": result.tool_run_id}
        self.lifecycle.checkpoint_step(
            engagement_id, step_id, status=StepStatus.FAILED, evidence_ids=evidence,
            summary=f"Executor receipt failed: {result.receipt.error or result.receipt.exit_code}",
        )
        return {"status": "failed", "intent_id": result.intent_id, "tool_run_id": result.tool_run_id}

    def _verify_or_yield(self, proposal: InitiativeProposal, engagement_id: str) -> dict[str, Any]:
        engagement = self.store.engagement(engagement_id)
        assert engagement is not None
        steps = self.store.steps(engagement_id)
        if not steps:
            self.store.set_proposal_status(proposal.id, ProposalStatus.SUPPRESSED)
            return {"status": "deferred", "reason": "plan_required"}
        if any(step.status in {StepStatus.ACTIVE, StepStatus.PENDING, StepStatus.BLOCKED, StepStatus.OUTCOME_UNKNOWN} for step in steps):
            self.store.set_proposal_status(proposal.id, ProposalStatus.CONSUMED)
            return {"status": "deferred", "reason": "step_not_ready"}
        evidence = tuple(
            evidence_id for step in steps for evidence_id in step.result_evidence_ids
        )
        evaluation = self.verification.evaluate(
            engagement_id=engagement_id, claim=engagement.desired_outcome,
            checks=[{"name": "all_plan_steps", "status": "passed", "detail": f"{len(steps)} steps completed"}],
            evidence_ids=evidence,
        )
        if evaluation.status is VerificationStatus.VERIFIED:
            self.lifecycle.transition(engagement_id, EngagementStatus.COMPLETED, final_disposition="verified", force=True)
            # Keep the proposal open until the governed completion report has
            # passed policy and produced a delivery receipt.  The completed
            # engagement itself is excluded from fresh execution attention.
            self._completion_obligation(engagement_id, evaluation, proposal.id)
            return {"status": "completed", "verification_id": evaluation.id}
        self.store.set_proposal_status(proposal.id, ProposalStatus.CONSUMED)
        self.lifecycle.transition(engagement_id, EngagementStatus.BLOCKED, force=True)
        return {"status": "blocked", "verification_id": evaluation.id}

    async def deliver_due_communications(self) -> list[dict[str, Any]]:
        """Deliver due user-approved messages through the normal policy pipeline."""
        if self.communication is None or self.store.autonomy_paused("local-owner"):
            return []
        delivered: list[dict[str, Any]] = []
        for engagement in self.store.engagements():
            for obligation in self.store.obligations(engagement.id):
                if not self.communication.can_deliver(obligation):
                    continue
                if not obligation.initiative_proposal_id:
                    self.communication.record_delivery(obligation.id, delivered=None)
                    delivered.append({"obligation_id": obligation.id, "status": "outcome_unknown", "reason": "initiative_trace_missing"})
                    continue
                act = Act(
                    type="speak", reason=f"governed proactive {obligation.communication_class.value}",
                    params={"text": obligation.content, "context_key": obligation.context_key},
                )
                try:
                    result = await self.orchestrator.execute_act(
                        goal_id=engagement.goal_session_id, act=act, requested_by="agent", autonomous=True,
                        engagement_id=engagement.id, initiative_proposal_id=obligation.initiative_proposal_id,
                    )
                except Exception:  # noqa: BLE001 - a transport invocation may have an unknown outcome
                    self.communication.record_delivery(obligation.id, delivered=None)
                    delivered.append({"obligation_id": obligation.id, "status": "outcome_unknown"})
                    continue
                if result.decision is not Decision.ALLOW:
                    self.communication.record_delivery(obligation.id, delivered=False)
                    delivered.append({"obligation_id": obligation.id, "status": "held", "reasons": result.held_reason_codes})
                else:
                    self.communication.record_delivery(obligation.id, delivered=result.receipt.ok)
                    if result.receipt.ok:
                        self.store.set_proposal_status(obligation.initiative_proposal_id, ProposalStatus.CONSUMED)
                    delivered.append({"obligation_id": obligation.id, "status": "sent" if result.receipt.ok else "pending"})
        return delivered

    def _completion_obligation(self, engagement_id: str, evaluation: Any, initiative_proposal_id: str) -> None:
        if self.communication is None:
            return
        engagement = self.store.engagement(engagement_id)
        if engagement is None or engagement.communication_mode in {"silent", "responses_only"}:
            return
        contracts = self.store.communication_contracts(engagement.owner_id)
        if not contracts:
            return
        contract = contracts[0]
        text = (
            f"{engagement.title}: completed. Verified checks: "
            f"{', '.join(str(check.get('name')) for check in evaluation.checks if check.get('status') == 'passed')}."
        )
        self.communication.propose(
            engagement_id=engagement_id, contract_id=contract.id,
            communication_class=CommunicationClass.COMPLETION_REPORT,
            context_key=str(engagement.origin.get("context_key", "cui:local:session_default")), text=text,
            initiative_proposal_id=initiative_proposal_id,
        )

    @staticmethod
    def _prompt(engagement: Any, step: Any, proposal: InitiativeProposal) -> str:
        context = {
            "engagement": {
                "title": engagement.title, "desired_outcome": engagement.desired_outcome,
                "completion_criteria": engagement.completion_criteria,
                "authorized_scope": engagement.authorized_scope,
                "unresolved_questions": engagement.unresolved_questions,
            },
            "step": {
                "title": step.title, "kind": step.kind, "expected_paths": step.expected_paths,
                "invariants": step.invariants, "verification": step.verification,
            },
            "initiative": {"reason": proposal.reason, "evidence_ids": proposal.evidence_ids},
        }
        return (
            "You are VIGIL's bounded executive controller. Propose exactly one concrete next Act for the provided "
            "Engagement step, or no Act when clarification is materially required. Do not grant permission, broaden "
            "scope, claim completion, or use arbitrary shell commands. All effects will be independently authorized.\n"
            + json.dumps(context, ensure_ascii=False, sort_keys=True)
        )
