"""Deterministic policy decisions for Action Intents.

This module is intentionally model-free.  A language model may propose an
intent, but only this policy engine may return the authorization decision that
allows a runtime adapter to cause an external effect.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vigil.agent.models import (
    ActionIntent,
    ApprovalMode,
    Decision,
    DelegationGrant,
    Effect,
    GoalSession,
    GoalStatus,
    PolicyDecision,
    WorldState,
    new_domain_id,
    parse_timestamp,
    utc_now,
)
from vigil.agent.registry import CapabilityRegistry
from vigil.agent.store import GovernanceStore


@dataclass(frozen=True, slots=True)
class PolicyConfig:
    version: str = "v3.0.0"
    approval_for_effects: frozenset[Effect] = frozenset({Effect.PUBLISH, Effect.IRREVERSIBLE})
    max_open_questions_for_read: int = 99


class PolicyEngine:
    """Evaluate a single intent against all governance boundaries."""

    def __init__(
        self,
        *,
        store: GovernanceStore,
        registry: CapabilityRegistry,
        config: PolicyConfig | None = None,
        work_areas: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.config = config or PolicyConfig()
        # Optional live provider of (path, "ro"|"rw") pairs describing the
        # operator's registered work areas; consulted so a write inside a
        # read-only area is held with a precise reason instead of a generic
        # delegation hold.
        self._work_areas = work_areas

    def decide(self, intent: ActionIntent, *, estimated_cost: float = 0.0) -> PolicyDecision:
        reasons: list[str] = []
        approvals: list[str] = []
        now = datetime.now(UTC)
        goal = self.store.goal(intent.goal_session_id)
        if goal is None:
            return self._decision(intent, Decision.DENY, ("goal.not_found",))
        if goal.status in {GoalStatus.PAUSED, GoalStatus.CANCELLED, GoalStatus.COMPLETED}:
            return self._decision(intent, Decision.DENY, ("goal.not_executable",))
        if self._is_circuit_open(goal, intent):
            return self._decision(intent, Decision.HOLD, ("circuit_breaker.open",))
        initiative_reason = self._initiative_reason(goal, intent)
        if initiative_reason:
            return self._decision(intent, Decision.HOLD, (initiative_reason,))
        try:
            expires = parse_timestamp(intent.expires_at)
        except ValueError:
            return self._decision(intent, Decision.DENY, ("intent.invalid_expiry",))
        if expires <= now:
            return self._decision(intent, Decision.DENY, ("intent.expired",))
        try:
            selection = self.registry.validate_intent(intent)
        except Exception as exc:  # validation errors must become durable policy decisions
            return self._decision(intent, Decision.DENY, (f"capability.invalid:{type(exc).__name__}",))
        if estimated_cost < 0 or estimated_cost > selection.plan_node.budget_cap:
            return self._decision(intent, Decision.HOLD, ("budget.plan_node_exceeded",))
        if estimated_cost > goal.budget_reservation:
            return self._decision(intent, Decision.HOLD, ("budget.goal_reservation_exceeded",))
        state = self.store.world_state(goal.id)
        evidence_decision = self._evidence_decision(intent, state)
        if evidence_decision is not None:
            return self._decision(intent, evidence_decision, ("evidence.insufficient",))
        if intent.effect is Effect.MESSAGE and goal.communication_mode == "silent":
            return self._decision(intent, Decision.DENY, ("communication.silent",))
        if goal.communication_mode == "silent" and intent.effect in {Effect.PUBLISH, Effect.IRREVERSIBLE}:
            return self._decision(intent, Decision.HOLD, ("communication.silent_requires_human",))
        grant = self._resolve_grant(goal, intent)
        if intent.effect is not Effect.READ:
            if grant is None:
                if self._target_in_read_only_area(intent):
                    return self._decision(intent, Decision.HOLD, ("workarea.read_only",))
                return self._decision(intent, Decision.HOLD, ("delegation.grant_required",), ("grant",))
            grant_reason = self._validate_grant(grant, intent, estimated_cost)
            if grant_reason:
                return self._decision(intent, Decision.DENY, (grant_reason,))
            if grant.approval_mode in {ApprovalMode.PER_INTENT, ApprovalMode.PER_RUN} and not intent.approval_id:
                approvals.append("intent_approval")
        if intent.effect in self.config.approval_for_effects and not intent.approval_id:
            approvals.append("intent_approval")
        if intent.target.visibility == "public" and not intent.approval_id:
            approvals.append("public_visibility_approval")
        if approvals:
            return self._decision(intent, Decision.HOLD, ("approval.required",), tuple(sorted(set(approvals))))
        reasons.append("policy.allowed")
        return self._decision(intent, Decision.ALLOW, tuple(reasons), allowed_at=utc_now())

    def _is_circuit_open(self, goal: GoalSession, intent: ActionIntent) -> bool:
        scopes = (f"goal:{goal.id}", f"capability:{intent.capability_id}", f"owner:{goal.owner_id}")
        return any((state := self.store.circuit_state(scope)) is not None and state[0] == "open" for scope in scopes)

    def _initiative_reason(self, goal: GoalSession, intent: ActionIntent) -> str | None:
        """Validate an autonomous continuation's durable causal chain.

        Existing interactive and legacy scheduler calls retain compatibility.  Once
        an action claims an Engagement or Initiative Proposal, all links must be
        valid and open; model output cannot manufacture a stale or unrelated
        proposal to broaden its authority.
        """
        has_any = any((intent.engagement_id, intent.initiative_proposal_id, intent.wake_condition_id))
        if not has_any:
            return None
        if not intent.engagement_id or not intent.initiative_proposal_id:
            return "agency.initiative_trace_incomplete"
        engagement = self.store.db.query_one(
            "SELECT goal_session_id, status FROM governance_engagements WHERE id=?", (intent.engagement_id,)
        )
        if engagement is None or str(engagement["goal_session_id"]) != goal.id:
            return "agency.engagement_not_authorized_for_goal"
        if str(engagement["status"]) in {"paused", "completed", "abandoned", "failed"}:
            return "agency.engagement_not_active"
        proposal = self.store.db.query_one(
            "SELECT engagement_id, status, wake_condition_id FROM governance_initiative_proposals WHERE id=?",
            (intent.initiative_proposal_id,),
        )
        if proposal is None or str(proposal["engagement_id"]) != intent.engagement_id:
            return "agency.initiative_not_authorized"
        if str(proposal["status"]) != "open":
            return "agency.initiative_not_open"
        if intent.wake_condition_id and str(proposal.get("wake_condition_id") or "") != intent.wake_condition_id:
            return "agency.wake_condition_mismatch"
        return None

    def _evidence_decision(self, intent: ActionIntent, state: WorldState | None) -> Decision | None:
        # Incomplete observation is permitted only for read-only discovery.  A
        # hypothesis or unresolved critical question can never authorize an
        # externally visible or irreversible effect.
        if intent.effect is Effect.READ:
            return None
        if not intent.required_evidence_ids:
            return Decision.HOLD
        if any(not self.store.has_evidence(evidence_id) for evidence_id in intent.required_evidence_ids):
            return Decision.HOLD
        if state is None:
            return Decision.HOLD
        if any(question.critical and intent.effect in question.blocks_effects for question in state.open_questions):
            return Decision.HOLD
        if intent.effect in {Effect.PUBLISH, Effect.IRREVERSIBLE} and state.hypotheses:
            return Decision.HOLD
        return None

    def _resolve_grant(self, goal: GoalSession, intent: ActionIntent) -> DelegationGrant | None:
        if not intent.grant_ref:
            return None
        grant = self.store.grant(intent.grant_ref)
        if grant is None or grant.owner_id != goal.owner_id:
            return None
        return grant

    def _target_in_read_only_area(self, intent: ActionIntent) -> bool:
        """True when the intent targets a file inside a read-only work area."""
        if self._work_areas is None or intent.target.kind != "file":
            return False
        try:
            areas = self._work_areas() or ()
            target = Path(str(intent.target.locator)).resolve()
        except Exception:  # noqa: BLE001 - a broken provider must never allow a write
            return False
        best: tuple[int, str] | None = None
        for entry in areas:
            path, mode = entry
            try:
                root = Path(str(path)).resolve()
            except OSError:
                continue
            if target == root or target.is_relative_to(root):
                length = len(root.parts)
                if best is None or length > best[0]:
                    best = (length, str(mode))
        return best is not None and best[1] != "rw"

    def _validate_grant(self, grant: DelegationGrant, intent: ActionIntent, estimated_cost: float) -> str | None:
        now = datetime.now(UTC)
        if grant.revoked_at is not None:
            return "delegation.revoked"
        if not (parse_timestamp(grant.valid_from) <= now <= parse_timestamp(grant.valid_until)):
            return "delegation.expired_or_not_yet_valid"
        if intent.effect not in grant.effects:
            return "delegation.effect_not_allowed"
        if not any(fnmatch.fnmatch(intent.capability_id, pattern) for pattern in grant.capability_patterns):
            return "delegation.capability_not_allowed"
        if not any(fnmatch.fnmatch(intent.target.locator, pattern) for pattern in grant.target_scope):
            return "delegation.target_not_allowed"
        if intent.target.visibility == "public" and grant.visibility != "public":
            return "delegation.visibility_not_allowed"
        executions, spent = self.store.grant_usage(grant.id)
        if executions >= grant.max_executions:
            return "delegation.execution_limit_exhausted"
        if spent + estimated_cost > grant.max_cost:
            return "delegation.cost_limit_exhausted"
        return None

    def _decision(
        self,
        intent: ActionIntent,
        decision: Decision,
        reason_codes: tuple[str, ...],
        approvals: tuple[str, ...] = (),
        *,
        allowed_at: str | None = None,
    ) -> PolicyDecision:
        result = PolicyDecision(
            id=new_domain_id("pdec"),
            intent_id=intent.id,
            decision=decision,
            reason_codes=reason_codes,
            policy_version=self.config.version,
            required_approvals=approvals,
            allowed_at=allowed_at,
        )
        self.store.save_policy_decision(result)
        return result
