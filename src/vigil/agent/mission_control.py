"""Application service backing a Mission Control UI or HTTP adapter.

The service intentionally exposes structured records only.  It cannot bypass the
Policy Engine or directly invoke an Executor, so an operator surface remains a
control plane rather than an alternate execution path.
"""

from __future__ import annotations

from typing import Any

from vigil.agent.models import DelegationGrant, GoalSession, GoalStatus
from vigil.agent.orchestrator import GoalOrchestrator
from vigil.agent.store import GovernanceStore


class MissionControlService:
    """Goals, approvals, evidence, preferences, and operations control plane."""

    def __init__(self, *, store: GovernanceStore, orchestrator: GoalOrchestrator | None = None) -> None:
        self.store = store
        self.orchestrator = orchestrator

    # Goals API
    def goal(self, goal_id: str) -> GoalSession:
        goal = self.store.goal(goal_id)
        if goal is None:
            raise KeyError(f"unknown goal session: {goal_id}")
        return goal

    def pause_goal(self, goal_id: str, *, reason: str) -> GoalSession:
        goal = self.goal(goal_id)
        self.store.open_circuit(f"goal:{goal.id}", f"operator_pause:{reason[:300]}")
        if goal.status is GoalStatus.PAUSED:
            return goal
        return self.store.transition_goal(goal.id, GoalStatus.PAUSED)

    def resume_goal(self, goal_id: str) -> GoalSession:
        goal = self.goal(goal_id)
        self.store.close_circuit(f"goal:{goal.id}")
        if goal.status is GoalStatus.WAITING and self.orchestrator is not None:
            return self.orchestrator.resume_waiting_goal(goal.id)
        if goal.status is GoalStatus.PAUSED:
            return self.store.transition_goal(goal.id, GoalStatus.PLANNING)
        raise RuntimeError(f"goal {goal_id} cannot be resumed from {goal.status.value}")

    def cancel_goal(self, goal_id: str) -> GoalSession:
        goal = self.goal(goal_id)
        if goal.status is GoalStatus.CANCELLED:
            return goal
        return self.store.transition_goal(goal.id, GoalStatus.CANCELLED)

    # Approval / delegation API
    def create_grant(self, grant: DelegationGrant) -> DelegationGrant:
        return self.store.create_grant(grant)

    def revoke_grant(self, grant_id: str) -> DelegationGrant:
        return self.store.revoke_grant(grant_id)

    # Memory API
    def set_preference(self, owner_id: str, key: str, value: Any, *, source: str = "settings_api") -> None:
        self.store.set_preference(owner_id, key, value, source=source)

    def preference(self, owner_id: str, key: str, default: Any = None) -> Any:
        return self.store.preference(owner_id, key, default)

    # Evidence / operations API
    def trace(self, trace_id: str) -> dict[str, list[dict[str, Any]]]:
        return self.store.trace(trace_id)

    def circuit(self, scope: str) -> tuple[str, str] | None:
        return self.store.circuit_state(scope)

    def close_circuit(self, scope: str) -> None:
        self.store.close_circuit(scope)
