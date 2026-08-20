"""Deterministic Initiative Engine for durable Engagement attention."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from vigil.agency.models import (
    EngagementStatus,
    InitiativeProposal,
    ProposalMode,
    ProposalStatus,
    WakeCondition,
)
from vigil.agency.store import AgencyStore
from vigil.agent.models import new_domain_id, parse_timestamp


class InitiativeEngine:
    """Turn concrete, durable conditions into auditable attention proposals.

    It intentionally does not call a model, execute tools, or send a message.
    A proposal is only an eligible candidate for the existing attention layer.
    """

    def __init__(self, *, store: AgencyStore, enabled: bool = False) -> None:
        self.store = store
        self.enabled = enabled

    def run_once(self) -> list[InitiativeProposal]:
        if not self.enabled or self.store.autonomy_paused("local-owner"):
            return []
        created: list[InitiativeProposal] = []
        for wake in self.store.active_wake_conditions():
            if not self._is_due(wake):
                continue
            engagement = self.store.engagement(wake.engagement_id)
            if engagement is None or engagement.status in {
                EngagementStatus.PAUSED, EngagementStatus.COMPLETED,
                EngagementStatus.ABANDONED, EngagementStatus.FAILED,
            }:
                continue
            proposal = InitiativeProposal(
                id=new_domain_id("ip"),
                reason=self._reason_for(wake),
                source=wake.type,
                engagement_id=engagement.id,
                salience=self._salience_for(wake),
                urgency=self._urgency_for(wake),
                estimated_cost=float(wake.payload.get("estimated_cost", 0.0)),
                recommended_mode=ProposalMode.VERIFY if wake.type == "verification_due" else ProposalMode.RESUME,
                evidence_ids=tuple(str(item) for item in wake.payload.get("evidence_ids", [])),
                wake_condition_id=wake.id,
                expires_at=wake.payload.get("expires_at"),
            )
            saved = self.store.create_initiative_proposal(proposal)
            if saved.id == proposal.id:
                self.store.satisfy_wake_condition(wake.id)
                created.append(saved)
        return created

    def observe(
        self,
        *,
        event_type: str,
        evidence_ids: tuple[str, ...] = (),
        payload: dict[str, Any] | None = None,
    ) -> list[InitiativeProposal]:
        """Apply a concrete external observation to matching wake conditions."""
        if not self.enabled or self.store.autonomy_paused("local-owner"):
            return []
        payload = payload or {}
        created: list[InitiativeProposal] = []
        for wake in self.store.active_wake_conditions():
            if wake.type not in {"job_terminal", "approval_resolved", "user_reply", "file_changed", "evidence_added"}:
                continue
            if not self._matches(wake, event_type, payload):
                continue
            engagement = self.store.engagement(wake.engagement_id)
            if engagement is None or engagement.status in {
                EngagementStatus.PAUSED, EngagementStatus.COMPLETED,
                EngagementStatus.ABANDONED, EngagementStatus.FAILED,
            }:
                continue
            proposal = InitiativeProposal(
                id=new_domain_id("ip"), reason=self._reason_for(wake), source=event_type,
                engagement_id=engagement.id, salience=self._salience_for(wake), urgency=self._urgency_for(wake),
                estimated_cost=float(wake.payload.get("estimated_cost", 0.0)), recommended_mode=ProposalMode.RESUME,
                evidence_ids=tuple(dict.fromkeys((*wake.payload.get("evidence_ids", []), *evidence_ids))),
                wake_condition_id=wake.id,
            )
            saved = self.store.create_initiative_proposal(proposal)
            if saved.id == proposal.id:
                self.store.satisfy_wake_condition(wake.id)
                created.append(saved)
        return created

    def ranked_open_proposals(self) -> list[tuple[InitiativeProposal, float]]:
        """Return proposals ranked with the documented attention formula."""
        ranked: list[tuple[InitiativeProposal, float]] = []
        if self.store.autonomy_paused("local-owner"):
            return ranked
        for proposal in self.store.open_initiative_proposals():
            engagement = self.store.engagement(proposal.engagement_id)
            if engagement is None or engagement.status in {
                EngagementStatus.PAUSED, EngagementStatus.COMPLETED,
                EngagementStatus.ABANDONED, EngagementStatus.FAILED,
            }:
                self.store.set_proposal_status(proposal.id, ProposalStatus.SUPPRESSED)
                continue
            budget = self.store.budget_status(engagement.id)
            exhausted = any(item["consumed"] >= item["limit"] for item in budget.values())
            if exhausted:
                self.store.set_proposal_status(proposal.id, ProposalStatus.SUPPRESSED)
                continue
            # Inputs deliberately come from explicit durable state rather than a
            # model's self-reported confidence.  Higher cost/risk reduces priority.
            deadline_pressure = 0.25 if proposal.source in {"time", "deadline"} else 0.0
            evidence_bonus = min(0.2, 0.04 * len(proposal.evidence_ids))
            unblock_bonus = 0.15 if proposal.source in {"user_reply", "approval_resolved", "job_terminal"} else 0.0
            uncertainty_penalty = 0.2 if engagement.unresolved_questions else 0.0
            risk_penalty = 0.15 if engagement.status is EngagementStatus.BLOCKED else 0.0
            score = (
                proposal.salience + proposal.urgency + deadline_pressure + evidence_bonus + unblock_bonus
                - proposal.estimated_cost - uncertainty_penalty - risk_penalty
            )
            ranked.append((proposal, score))
        return sorted(ranked, key=lambda item: item[1], reverse=True)

    @staticmethod
    def _is_due(wake: WakeCondition) -> bool:
        if wake.type != "time":
            return False
        moment = wake.payload.get("at") or wake.not_before
        if not moment:
            return True
        try:
            return parse_timestamp(str(moment)) <= datetime.now(UTC)
        except ValueError:
            return False

    @staticmethod
    def _matches(wake: WakeCondition, event_type: str, payload: dict[str, Any]) -> bool:
        expected = str(wake.payload.get("event_type") or wake.type)
        if event_type != expected:
            return False
        for key in ("job_id", "context_key", "intent_id", "goal_id"):
            expected_value = wake.payload.get(key)
            if expected_value is not None and payload.get(key) != expected_value:
                return False
        if wake.type == "file_changed":
            scopes = tuple(str(item) for item in wake.payload.get("path_scope", []))
            path = str(payload.get("path", ""))
            if scopes and not any(path.startswith(scope.rstrip("*")) for scope in scopes):
                return False
        return True

    @staticmethod
    def _reason_for(wake: WakeCondition) -> str:
        labels = {
            "time": "A scheduled engagement wake condition is due.",
            "job_terminal": "A tracked background job reached a terminal state.",
            "user_reply": "A blocking user reply arrived.",
            "file_changed": "An approved watched file scope changed.",
            "approval_resolved": "A required approval was resolved.",
            "evidence_added": "New evidence satisfies a waiting condition.",
            "verification_due": "A required verification is due.",
        }
        return labels.get(wake.type, f"Wake condition {wake.type} was satisfied.")

    @staticmethod
    def _salience_for(wake: WakeCondition) -> float:
        return max(0.0, min(1.0, float(wake.payload.get("salience", 0.65))))

    @staticmethod
    def _urgency_for(wake: WakeCondition) -> float:
        default = 0.85 if wake.type in {"approval_resolved", "user_reply", "job_terminal"} else 0.55
        return max(0.0, min(1.0, float(wake.payload.get("urgency", default))))
