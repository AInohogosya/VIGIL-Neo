"""SQLite-backed repository for VIGIL's governed execution loop.

The repository owns durable state and append-only evidence links.  It deliberately
contains no model calls or transport-specific I/O, which keeps authorization and
recovery deterministic and independently testable.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from vigil.agent.models import (
    AcceptanceCriterion,
    ActionIntent,
    ApprovalMode,
    Artifact,
    CapabilityManifest,
    Confidence,
    Constraint,
    DataClass,
    Decision,
    DelegationGrant,
    DomainEvent,
    DurableJob,
    Effect,
    Evaluation,
    EvidenceBackedFact,
    EvidenceLink,
    ExecutionClass,
    GoalSession,
    GoalStatus,
    Hypothesis,
    IdempotencySupport,
    ImprovementProposal,
    MemoryProposal,
    OpenQuestion,
    Plan,
    PlanNode,
    PolicyDecision,
    RecoveryAction,
    ResourceRef,
    RetryPolicy,
    Risk,
    ToolRun,
    WorldState,
    dataclass_payload,
    parse_timestamp,
    utc_now,
)
from vigil.common.memorydb import MemoryStore


class TransitionError(ValueError):
    """Goal state machine の不正遷移。"""


_ALLOWED_TRANSITIONS: dict[GoalStatus, frozenset[GoalStatus]] = {
    GoalStatus.INTAKE: frozenset({GoalStatus.CLARIFYING, GoalStatus.PLANNING, GoalStatus.PAUSED, GoalStatus.CANCELLED}),
    GoalStatus.CLARIFYING: frozenset({GoalStatus.PLANNING, GoalStatus.WAITING, GoalStatus.PAUSED, GoalStatus.CANCELLED}),
    GoalStatus.PLANNING: frozenset({GoalStatus.AUTHORIZING, GoalStatus.WAITING, GoalStatus.PAUSED, GoalStatus.FAILED, GoalStatus.CANCELLED}),
    GoalStatus.AUTHORIZING: frozenset({GoalStatus.EXECUTING, GoalStatus.WAITING, GoalStatus.PLANNING, GoalStatus.PAUSED, GoalStatus.FAILED, GoalStatus.CANCELLED}),
    GoalStatus.EXECUTING: frozenset({GoalStatus.VERIFYING, GoalStatus.PAUSED, GoalStatus.FAILED, GoalStatus.CANCELLED}),
    GoalStatus.VERIFYING: frozenset({GoalStatus.REFLECTING, GoalStatus.PLANNING, GoalStatus.WAITING, GoalStatus.PAUSED, GoalStatus.FAILED}),
    GoalStatus.REFLECTING: frozenset({GoalStatus.COMPLETED, GoalStatus.PLANNING, GoalStatus.WAITING, GoalStatus.PAUSED, GoalStatus.FAILED}),
    GoalStatus.WAITING: frozenset({GoalStatus.PLANNING, GoalStatus.AUTHORIZING, GoalStatus.PAUSED, GoalStatus.CANCELLED}),
    GoalStatus.PAUSED: frozenset({GoalStatus.PLANNING, GoalStatus.CANCELLED}),
    GoalStatus.COMPLETED: frozenset(),
    GoalStatus.FAILED: frozenset({GoalStatus.PLANNING, GoalStatus.CANCELLED}),
    GoalStatus.CANCELLED: frozenset(),
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _loads(value: str | None, fallback: Any) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _criterion(data: dict[str, Any]) -> AcceptanceCriterion:
    return AcceptanceCriterion(
        id=str(data["id"]), description=str(data["description"]), required=bool(data.get("required", True))
    )


def _constraint(data: dict[str, Any]) -> Constraint:
    return Constraint(kind=str(data["kind"]), value=str(data["value"]), source=str(data.get("source", "user")))


def _resource(data: dict[str, Any]) -> ResourceRef:
    return ResourceRef(
        kind=str(data["kind"]),
        locator=str(data["locator"]),
        owner_id=data.get("owner_id"),
        visibility=str(data.get("visibility", "private")),
    )


def _fact(data: dict[str, Any]) -> EvidenceBackedFact:
    return EvidenceBackedFact(
        claim=str(data["claim"]),
        source_ids=tuple(str(item) for item in data.get("source_ids", [])),
        observed_at=str(data["observed_at"]),
        confidence=Confidence(str(data.get("confidence", Confidence.VERIFIED.value))),
        expires_at=data.get("expires_at"),
    )


def _hypothesis(data: dict[str, Any]) -> Hypothesis:
    return Hypothesis(
        claim=str(data.get("claim", "")),
        basis_ids=tuple(str(item) for item in data.get("basis_ids", [])),
        test_plan=str(data.get("test_plan", "")),
    )


def _question(data: dict[str, Any]) -> OpenQuestion:
    return OpenQuestion(
        question=str(data.get("question", "")),
        blocks_effects=tuple(Effect(str(item)) for item in data.get("blocks_effects", [])),
        critical=bool(data.get("critical", True)),
    )


def _risk(data: dict[str, Any]) -> Risk:
    return Risk(
        description=str(data.get("description", "")),
        level=str(data.get("level", "low")),
        mitigation=str(data.get("mitigation", "")),
    )


def _goal(row: dict[str, Any]) -> GoalSession:
    return GoalSession(
        id=str(row["id"]),
        owner_id=str(row["owner_id"]),
        title=str(row["title"]),
        goal=str(row["goal"]),
        success_criteria=tuple(_criterion(item) for item in _loads(row["success_criteria"], [])),
        non_goals=tuple(str(item) for item in _loads(row.get("non_goals"), [])),
        constraints=tuple(_constraint(item) for item in _loads(row.get("constraints"), [])),
        autonomy_profile=str(row["autonomy_profile"]),
        communication_mode=str(row["communication_mode"]),
        status=GoalStatus(str(row["status"])),
        budget_reservation=float(row["budget_reservation"]),
        memory_scope_id=str(row["memory_scope_id"]),
        active_plan_id=row.get("active_plan_id"),
        trace_id=str(row["trace_id"]),
        correlation_key=row.get("correlation_key"),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _node(data: dict[str, Any]) -> PlanNode:
    return PlanNode(
        id=str(data["id"]),
        objective=str(data["objective"]),
        depends_on=tuple(str(item) for item in data.get("depends_on", [])),
        input_refs=tuple(str(item) for item in data.get("input_refs", [])),
        output_contract=dict(data.get("output_contract", {})),
        capability_candidates=tuple(str(item) for item in data.get("capability_candidates", [])),
        acceptance_criteria=tuple(_criterion(item) for item in data.get("acceptance_criteria", [])),
        effect=Effect(str(data["effect"])),
        risk_level=str(data["risk_level"]),
        budget_cap=float(data["budget_cap"]),
        timeout_seconds=int(data["timeout_seconds"]),
        recovery=RecoveryAction(str(data["recovery"])),
        verifier_id=str(data["verifier_id"]),
    )


def _manifest(data: dict[str, Any]) -> CapabilityManifest:
    retry = data.get("retry_policy", {})
    return CapabilityManifest(
        id=str(data["id"]),
        version=str(data["version"]),
        description=str(data["description"]),
        input_schema=dict(data.get("input_schema", {})),
        output_schema=dict(data.get("output_schema", {})),
        effect=Effect(str(data["effect"])),
        required_grants=tuple(str(item) for item in data.get("required_grants", [])),
        allowed_data_classes=tuple(DataClass(str(item)) for item in data.get("allowed_data_classes", [])),
        execution_class=ExecutionClass(str(data["execution_class"])),
        timeout_seconds=int(data["timeout_seconds"]),
        retry_policy=RetryPolicy(max_attempts=int(retry.get("max_attempts", 1)), backoff=str(retry.get("backoff", "exponential"))),
        idempotency=IdempotencySupport(str(data["idempotency"])),
        rollback=str(data.get("rollback", "none")),
        verifier_id=data.get("verifier_id"),
    )


def _grant(data: dict[str, Any]) -> DelegationGrant:
    return DelegationGrant(
        id=str(data["id"]),
        owner_id=str(data["owner_id"]),
        capability_patterns=tuple(str(item) for item in data.get("capability_patterns", [])),
        effects=tuple(Effect(str(item)) for item in data.get("effects", [])),
        target_scope=tuple(str(item) for item in data.get("target_scope", [])),
        visibility=str(data["visibility"]),
        max_cost=float(data["max_cost"]),
        max_executions=int(data["max_executions"]),
        valid_from=str(data["valid_from"]),
        valid_until=str(data["valid_until"]),
        approval_mode=ApprovalMode(str(data["approval_mode"])),
        revocable=bool(data.get("revocable", True)),
        revoked_at=data.get("revoked_at"),
    )


def _intent(row: dict[str, Any]) -> ActionIntent:
    return ActionIntent(
        id=str(row["id"]),
        goal_session_id=str(row["goal_session_id"]),
        plan_node_id=str(row["plan_node_id"]),
        capability_id=str(row["capability_id"]),
        capability_version=str(row["capability_version"]),
        effect=Effect(str(row["effect"])),
        target=_resource(_loads(row["target"], {})),
        parameter_digest=str(row["parameter_digest"]),
        idempotency_key=str(row["idempotency_key"]),
        grant_ref=row.get("grant_ref"),
        required_evidence_ids=tuple(str(item) for item in _loads(row.get("required_evidence_ids"), [])),
        requested_by=str(row["requested_by"]),
        expires_at=str(row["expires_at"]),
        data_class=DataClass(str(row["data_class"])),
        approval_id=row.get("approval_id"),
        created_at=str(row["created_at"]),
        engagement_id=row.get("engagement_id"),
        initiative_proposal_id=row.get("initiative_proposal_id"),
        wake_condition_id=row.get("wake_condition_id"),
    )


class GovernanceStore:
    """VIGIL v3 entities over the existing serialized SQLite store."""

    def __init__(self, memory: MemoryStore) -> None:
        self.memory = memory
        self.db = memory.db

    # --- goals and world model ---------------------------------------------
    def create_goal(self, goal: GoalSession) -> GoalSession:
        goal.validate()
        self.db.execute(
            "INSERT INTO governance_goals (id, owner_id, title, goal, success_criteria, non_goals, constraints, "
            "autonomy_profile, communication_mode, status, budget_reservation, memory_scope_id, active_plan_id, "
            "trace_id, correlation_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                goal.id, goal.owner_id, goal.title, goal.goal, _json([dataclass_payload(item) for item in goal.success_criteria]),
                _json(goal.non_goals), _json([dataclass_payload(item) for item in goal.constraints]), goal.autonomy_profile,
                goal.communication_mode, goal.status.value, goal.budget_reservation, goal.memory_scope_id, goal.active_plan_id,
                goal.trace_id, goal.correlation_key, goal.created_at, goal.updated_at,
            ),
        )
        return goal

    def goal(self, goal_id: str) -> GoalSession | None:
        row = self.db.query_one("SELECT * FROM governance_goals WHERE id = ?", (goal_id,))
        return _goal(row) if row else None

    def goal_by_correlation(self, correlation_key: str) -> GoalSession | None:
        row = self.db.query_one("SELECT * FROM governance_goals WHERE correlation_key = ?", (correlation_key,))
        return _goal(row) if row else None

    def active_goal_by_correlation(self, correlation_key: str) -> GoalSession | None:
        row = self.db.query_one(
            "SELECT * FROM governance_goals WHERE correlation_key = ? AND status NOT IN ('completed','failed','cancelled')",
            (correlation_key,),
        )
        return _goal(row) if row else None

    def transition_goal(self, goal_id: str, target: GoalStatus, *, active_plan_id: str | None = None) -> GoalSession:
        now = utc_now()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM governance_goals WHERE id = ?", (goal_id,)).fetchone()
            if row is None:
                raise KeyError(f"unknown goal session: {goal_id}")
            current = GoalStatus(str(row["status"]))
            if target != current and target not in _ALLOWED_TRANSITIONS[current]:
                raise TransitionError(f"invalid goal transition: {current.value} -> {target.value}")
            plan_id = active_plan_id if active_plan_id is not None else row["active_plan_id"]
            conn.execute(
                "UPDATE governance_goals SET status = ?, active_plan_id = ?, updated_at = ? WHERE id = ?",
                (target.value, plan_id, now, goal_id),
            )
        changed = self.goal(goal_id)
        assert changed is not None
        return changed

    def save_world_state(self, state: WorldState, evidence_ids: Iterable[str] = ()) -> int:
        state.validate()
        payload = dataclass_payload(state)
        with self.db.transaction() as conn:
            version_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM governance_world_states WHERE goal_session_id = ?",
                (state.goal_session_id,),
            ).fetchone()
            version = int(version_row["version"]) + 1
            conn.execute(
                "INSERT INTO governance_world_states (goal_session_id, version, payload, evidence_ids, created_at) VALUES (?,?,?,?,?)",
                (state.goal_session_id, version, _json(payload), _json(tuple(evidence_ids)), state.last_updated_at),
            )
        return version

    def world_state(self, goal_session_id: str) -> WorldState | None:
        row = self.db.query_one(
            "SELECT payload FROM governance_world_states WHERE goal_session_id = ? ORDER BY version DESC LIMIT 1",
            (goal_session_id,),
        )
        if not row:
            return None
        data = _loads(row["payload"], {})
        return WorldState(
            goal_session_id=str(data["goal_session_id"]),
            facts=tuple(_fact(item) for item in data.get("facts", [])),
            hypotheses=tuple(_hypothesis(item) for item in data.get("hypotheses", [])),
            open_questions=tuple(_question(item) for item in data.get("open_questions", [])),
            resources=tuple(_resource(item) for item in data.get("resources", [])),
            constraints=tuple(_constraint(item) for item in data.get("constraints", [])),
            risks=tuple(_risk(item) for item in data.get("risks", [])),
            active_plan_id=data.get("active_plan_id"),
            last_updated_at=str(data["last_updated_at"]),
        )

    # --- plan / capability --------------------------------------------------
    def save_plan(self, plan: Plan) -> Plan:
        plan.validate()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO governance_plans (id, goal_session_id, version, reason, created_at) VALUES (?,?,?,?,?)",
                (plan.id, plan.goal_session_id, plan.version, plan.reason, plan.created_at),
            )
            for ordinal, node in enumerate(plan.nodes):
                conn.execute(
                    "INSERT INTO governance_plan_nodes (id, plan_id, ordinal, payload) VALUES (?,?,?,?)",
                    (node.id, plan.id, ordinal, _json(dataclass_payload(node))),
                )
            conn.execute(
                "UPDATE governance_goals SET active_plan_id = ?, updated_at = ? WHERE id = ?",
                (plan.id, utc_now(), plan.goal_session_id),
            )
        return plan

    def plan(self, plan_id: str) -> Plan | None:
        row = self.db.query_one("SELECT * FROM governance_plans WHERE id = ?", (plan_id,))
        if not row:
            return None
        node_rows = self.db.query(
            "SELECT payload FROM governance_plan_nodes WHERE plan_id = ? ORDER BY ordinal", (plan_id,)
        )
        return Plan(
            id=str(row["id"]), goal_session_id=str(row["goal_session_id"]), version=int(row["version"]),
            nodes=tuple(_node(_loads(item["payload"], {})) for item in node_rows),
            created_at=str(row["created_at"]), reason=str(row["reason"]),
        )

    def plan_node(self, node_id: str) -> PlanNode | None:
        row = self.db.query_one("SELECT payload FROM governance_plan_nodes WHERE id = ?", (node_id,))
        return _node(_loads(row["payload"], {})) if row else None

    def register_capability(self, manifest: CapabilityManifest) -> CapabilityManifest:
        manifest.validate()
        self.db.execute(
            "INSERT INTO governance_capabilities (id, version, manifest, registered_at, enabled) VALUES (?,?,?,?,1) "
            "ON CONFLICT(id, version) DO UPDATE SET manifest = excluded.manifest, registered_at = excluded.registered_at, enabled = 1",
            (manifest.id, manifest.version, _json(dataclass_payload(manifest)), utc_now()),
        )
        return manifest

    def capability(self, capability_id: str, version: str) -> CapabilityManifest | None:
        row = self.db.query_one(
            "SELECT manifest FROM governance_capabilities WHERE id = ? AND version = ? AND enabled = 1",
            (capability_id, version),
        )
        return _manifest(_loads(row["manifest"], {})) if row else None

    # --- grants and policy inputs ------------------------------------------
    def create_grant(self, grant: DelegationGrant) -> DelegationGrant:
        grant.validate()
        now = utc_now()
        self.db.execute(
            "INSERT INTO governance_grants (id, owner_id, grant_payload, execution_count, spent_cost, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (grant.id, grant.owner_id, _json(dataclass_payload(grant)), 0, 0.0, now, now),
        )
        return grant

    def grant(self, grant_id: str) -> DelegationGrant | None:
        row = self.db.query_one("SELECT grant_payload FROM governance_grants WHERE id = ?", (grant_id,))
        return _grant(_loads(row["grant_payload"], {})) if row else None

    def grants_for_owner(self, owner_id: str) -> tuple[DelegationGrant, ...]:
        """Return an owner's grants so policy preparation can select a scoped grant.

        Grant selection remains subject to the full PolicyEngine validation at
        execution time; this accessor merely makes operator-issued grants
        discoverable by the legacy Act adapter.
        """
        rows = self.db.query(
            "SELECT grant_payload FROM governance_grants WHERE owner_id = ? ORDER BY created_at DESC",
            (owner_id,),
        )
        return tuple(_grant(_loads(row["grant_payload"], {})) for row in rows)

    def grant_usage(self, grant_id: str) -> tuple[int, float]:
        row = self.db.query_one(
            "SELECT execution_count, spent_cost FROM governance_grants WHERE id = ?", (grant_id,)
        )
        if not row:
            return 0, 0.0
        return int(row["execution_count"]), float(row["spent_cost"])

    def consume_grant(self, grant_id: str, cost: float) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT execution_count, spent_cost, grant_payload FROM governance_grants WHERE id = ?", (grant_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown grant: {grant_id}")
            grant = _grant(_loads(row["grant_payload"], {}))
            count = int(row["execution_count"])
            spent = float(row["spent_cost"])
            if count >= grant.max_executions or spent + cost > grant.max_cost:
                raise ValueError("grant budget or execution limit exhausted")
            conn.execute(
                "UPDATE governance_grants SET execution_count = ?, spent_cost = ?, updated_at = ? WHERE id = ?",
                (count + 1, spent + cost, utc_now(), grant_id),
            )

    def revoke_grant(self, grant_id: str) -> DelegationGrant:
        existing = self.grant(grant_id)
        if existing is None:
            raise KeyError(f"unknown grant: {grant_id}")
        if not existing.revocable:
            raise ValueError("grant is not revocable")
        revoked = replace(existing, revoked_at=utc_now())
        self.db.execute(
            "UPDATE governance_grants SET grant_payload = ?, updated_at = ? WHERE id = ?",
            (_json(dataclass_payload(revoked)), utc_now(), grant_id),
        )
        return revoked

    # --- intents, runs, evaluations ----------------------------------------
    def create_intent(self, intent: ActionIntent) -> ActionIntent:
        intent.validate()
        try:
            self.db.execute(
                "INSERT INTO governance_intents (id, goal_session_id, plan_node_id, capability_id, capability_version, effect, "
                "target, parameter_digest, idempotency_key, grant_ref, required_evidence_ids, requested_by, expires_at, "
                "data_class, approval_id, created_at, engagement_id, initiative_proposal_id, wake_condition_id, status) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    intent.id, intent.goal_session_id, intent.plan_node_id, intent.capability_id, intent.capability_version,
                    intent.effect.value, _json(dataclass_payload(intent.target)), intent.parameter_digest, intent.idempotency_key,
                    intent.grant_ref, _json(intent.required_evidence_ids), intent.requested_by, intent.expires_at,
                    intent.data_class.value, intent.approval_id, intent.created_at, intent.engagement_id,
                    intent.initiative_proposal_id, intent.wake_condition_id, "created",
                ),
            )
            return intent
        except sqlite3.IntegrityError as exc:
            existing = self.intent_by_idempotency(intent.idempotency_key)
            if existing is not None:
                return existing
            raise exc

    def intent(self, intent_id: str) -> ActionIntent | None:
        row = self.db.query_one("SELECT * FROM governance_intents WHERE id = ?", (intent_id,))
        return _intent(row) if row else None

    def intent_by_idempotency(self, idempotency_key: str) -> ActionIntent | None:
        row = self.db.query_one("SELECT * FROM governance_intents WHERE idempotency_key = ?", (idempotency_key,))
        return _intent(row) if row else None

    def set_intent_status(self, intent_id: str, status: str) -> None:
        if status not in {"created", "authorized", "held", "denied", "executing", "completed", "failed", "unknown"}:
            raise ValueError(f"unsupported intent status: {status}")
        self.db.execute("UPDATE governance_intents SET status = ? WHERE id = ?", (status, intent_id))

    def save_policy_decision(self, decision: PolicyDecision) -> PolicyDecision:
        decision.validate()
        self.db.execute(
            "INSERT INTO governance_policy_decisions (id, intent_id, decision, reason_codes, policy_version, "
            "required_approvals, allowed_at, decided_at) VALUES (?,?,?,?,?,?,?,?)",
            (decision.id, decision.intent_id, decision.decision.value, _json(decision.reason_codes), decision.policy_version,
             _json(decision.required_approvals), decision.allowed_at, decision.decided_at),
        )
        self.set_intent_status(
            decision.intent_id,
            {Decision.ALLOW: "authorized", Decision.HOLD: "held", Decision.DENY: "denied", Decision.DEFER: "held"}[decision.decision],
        )
        return decision

    def latest_policy_decision(self, intent_id: str) -> PolicyDecision | None:
        row = self.db.query_one(
            "SELECT * FROM governance_policy_decisions WHERE intent_id = ? ORDER BY decided_at DESC LIMIT 1", (intent_id,)
        )
        if not row:
            return None
        return PolicyDecision(
            id=str(row["id"]), intent_id=str(row["intent_id"]), decision=Decision(str(row["decision"])),
            reason_codes=tuple(str(item) for item in _loads(row["reason_codes"], [])),
            policy_version=str(row["policy_version"]),
            required_approvals=tuple(str(item) for item in _loads(row["required_approvals"], [])),
            allowed_at=row.get("allowed_at"), decided_at=str(row["decided_at"]),
        )

    def start_tool_run(self, run: ToolRun) -> ToolRun:
        existing = self.tool_run_by_idempotency(run.idempotency_key)
        if existing is not None:
            return existing
        self.db.execute(
            "INSERT INTO governance_tool_runs (id, intent_id, capability_id, capability_version, idempotency_key, status, "
            "input_digest, output_digest, environment, started_at, completed_at, exit_code, error_digest) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run.id, run.intent_id, run.capability_id, run.capability_version, run.idempotency_key, run.status,
             run.input_digest, run.output_digest, run.environment, run.started_at, run.completed_at, run.exit_code, run.error_digest),
        )
        self.set_intent_status(run.intent_id, "executing")
        return run

    def tool_run_by_idempotency(self, key: str) -> ToolRun | None:
        row = self.db.query_one("SELECT * FROM governance_tool_runs WHERE idempotency_key = ?", (key,))
        return self._tool_run(row) if row else None

    def tool_run(self, run_id: str) -> ToolRun | None:
        row = self.db.query_one("SELECT * FROM governance_tool_runs WHERE id = ?", (run_id,))
        return self._tool_run(row) if row else None

    @staticmethod
    def _tool_run(row: dict[str, Any]) -> ToolRun:
        return ToolRun(
            id=str(row["id"]), intent_id=str(row["intent_id"]), capability_id=str(row["capability_id"]),
            capability_version=str(row["capability_version"]), idempotency_key=str(row["idempotency_key"]),
            status=str(row["status"]), input_digest=str(row["input_digest"]), output_digest=str(row["output_digest"]),
            environment=str(row["environment"]), started_at=str(row["started_at"]), completed_at=row.get("completed_at"),
            exit_code=row.get("exit_code"), error_digest=row.get("error_digest"),
        )

    def complete_tool_run(self, run_id: str, *, exit_code: int, output_digest: str, error_digest: str | None = None) -> ToolRun:
        status = "completed" if exit_code == 0 and error_digest is None else "failed"
        completed_at = utc_now()
        self.db.execute(
            "UPDATE governance_tool_runs SET status = ?, output_digest = ?, error_digest = ?, exit_code = ?, completed_at = ? WHERE id = ?",
            (status, output_digest, error_digest, exit_code, completed_at, run_id),
        )
        completed = self.tool_run(run_id)
        if completed is None:
            raise KeyError(f"unknown tool run: {run_id}")
        self.set_intent_status(completed.intent_id, "completed" if status == "completed" else "failed")
        return completed

    def save_artifact(self, artifact: Artifact) -> Artifact:
        self.db.execute(
            "INSERT INTO governance_artifacts (id, tool_run_id, goal_session_id, kind, locator, content_hash, owner_id, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (artifact.id, artifact.tool_run_id, artifact.goal_session_id, artifact.kind, artifact.locator,
             artifact.content_hash, artifact.owner_id, artifact.created_at),
        )
        return artifact

    def save_evaluation(self, evaluation: Evaluation) -> Evaluation:
        evaluation.validate()
        self.db.execute(
            "INSERT INTO governance_evaluations (id, goal_session_id, plan_node_id, verdict, criteria_results, evidence_ids, "
            "evaluator, confidence, recommended_recovery, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (evaluation.id, evaluation.goal_session_id, evaluation.plan_node_id, evaluation.verdict.value,
             _json([dataclass_payload(item) for item in evaluation.criteria_results]), _json(evaluation.evidence_ids),
             evaluation.evaluator, evaluation.confidence,
             evaluation.recommended_recovery.value if evaluation.recommended_recovery else None, evaluation.created_at),
        )
        return evaluation

    def save_evidence_link(self, link: EvidenceLink) -> EvidenceLink:
        self.db.execute(
            "INSERT INTO governance_evidence_links (id, goal_session_id, trace_id, claim_type, claim_id, evidence_type, evidence_id, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (link.id, link.goal_session_id, link.trace_id, link.claim_type, link.claim_id,
             link.evidence_type, link.evidence_id, link.created_at),
        )
        return link

    def has_evidence(self, evidence_id: str) -> bool:
        """Observation・Artifact・Tool Runなど、根拠IDがLedgerに存在するか確認する。"""
        row = self.db.query_one(
            "SELECT 1 AS present FROM governance_evidence_links WHERE evidence_id = ? LIMIT 1",
            (evidence_id,),
        )
        return row is not None

    def evidence_for(self, claim_type: str, claim_id: str) -> list[EvidenceLink]:
        rows = self.db.query(
            "SELECT * FROM governance_evidence_links WHERE claim_type = ? AND claim_id = ? ORDER BY created_at",
            (claim_type, claim_id),
        )
        return [
            EvidenceLink(
                id=str(row["id"]), goal_session_id=str(row["goal_session_id"]), trace_id=str(row["trace_id"]),
                claim_type=str(row["claim_type"]), claim_id=str(row["claim_id"]), evidence_type=str(row["evidence_type"]),
                evidence_id=str(row["evidence_id"]), created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    # --- memory, learning, events ------------------------------------------
    def save_memory_proposal(self, proposal: MemoryProposal) -> MemoryProposal:
        proposal.validate()
        self.db.execute(
            "INSERT INTO governance_memory_proposals (id, goal_session_id, type, content, provenance_ids, confidence, data_class, "
            "expires_at, supersedes_id, conflict_strategy, requested_by, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (proposal.id, proposal.goal_session_id, proposal.type.value, _json(proposal.content), _json(proposal.provenance_ids),
             proposal.confidence.value, proposal.data_class.value, proposal.expires_at, proposal.supersedes_id,
             proposal.conflict_strategy, proposal.requested_by, proposal.status, proposal.created_at),
        )
        return proposal

    def set_memory_proposal_status(self, proposal_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE governance_memory_proposals SET status = ?, reviewed_at = ? WHERE id = ?",
            (status, utc_now(), proposal_id),
        )

    def save_improvement_proposal(self, proposal: ImprovementProposal) -> ImprovementProposal:
        proposal.validate()
        self.db.execute(
            "INSERT INTO governance_improvement_proposals (id, goal_session_id, target_type, change_payload, evidence_ids, test_plan, "
            "rollout, status, approval_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (proposal.id, proposal.goal_session_id, proposal.target_type, _json(proposal.change), _json(proposal.evidence_ids),
             proposal.test_plan, proposal.rollout, proposal.status, proposal.approval_id, proposal.created_at),
        )
        return proposal

    def set_improvement_status(self, proposal_id: str, status: str, approval_id: str | None = None) -> None:
        self.db.execute(
            "UPDATE governance_improvement_proposals SET status = ?, approval_id = ?, reviewed_at = ? WHERE id = ?",
            (status, approval_id, utc_now(), proposal_id),
        )

    def append_event(self, event: DomainEvent) -> DomainEvent:
        event.validate()
        self.db.execute(
            "INSERT OR IGNORE INTO governance_events (event_id, type, schema_version, trace_id, goal_session_id, occurred_at, producer, payload) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (event.event_id, event.type, event.schema_version, event.trace_id, event.goal_session_id,
             event.occurred_at, event.producer, _json(event.payload)),
        )
        return event

    def enqueue_job(self, job: DurableJob) -> DurableJob:
        self.db.execute(
            "INSERT OR IGNORE INTO governance_jobs (id, kind, dedup_key, payload, status, attempts, available_at, last_error, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (job.id, job.kind, job.dedup_key, _json(job.payload), job.status, job.attempts,
             job.available_at, job.last_error, job.created_at),
        )
        existing = self.job_by_dedup(job.dedup_key)
        assert existing is not None
        return existing

    def job_by_dedup(self, dedup_key: str) -> DurableJob | None:
        row = self.db.query_one("SELECT * FROM governance_jobs WHERE dedup_key = ?", (dedup_key,))
        return self._job(row) if row else None

    def lease_next_job(self, kinds: tuple[str, ...] | None = None) -> DurableJob | None:
        now = utc_now()
        with self.db.transaction() as conn:
            where = "status = 'pending' AND available_at <= ?"
            params: list[Any] = [now]
            if kinds:
                placeholders = ",".join("?" for _ in kinds)
                where += f" AND kind IN ({placeholders})"
                params.extend(kinds)
            row = conn.execute(
                f"SELECT * FROM governance_jobs WHERE {where} ORDER BY available_at, created_at LIMIT 1", tuple(params)
            ).fetchone()
            if row is None:
                return None
            cursor = conn.execute(
                "UPDATE governance_jobs SET status = 'leased', leased_at = ?, attempts = attempts + 1 WHERE id = ? AND status = 'pending'",
                (now, row["id"]),
            )
            if cursor.rowcount != 1:
                return None
        leased = self.db.query_one("SELECT * FROM governance_jobs WHERE id = ?", (row["id"],))
        return self._job(leased) if leased else None

    def resolve_job(self, job_id: str, *, success: bool, error: str | None = None, retry_at: str | None = None) -> None:
        if retry_at:
            parse_timestamp(retry_at)
            self.db.execute(
                "UPDATE governance_jobs SET status = 'pending', available_at = ?, last_error = ?, leased_at = NULL WHERE id = ?",
                (retry_at, error, job_id),
            )
            return
        self.db.execute(
            "UPDATE governance_jobs SET status = ?, last_error = ?, completed_at = ? WHERE id = ?",
            ("completed" if success else "dead_letter", error, utc_now(), job_id),
        )

    @staticmethod
    def _job(row: dict[str, Any]) -> DurableJob:
        return DurableJob(
            id=str(row["id"]), kind=str(row["kind"]), dedup_key=str(row["dedup_key"]),
            payload=dict(_loads(row["payload"], {})), status=str(row["status"]), attempts=int(row["attempts"]),
            available_at=str(row["available_at"]), last_error=row.get("last_error"), created_at=str(row["created_at"]),
        )

    # --- preferences --------------------------------------------------------
    def set_preference(self, owner_id: str, key: str, value: Any, *, source: str) -> None:
        """Store only an explicit user or settings-API preference update."""
        if source not in {"user", "settings_api"}:
            raise ValueError("preference updates require explicit user or settings_api source")
        if not owner_id.strip() or not key.strip():
            raise ValueError("preference owner_id and key are required")
        self.db.execute(
            "INSERT INTO governance_preferences (owner_id, key, value, source, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(owner_id, key) DO UPDATE SET value = excluded.value, source = excluded.source, updated_at = excluded.updated_at",
            (owner_id, key, _json(value), source, utc_now()),
        )

    def preference(self, owner_id: str, key: str, default: Any = None) -> Any:
        row = self.db.query_one(
            "SELECT value FROM governance_preferences WHERE owner_id = ? AND key = ?",
            (owner_id, key),
        )
        return _loads(row["value"], default) if row else default

    # --- circuit breaker / observability -----------------------------------
    def circuit_state(self, scope: str) -> tuple[str, str] | None:
        row = self.db.query_one("SELECT state, reason FROM governance_circuit_breakers WHERE scope = ?", (scope,))
        return (str(row["state"]), str(row["reason"])) if row else None

    def open_circuit(self, scope: str, reason: str) -> None:
        now = utc_now()
        self.db.execute(
            "INSERT INTO governance_circuit_breakers (scope, state, reason, opened_at, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(scope) DO UPDATE SET state = excluded.state, reason = excluded.reason, opened_at = excluded.opened_at, updated_at = excluded.updated_at",
            (scope, "open", reason, now, now),
        )

    def close_circuit(self, scope: str) -> None:
        self.db.execute(
            "INSERT INTO governance_circuit_breakers (scope, state, reason, opened_at, updated_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(scope) DO UPDATE SET state = excluded.state, reason = excluded.reason, opened_at = NULL, updated_at = excluded.updated_at",
            (scope, "closed", "operator_or_recovery", None, utc_now()),
        )

    def trace(self, trace_id: str) -> dict[str, list[dict[str, Any]]]:
        """Mission Control / API 用の因果鎖。内容ではなく識別子と判断を返す。"""
        goals = self.db.query("SELECT * FROM governance_goals WHERE trace_id = ?", (trace_id,))
        goal_ids = [str(goal["id"]) for goal in goals]
        if not goal_ids:
            return {"goals": [], "events": [], "evidence": []}
        placeholders = ",".join("?" for _ in goal_ids)
        return {
            "goals": goals,
            "events": self.db.query("SELECT * FROM governance_events WHERE trace_id = ? ORDER BY occurred_at", (trace_id,)),
            "evidence": self.db.query(
                f"SELECT * FROM governance_evidence_links WHERE goal_session_id IN ({placeholders}) ORDER BY created_at",
                tuple(goal_ids),
            ),
        }


def future_iso(seconds: int) -> str:
    """テストとアダプタで使う、UTC を保つ期限生成器。"""
    from datetime import timedelta

    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()
