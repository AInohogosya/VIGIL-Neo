"""Memory, improvement, and circuit-breaker governors.

The governors only promote evaluated, provenance-backed candidates.  They never
allow a model-generated proposal to rewrite user preferences, grants, policy, or
runtime implementation by itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from vigil.agent.models import (
    Confidence,
    DataClass,
    ImprovementProposal,
    MemoryProposal,
    MemoryType,
)
from vigil.agent.store import GovernanceStore


@dataclass(frozen=True, slots=True)
class GovernorDecision:
    status: str
    reason_codes: tuple[str, ...]


class MemoryGovernor:
    """Validate a MemoryProposal before it reaches a durable memory layer."""

    def __init__(self, store: GovernanceStore) -> None:
        self.store = store

    def review(self, proposal: MemoryProposal) -> GovernorDecision:
        proposal.validate()
        reasons: list[str] = []
        if not self._provenance_exists(proposal.provenance_ids):
            reasons.append("memory.provenance_missing")
        if proposal.expires_at is not None:
            expires = datetime.fromisoformat(proposal.expires_at.replace("Z", "+00:00"))
            if expires.astimezone(UTC) <= datetime.now(UTC):
                reasons.append("memory.expired")
        if proposal.type is MemoryType.PREFERENCE and proposal.requested_by not in {"user", "settings_api"}:
            reasons.append("memory.preference_requires_explicit_user_source")
        if proposal.data_class is DataClass.SECRET and proposal.type in {MemoryType.SEMANTIC, MemoryType.PROCEDURAL}:
            reasons.append("memory.secret_scope_restricted")
        if proposal.confidence is Confidence.UNCERTAIN and proposal.type in {MemoryType.SEMANTIC, MemoryType.PROCEDURAL}:
            reasons.append("memory.confidence_insufficient")
        if proposal.conflict_strategy == "require_review":
            reasons.append("memory.review_required")
        if reasons:
            status = "rejected" if any(reason in reasons for reason in (
                "memory.provenance_missing", "memory.expired", "memory.preference_requires_explicit_user_source",
                "memory.secret_scope_restricted", "memory.confidence_insufficient",
            )) else "review_required"
            self.store.set_memory_proposal_status(proposal.id, status)
            return GovernorDecision(status=status, reason_codes=tuple(reasons))
        self.store.set_memory_proposal_status(proposal.id, "promoted")
        return GovernorDecision(status="promoted", reason_codes=("memory.promoted",))

    def _provenance_exists(self, provenance_ids: tuple[str, ...]) -> bool:
        # All proposal provenance must be traceable to at least one concrete
        # evidence record. An empty or partially unknown chain is not promotable.
        return all(self.store.has_evidence(evidence_id) for evidence_id in provenance_ids)


class ImprovementGovernor:
    """Keep self-improvement in a proposal/evaluate/approve/promote workflow."""

    _AUTO_ELIGIBLE = frozenset({"prompt", "procedure", "capability_parameter"})
    _HUMAN_ONLY = frozenset({"capability_code", "policy", "grant"})

    def __init__(self, store: GovernanceStore) -> None:
        self.store = store

    def review(self, proposal: ImprovementProposal, *, tests_passed: bool, shadow_better: bool) -> GovernorDecision:
        proposal.validate()
        if proposal.target_type in self._HUMAN_ONLY:
            self.store.set_improvement_status(proposal.id, "approval_required")
            return GovernorDecision(
                status="approval_required",
                reason_codes=("improvement.human_approval_required",),
            )
        if proposal.target_type not in self._AUTO_ELIGIBLE:
            self.store.set_improvement_status(proposal.id, "rejected")
            return GovernorDecision(status="rejected", reason_codes=("improvement.target_not_allowed",))
        if not tests_passed:
            self.store.set_improvement_status(proposal.id, "rejected")
            return GovernorDecision(status="rejected", reason_codes=("improvement.regression_or_test_failure",))
        if not shadow_better:
            self.store.set_improvement_status(proposal.id, "rejected")
            return GovernorDecision(status="rejected", reason_codes=("improvement.no_safe_improvement",))
        self.store.set_improvement_status(proposal.id, "staged")
        return GovernorDecision(status="staged", reason_codes=("improvement.staged_rollout",))

    def promote(self, proposal_id: str, approval_id: str | None) -> GovernorDecision:
        if not approval_id:
            self.store.set_improvement_status(proposal_id, "approval_required")
            return GovernorDecision(status="approval_required", reason_codes=("improvement.approval_required",))
        self.store.set_improvement_status(proposal_id, "promoted", approval_id=approval_id)
        return GovernorDecision(status="promoted", reason_codes=("improvement.promoted",))


class CircuitBreaker:
    """A durable stop switch.  Opening it never discards the current trace."""

    def __init__(self, store: GovernanceStore) -> None:
        self.store = store

    def is_open(self, scope: str) -> bool:
        state = self.store.circuit_state(scope)
        return state is not None and state[0] == "open"

    def open(self, scope: str, reason: str) -> None:
        self.store.open_circuit(scope, reason)

    def close(self, scope: str) -> None:
        self.store.close_circuit(scope)
