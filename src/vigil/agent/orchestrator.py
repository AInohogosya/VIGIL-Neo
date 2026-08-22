"""The governed execution orchestrator.

`GoalOrchestrator` is the bridge between an untrusted act proposal and the legacy
Executor.  It makes the durable state-machine and evidence chain mandatory
without changing the Executor's low-level adapters.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vigil.agent.governance import CircuitBreaker, ImprovementGovernor, MemoryGovernor
from vigil.agent.models import (
    AcceptanceCriterion,
    ActionIntent,
    ApprovalMode,
    Artifact,
    Confidence,
    Constraint,
    CriterionResult,
    DataClass,
    Decision,
    DelegationGrant,
    DomainEvent,
    Effect,
    Evaluation,
    EvaluationVerdict,
    EvidenceBackedFact,
    EvidenceLink,
    GoalSession,
    GoalStatus,
    Plan,
    PlanNode,
    RecoveryAction,
    ResourceRef,
    ToolRun,
    WorldState,
    new_domain_id,
    parse_timestamp,
    stable_digest,
    utc_now,
)
from vigil.agent.policy import PolicyEngine
from vigil.agent.registry import (
    CapabilityRegistry,
    builtin_manifest_for_act,
    register_builtin_capabilities,
)
from vigil.agent.store import GovernanceStore
from vigil.common.schema import Act, Receipt
from vigil.executor.executor import Executor


@dataclass(frozen=True, slots=True)
class GovernedExecution:
    """An executor receipt plus its policy and evidence identifiers."""

    receipt: Receipt
    goal_id: str
    intent_id: str
    decision: Decision
    tool_run_id: str | None
    evaluation_id: str | None
    held_reason_codes: tuple[str, ...] = ()


class GoalOrchestrator:
    """Advance Goal Sessions through planning, authorization, execution, and verification."""

    def __init__(
        self,
        *,
        store: GovernanceStore,
        executor: Executor,
        owner_id: str = "local-owner",
        policy: PolicyEngine | None = None,
        work_areas: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.executor = executor
        self.owner_id = owner_id
        self.registry = CapabilityRegistry(store)
        register_builtin_capabilities(self.registry)
        self.policy = policy or PolicyEngine(
            store=store, registry=self.registry, work_areas=work_areas
        )
        self.memory_governor = MemoryGovernor(store)
        self.improvement_governor = ImprovementGovernor(store)
        self.circuit_breaker = CircuitBreaker(store)
        self._ensure_builtin_grants()

    # --- intake / planning --------------------------------------------------
    def ensure_goal(
        self,
        *,
        correlation_key: str,
        title: str,
        goal_text: str,
        communication_mode: str = "normal",
        autonomy_profile: str = "supervised",
    ) -> GoalSession:
        """Return an active Goal for a focus, creating its first World State if needed."""
        existing = self.store.active_goal_by_correlation(correlation_key)
        if existing is not None:
            return existing
        now = utc_now()
        goal_id = new_domain_id("goal")
        trace_id = new_domain_id("trace")
        goal = GoalSession(
            id=goal_id,
            owner_id=self.owner_id,
            title=title.strip()[:160] or "Untitled goal",
            goal=goal_text.strip() or title.strip() or "Process the received objective",
            success_criteria=(
                AcceptanceCriterion(id="goal-evidence", description="A traceable result or safe hold is recorded."),
            ),
            constraints=(Constraint(kind="safety", value="External effects require policy authorization.", source="system"),),
            autonomy_profile=autonomy_profile,
            communication_mode=communication_mode,
            budget_reservation=100.0,
            memory_scope_id=f"scope:{goal_id}",
            trace_id=trace_id,
            correlation_key=correlation_key,
            created_at=now,
            updated_at=now,
        )
        self.store.create_goal(goal)
        observation_id = f"observation:{correlation_key}"
        initial_state = WorldState(
            goal_session_id=goal.id,
            facts=(
                EvidenceBackedFact(
                    claim="A normalized input observation initiated this goal.",
                    source_ids=(observation_id,),
                    observed_at=now,
                    confidence=Confidence.VERIFIED,
                ),
            ),
            constraints=goal.constraints,
            last_updated_at=now,
        )
        self.store.save_world_state(initial_state, evidence_ids=(observation_id,))
        self.store.save_evidence_link(
            EvidenceLink(
                id=new_domain_id("elink"), goal_session_id=goal.id, trace_id=goal.trace_id,
                claim_type="goal", claim_id=goal.id, evidence_type="observation", evidence_id=observation_id,
            )
        )
        self._event(goal, "observation.received", {"correlation_key": correlation_key})
        created = self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        self._event(created, "world_state.updated", {"version": 1})
        return created

    def prepare_act(
        self,
        *,
        goal_id: str,
        act: Act,
        requested_by: str,
        expires_in_seconds: int = 300,
        approval_id: str | None = None,
        engagement_id: str | None = None,
        initiative_proposal_id: str | None = None,
        wake_condition_id: str | None = None,
    ) -> ActionIntent:
        """Turn a legacy Act into a planned, durable Action Intent."""
        goal = self._goal_for_preparation(goal_id)
        manifest = builtin_manifest_for_act(act.type)
        self.registry.register(manifest)
        plan = self._create_single_node_plan(goal, act, manifest.effect, manifest.id)
        self.store.save_plan(plan)
        if goal.status is GoalStatus.PLANNING:
            goal = self.store.transition_goal(goal.id, GoalStatus.AUTHORIZING, active_plan_id=plan.id)
        elif goal.status is not GoalStatus.AUTHORIZING:
            raise RuntimeError(f"goal {goal.id} is not authorizable from {goal.status.value}")
        target = self._target_for(act)
        required_evidence = () if manifest.effect is Effect.READ else (f"observation:{goal.correlation_key}",)
        expires_at = (self._now_datetime() + timedelta(seconds=expires_in_seconds)).isoformat()
        intent = ActionIntent(
            id=new_domain_id("intent"),
            goal_session_id=goal.id,
            plan_node_id=plan.nodes[0].id,
            capability_id=manifest.id,
            capability_version=manifest.version,
            effect=manifest.effect,
            target=target,
            parameter_digest=stable_digest(act.params),
            idempotency_key=self._idempotency_key(goal.id, plan.nodes[0].id, target, manifest.version),
            grant_ref=self._grant_for(manifest.id, effect=manifest.effect, target=target),
            required_evidence_ids=required_evidence,
            requested_by=requested_by,
            expires_at=expires_at,
            data_class=DataClass.PRIVATE,
            approval_id=approval_id,
            engagement_id=engagement_id,
            initiative_proposal_id=initiative_proposal_id,
            wake_condition_id=wake_condition_id,
        )
        saved = self.store.create_intent(intent)
        self._event(
            goal,
            "intent.created",
            {
                "intent_id": saved.id, "effect": saved.effect.value,
                "engagement_id": engagement_id, "initiative_proposal_id": initiative_proposal_id,
                "wake_condition_id": wake_condition_id,
            },
        )
        return saved

    # --- authorize / execute / verify --------------------------------------
    async def execute_act(
        self,
        *,
        goal_id: str,
        act: Act,
        requested_by: str,
        autonomous: bool,
        approval_id: str | None = None,
        engagement_id: str | None = None,
        initiative_proposal_id: str | None = None,
        wake_condition_id: str | None = None,
    ) -> GovernedExecution:
        intent = self.prepare_act(
            goal_id=goal_id, act=act, requested_by=requested_by, approval_id=approval_id,
            engagement_id=engagement_id, initiative_proposal_id=initiative_proposal_id,
            wake_condition_id=wake_condition_id,
        )
        decision = self.policy.decide(intent)
        goal = self._require_goal(goal_id)
        self._event(
            goal,
            "policy.decided",
            {"intent_id": intent.id, "decision": decision.decision.value, "reasons": decision.reason_codes},
        )
        if decision.decision is not Decision.ALLOW:
            if decision.decision in {Decision.HOLD, Decision.DEFER}:
                self.store.transition_goal(goal.id, GoalStatus.WAITING)
            return GovernedExecution(
                receipt=Receipt(
                    receipt_id=new_domain_id("rct"), act=act, exit_code=1,
                    risk_class=self.executor.risk_of(act), error=f"PolicyHold: {', '.join(decision.reason_codes)}",
                ),
                goal_id=goal.id, intent_id=intent.id, decision=decision.decision, tool_run_id=None,
                evaluation_id=None, held_reason_codes=decision.reason_codes,
            )
        if intent.grant_ref:
            # Reserve before dispatch: a crash after a remote effect must never
            # make a retried job appear to have unlimited delegation budget.
            self.store.consume_grant(intent.grant_ref, 0.0)
        goal = self.store.transition_goal(goal.id, GoalStatus.EXECUTING)
        run = ToolRun(
            id=new_domain_id("run"), intent_id=intent.id, capability_id=intent.capability_id,
            capability_version=intent.capability_version, idempotency_key=intent.idempotency_key,
            status="running", input_digest=intent.parameter_digest, output_digest="", environment="legacy_executor",
            started_at=utc_now(),
        )
        started = self.store.start_tool_run(run)
        if started.id != run.id:
            # A duplicate delivery is a normal recovery condition.  Never call
            # the adapter a second time; return a compact, evidence-backed receipt.
            cached = self._receipt_from_run(act, started)
            return GovernedExecution(
                receipt=cached, goal_id=goal.id, intent_id=intent.id, decision=decision.decision,
                tool_run_id=started.id, evaluation_id=None,
            )
        try:
            delegated_by = None
            if intent.grant_ref:
                grant = self.store.grant(intent.grant_ref)
                if grant is not None and grant.approval_mode is ApprovalMode.AUTOMATIC:
                    delegated_by = f"governed-grant:{grant.id}"
            receipt = await self.executor.execute(
                act,
                autonomous=autonomous,
                delegated_by=delegated_by,
            )
        except Exception as exc:  # Executor normally converts errors to receipts; guard all adapters.
            receipt = Receipt(
                receipt_id=new_domain_id("rct"), act=act, exit_code=1, risk_class=self.executor.risk_of(act),
                error=f"{type(exc).__name__}: {exc}",
            )
        completed = self.store.complete_tool_run(
            started.id,
            exit_code=receipt.exit_code,
            output_digest=stable_digest({"stdout": receipt.stdout, "output": receipt.output}),
            error_digest=stable_digest(receipt.error) if receipt.error else None,
        )
        artifact = Artifact(
            id=new_domain_id("artifact"), tool_run_id=completed.id, goal_session_id=goal.id,
            kind="executor_receipt", locator=f"receipt:{receipt.receipt_id}",
            content_hash=stable_digest(receipt.to_dict()), owner_id=goal.owner_id,
        )
        self.store.save_artifact(artifact)
        self.store.save_evidence_link(
            EvidenceLink(
                id=new_domain_id("elink"), goal_session_id=goal.id, trace_id=goal.trace_id,
                claim_type="intent", claim_id=intent.id, evidence_type="tool_run", evidence_id=completed.id,
            )
        )
        self.store.save_evidence_link(
            EvidenceLink(
                id=new_domain_id("elink"), goal_session_id=goal.id, trace_id=goal.trace_id,
                claim_type="tool_run", claim_id=completed.id, evidence_type="artifact", evidence_id=artifact.id,
            )
        )
        self._event(goal, "tool_run.completed", {"intent_id": intent.id, "tool_run_id": completed.id, "ok": receipt.ok})
        evaluation = self._verify(goal, intent, completed, receipt)
        return GovernedExecution(
            receipt=receipt, goal_id=goal.id, intent_id=intent.id, decision=decision.decision,
            tool_run_id=completed.id, evaluation_id=evaluation.id,
        )

    def finalize_goal(self, goal_id: str, *, success: bool) -> GoalSession:
        """Finish a reflection only after evaluation has produced evidence."""
        goal = self._require_goal(goal_id)
        if goal.status is GoalStatus.WAITING:
            return goal
        if goal.status is not GoalStatus.REFLECTING:
            raise RuntimeError(f"goal {goal_id} cannot finalize from {goal.status.value}")
        target = GoalStatus.COMPLETED if success else GoalStatus.PLANNING
        final = self.store.transition_goal(goal.id, target)
        self._event(final, "goal.completed" if success else "goal.replanned", {"success": success})
        return final

    def resume_waiting_goal(self, goal_id: str) -> GoalSession:
        goal = self._require_goal(goal_id)
        if goal.status is not GoalStatus.WAITING:
            raise RuntimeError("only waiting goals may be resumed")
        return self.store.transition_goal(goal_id, GoalStatus.PLANNING)

    # --- internal helpers ---------------------------------------------------
    def _verify(self, goal: GoalSession, intent: ActionIntent, run: ToolRun, receipt: Receipt) -> Evaluation:
        current = self._require_goal(goal.id)
        if current.status is GoalStatus.EXECUTING:
            current = self.store.transition_goal(goal.id, GoalStatus.VERIFYING)
        criterion = self.store.plan_node(intent.plan_node_id)
        if criterion is None:
            raise RuntimeError("plan node disappeared before verification")
        criterion_results = tuple(
            CriterionResult(
                criterion_id=item.id,
                passed=receipt.ok,
                detail="executor receipt completed successfully" if receipt.ok else receipt.error or "non-zero exit",
            )
            for item in criterion.acceptance_criteria
        )
        verdict = EvaluationVerdict.PASS if receipt.ok else EvaluationVerdict.FAIL
        evaluation = Evaluation(
            id=new_domain_id("eval"), goal_session_id=goal.id, plan_node_id=intent.plan_node_id,
            verdict=verdict, criteria_results=criterion_results, evidence_ids=(run.id,), evaluator="deterministic",
            confidence=1.0, recommended_recovery=None if receipt.ok else criterion.recovery,
        )
        self.store.save_evaluation(evaluation)
        self.store.save_evidence_link(
            EvidenceLink(
                id=new_domain_id("elink"), goal_session_id=goal.id, trace_id=goal.trace_id,
                claim_type="evaluation", claim_id=evaluation.id, evidence_type="tool_run", evidence_id=run.id,
            )
        )
        self._event(goal, "evaluation.completed", {"evaluation_id": evaluation.id, "verdict": verdict.value})
        if receipt.ok:
            self.store.transition_goal(goal.id, GoalStatus.REFLECTING)
        elif criterion.recovery in {RecoveryAction.HOLD, RecoveryAction.STOP}:
            self.circuit_breaker.open(f"goal:{goal.id}", f"verification_failed:{criterion.recovery.value}")
            self.store.transition_goal(goal.id, GoalStatus.PAUSED)
        else:
            self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        return evaluation

    def _goal_for_preparation(self, goal_id: str) -> GoalSession:
        goal = self._require_goal(goal_id)
        if goal.status is GoalStatus.WAITING:
            goal = self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        if goal.status is GoalStatus.REFLECTING:
            goal = self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        if goal.status is GoalStatus.INTAKE:
            goal = self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        if goal.status is not GoalStatus.PLANNING:
            raise RuntimeError(f"goal {goal.id} cannot accept a new plan from {goal.status.value}")
        return goal

    def _create_single_node_plan(self, goal: GoalSession, act: Act, effect: Effect, capability_id: str) -> Plan:
        version_row = self.store.db.query_one(
            "SELECT COALESCE(MAX(version), 0) AS version FROM governance_plans WHERE goal_session_id = ?", (goal.id,)
        )
        version = int(version_row["version"]) + 1 if version_row else 1
        node = PlanNode(
            id=new_domain_id("node"), objective=act.reason.strip() or f"Execute {act.type}", depends_on=(), input_refs=(),
            output_contract={"receipt": "VIGIL receipt with exit_code 0"}, capability_candidates=(capability_id,),
            acceptance_criteria=(AcceptanceCriterion(id="receipt-ok", description="The executor receipt reports success."),),
            effect=effect, risk_level="high" if effect in {Effect.PUBLISH, Effect.IRREVERSIBLE} else "medium",
            budget_cap=100.0, timeout_seconds=60, recovery=RecoveryAction.HOLD if effect in {Effect.PUBLISH, Effect.IRREVERSIBLE} else RecoveryAction.REPLAN,
            verifier_id="builtin.receipt",
        )
        return Plan(
            id=new_domain_id("plan"), goal_session_id=goal.id, version=version, nodes=(node,),
            reason=f"Structured plan for legacy act {act.type}",
        )

    def _target_for(self, act: Act) -> ResourceRef:
        if act.type == "speak":
            return ResourceRef(kind="message", locator=f"context:{str(act.params.get('context_key', 'default'))}")
        if act.type == "draft_letter":
            return ResourceRef(kind="message", locator=f"context:{str(act.params.get('context_key', 'default'))}")
        if act.type in {"read", "edit", "coding_edit"}:
            raw_path = str(act.params.get("path", "workspace:unknown"))
            requested = Path(raw_path).expanduser()
            target = requested if requested.is_absolute() else self.executor.workspace / requested
            return ResourceRef(kind="file", locator=str(target.resolve()))
        if act.type == "coding_test":
            return ResourceRef(kind="configured_command", locator=f"workspace:{self.executor.workspace.resolve()}")
        if act.type == "git":
            return ResourceRef(kind="repository", locator=str(act.params.get("repo", "workspace:repository")))
        if act.type == "shell":
            return ResourceRef(kind="sandbox_command", locator=f"workspace:{self.executor.workspace.resolve()}")
        return ResourceRef(kind=act.type, locator=f"runtime:{act.type}")

    def _grant_for(self, capability_id: str, *, effect: Effect, target: ResourceRef) -> str | None:
        # A small set of private, non-destructive local capabilities may run
        # automatically. All other effects need an explicit, durable operator
        # grant. Select only grants whose capability, effect, target, validity,
        # and revocation state match; PolicyEngine validates the full contract
        # again immediately before execution.
        automatic = {
            "builtin.remember": "grant_builtin_remember",
            "builtin.schedule": "grant_builtin_schedule",
            "builtin.sleep": "grant_builtin_sleep",
            "builtin.speak": "grant_builtin_speak",
            "builtin.draft_letter": "grant_builtin_draft_letter",
        }
        builtin = automatic.get(capability_id)
        if builtin:
            return builtin
        now = datetime.now(UTC)
        for grant in self.store.grants_for_owner(self.owner_id):
            if grant.revoked_at is not None:
                continue
            if not (parse_timestamp(grant.valid_from) <= now <= parse_timestamp(grant.valid_until)):
                continue
            if effect not in grant.effects:
                continue
            if not any(fnmatch.fnmatch(capability_id, pattern) for pattern in grant.capability_patterns):
                continue
            if not any(fnmatch.fnmatch(target.locator, scope) for scope in grant.target_scope):
                continue
            return grant.id
        return None

    def _ensure_builtin_grants(self) -> None:
        now = self._now_datetime()
        later = now + timedelta(days=365)
        grants = (
            ("grant_builtin_remember", "builtin.remember", Effect.WRITE, "runtime:remember"),
            ("grant_builtin_schedule", "builtin.schedule", Effect.WRITE, "runtime:schedule"),
            ("grant_builtin_sleep", "builtin.sleep", Effect.READ, "runtime:sleep"),
            ("grant_builtin_speak", "builtin.speak", Effect.MESSAGE, "context:*"),
            ("grant_builtin_draft_letter", "builtin.draft_letter", Effect.MESSAGE, "context:*"),
        )
        for grant_id, capability, effect, scope in grants:
            if self.store.grant(grant_id) is not None:
                continue
            self.store.create_grant(
                DelegationGrant(
                    id=grant_id, owner_id=self.owner_id, capability_patterns=(capability,), effects=(effect,),
                    target_scope=(scope,), visibility="private", max_cost=100_000.0, max_executions=1_000_000,
                    valid_from=now.isoformat(), valid_until=later.isoformat(), approval_mode=ApprovalMode.AUTOMATIC,
                )
            )

    @staticmethod
    def _idempotency_key(goal_id: str, node_id: str, target: ResourceRef, action_version: str) -> str:
        return stable_digest({"goal": goal_id, "node": node_id, "target": target.locator, "version": action_version})

    @staticmethod
    def _now_datetime():
        from datetime import UTC, datetime

        return datetime.now(UTC)

    def _require_goal(self, goal_id: str) -> GoalSession:
        goal = self.store.goal(goal_id)
        if goal is None:
            raise KeyError(f"unknown goal session: {goal_id}")
        return goal

    def _event(self, goal: GoalSession, type_: str, payload: dict[str, Any]) -> None:
        self.store.append_event(
            DomainEvent(
                event_id=new_domain_id("event"), type=type_, schema_version=1, trace_id=goal.trace_id,
                goal_session_id=goal.id, occurred_at=utc_now(), producer="goal_orchestrator", payload=payload,
            )
        )

    @staticmethod
    def _receipt_from_run(act: Act, run: ToolRun) -> Receipt:
        ok = run.status == "completed" and run.exit_code == 0
        return Receipt(
            receipt_id=f"cached_{run.id}", act=act, exit_code=run.exit_code if run.exit_code is not None else 1,
            risk_class="LOW", output="duplicate intent: existing tool run reused", error="" if ok else "cached tool run failed",
        )
