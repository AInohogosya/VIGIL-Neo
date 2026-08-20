"""Lifecycle manager for durable, governed Engagements."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from vigil.agency.models import (
    TERMINAL_ENGAGEMENT_STATUSES,
    Engagement,
    EngagementObservation,
    EngagementStatus,
    EngagementStep,
    StepStatus,
    WakeCondition,
)
from vigil.agency.store import AgencyStore
from vigil.agent.models import EvidenceLink, new_domain_id, utc_now
from vigil.agent.orchestrator import GoalOrchestrator

_ALLOWED: dict[EngagementStatus, frozenset[EngagementStatus]] = {
    EngagementStatus.PROPOSED: frozenset({EngagementStatus.ACCEPTED, EngagementStatus.ABANDONED, EngagementStatus.PAUSED}),
    EngagementStatus.ACCEPTED: frozenset({EngagementStatus.PLANNING, EngagementStatus.PAUSED, EngagementStatus.ABANDONED}),
    EngagementStatus.PLANNING: frozenset({EngagementStatus.ACTIVE, EngagementStatus.WAITING, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.PAUSED, EngagementStatus.FAILED, EngagementStatus.ABANDONED}),
    EngagementStatus.ACTIVE: frozenset({EngagementStatus.PLANNING, EngagementStatus.WAITING, EngagementStatus.VERIFYING, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.PAUSED, EngagementStatus.FAILED, EngagementStatus.ABANDONED}),
    EngagementStatus.WAITING: frozenset({EngagementStatus.PLANNING, EngagementStatus.ACTIVE, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.PAUSED, EngagementStatus.ABANDONED}),
    EngagementStatus.VERIFYING: frozenset({EngagementStatus.COMPLETED, EngagementStatus.PLANNING, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.PAUSED, EngagementStatus.FAILED, EngagementStatus.ABANDONED}),
    EngagementStatus.BLOCKED: frozenset({EngagementStatus.PLANNING, EngagementStatus.WAITING, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.PAUSED, EngagementStatus.ABANDONED, EngagementStatus.FAILED}),
    EngagementStatus.NEEDS_APPROVAL: frozenset({EngagementStatus.PLANNING, EngagementStatus.WAITING, EngagementStatus.PAUSED, EngagementStatus.ABANDONED}),
    EngagementStatus.PAUSED: frozenset({EngagementStatus.PLANNING, EngagementStatus.WAITING, EngagementStatus.ABANDONED}),
    EngagementStatus.COMPLETED: frozenset(),
    EngagementStatus.ABANDONED: frozenset(),
    EngagementStatus.FAILED: frozenset({EngagementStatus.PLANNING, EngagementStatus.ABANDONED}),
}


class EngagementLifecycle:
    """Own explicit work state without granting or executing effects."""

    def __init__(self, *, store: AgencyStore, orchestrator: GoalOrchestrator) -> None:
        self.store = store
        self.orchestrator = orchestrator

    def create(
        self,
        *,
        correlation_key: str,
        title: str,
        desired_outcome: str,
        completion_criteria: tuple[str, ...],
        origin: dict,
        authorized_scope: dict,
        budget: dict[str, float],
        communication_mode: str = "responses_only",
    ) -> Engagement:
        """Create a goal-backed Engagement from a user or approved trigger."""
        goal = self.orchestrator.ensure_goal(
            correlation_key=correlation_key,
            title=title,
            goal_text=desired_outcome,
            communication_mode="silent" if communication_mode == "silent" else "normal",
            autonomy_profile="bounded",
        )
        engagement = Engagement(
            id=new_domain_id("eng"), goal_session_id=goal.id, owner_id=goal.owner_id,
            title=title, desired_outcome=desired_outcome, completion_criteria=completion_criteria,
            origin=origin, authorized_scope=authorized_scope, budget=budget,
            communication_mode=communication_mode,
        )
        created = self.store.create_engagement(engagement)
        self._event(created, "engagement.created", {"origin": origin.get("type", "unknown")})
        return created

    def accept(self, engagement_id: str) -> Engagement:
        return self.transition(engagement_id, EngagementStatus.ACCEPTED, progress=True)

    def plan(self, engagement_id: str, steps: Iterable[EngagementStep]) -> Engagement:
        engagement = self._require(engagement_id)
        if engagement.status not in {
            EngagementStatus.ACCEPTED, EngagementStatus.PLANNING, EngagementStatus.ACTIVE,
            EngagementStatus.WAITING, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL,
            EngagementStatus.PAUSED, EngagementStatus.FAILED,
        }:
            raise RuntimeError(f"engagement {engagement_id} cannot be planned from {engagement.status.value}")
        revision = engagement.plan_revision + 1
        prepared = tuple(replace(step, engagement_id=engagement_id, revision=revision) for step in steps)
        self.store.save_steps(engagement_id, revision, prepared)
        refreshed = self._require(engagement_id)
        if refreshed.status is not EngagementStatus.PLANNING:
            refreshed = self.transition(engagement_id, EngagementStatus.PLANNING, progress=True, force=True)
        self._event(refreshed, "engagement.plan_saved", {"revision": revision, "steps": len(prepared)})
        return refreshed

    def transition(
        self,
        engagement_id: str,
        target: EngagementStatus,
        *,
        active_step_id: str | None = None,
        final_disposition: str | None = None,
        unresolved_questions: tuple[str, ...] | None = None,
        progress: bool = False,
        force: bool = False,
    ) -> Engagement:
        current = self._require(engagement_id)
        if not force and target != current.status and target not in _ALLOWED[current.status]:
            raise RuntimeError(f"invalid engagement transition: {current.status.value} -> {target.value}")
        changed = self.store.transition_engagement(
            engagement_id, target, expected_revision=current.revision, active_step_id=active_step_id,
            final_disposition=final_disposition, unresolved_questions=unresolved_questions, progress=progress,
        )
        if target in TERMINAL_ENGAGEMENT_STATUSES:
            self.store.cancel_wake_conditions(engagement_id)
        self._event(changed, "engagement.transitioned", {"from": current.status.value, "to": target.value})
        return changed

    def next_runnable_step(self, engagement_id: str) -> EngagementStep | None:
        steps = self.store.steps(engagement_id)
        completed = {step.id for step in steps if step.status in {StepStatus.COMPLETED, StepStatus.SKIPPED}}
        for step in steps:
            if step.status is StepStatus.PENDING and set(step.depends_on).issubset(completed):
                return step
        return None

    def activate_step(self, engagement_id: str, step_id: str, *, idempotency_key: str) -> EngagementStep:
        self._require(engagement_id)
        step = self.store.step(step_id)
        if step is None or step.engagement_id != engagement_id:
            raise KeyError(f"unknown step {step_id} for engagement {engagement_id}")
        if step.status not in {StepStatus.PENDING, StepStatus.OUTCOME_UNKNOWN}:
            raise RuntimeError(f"step {step_id} is not activatable")
        self.transition(engagement_id, EngagementStatus.ACTIVE, active_step_id=step_id, progress=True, force=True)
        changed = self.store.update_step(step_id, StepStatus.ACTIVE, idempotency_key=idempotency_key)
        self._event(self._require(engagement_id), "engagement.step_activated", {"step_id": step_id})
        return changed

    def checkpoint_step(
        self,
        engagement_id: str,
        step_id: str,
        *,
        status: StepStatus,
        evidence_ids: tuple[str, ...],
        summary: str,
        wake: WakeCondition | None = None,
    ) -> Engagement:
        step = self.store.step(step_id)
        if step is None or step.engagement_id != engagement_id:
            raise KeyError(f"unknown step {step_id} for engagement {engagement_id}")
        changed_step = self.store.update_step(step_id, status, evidence_ids=evidence_ids, summary=summary)
        engagement = self._require(engagement_id)
        if evidence_ids:
            observation = EngagementObservation(
                id=new_domain_id("eobs"), engagement_id=engagement_id, kind="step_receipt",
                claim=summary or f"Step {changed_step.title} reached {status.value}", evidence_ids=evidence_ids,
                confidence="verified" if status is StepStatus.COMPLETED else "uncertain",
            )
            self.store.add_observation(observation)
            for evidence_id in evidence_ids:
                self.orchestrator.store.save_evidence_link(
                    EvidenceLink(
                        id=new_domain_id("elink"), goal_session_id=engagement.goal_session_id,
                        trace_id=self._goal_trace(engagement.goal_session_id), claim_type="engagement_step",
                        claim_id=step_id, evidence_type="engagement_observation", evidence_id=evidence_id,
                    )
                )
        if wake is not None:
            self.store.create_wake_condition(wake)
        if status is StepStatus.BLOCKED:
            updated = self.transition(
                engagement_id, EngagementStatus.BLOCKED, active_step_id=step_id,
                unresolved_questions=(summary,) if summary else engagement.unresolved_questions,
                force=True,
            )
        elif status is StepStatus.OUTCOME_UNKNOWN:
            updated = self.transition(engagement_id, EngagementStatus.BLOCKED, active_step_id=step_id, force=True)
        elif status is StepStatus.FAILED:
            updated = self.transition(engagement_id, EngagementStatus.PLANNING, active_step_id=None, force=True)
        elif self.next_runnable_step(engagement_id) is None and all(
            item.status in {StepStatus.COMPLETED, StepStatus.SKIPPED} for item in self.store.steps(engagement_id)
        ):
            updated = self.transition(engagement_id, EngagementStatus.VERIFYING, active_step_id=None, progress=True, force=True)
        else:
            updated = self.transition(engagement_id, EngagementStatus.PLANNING, active_step_id=None, progress=True, force=True)
        self._event(updated, "engagement.step_checkpointed", {"step_id": step_id, "status": status.value})
        return updated

    def pause(self, engagement_id: str) -> Engagement:
        return self.transition(engagement_id, EngagementStatus.PAUSED, force=True)

    def resume(self, engagement_id: str) -> Engagement:
        engagement = self._require(engagement_id)
        if engagement.status not in {EngagementStatus.PAUSED, EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL, EngagementStatus.WAITING}:
            raise RuntimeError("only paused, blocked, approval, or waiting engagements may be resumed")
        return self.transition(engagement_id, EngagementStatus.PLANNING, force=True)

    def abandon(self, engagement_id: str, reason: str) -> Engagement:
        return self.transition(engagement_id, EngagementStatus.ABANDONED, final_disposition=reason, force=True)

    def recover_after_restart(self) -> list[Engagement]:
        """Reconcile in-flight state without treating a lost process as failure.

        A started idempotent operation with a completed Tool Run is marked complete
        from evidence.  Any still-running/ambiguous operation remains explicitly
        ``outcome_unknown`` and must not be retried blindly.
        """
        recovered: list[Engagement] = []
        for engagement in self.store.recoverable_engagements():
            active = engagement.active_step_id and self.store.step(engagement.active_step_id)
            if active and active.status is StepStatus.ACTIVE:
                run = self.orchestrator.store.tool_run_by_idempotency(active.idempotency_key) if active.idempotency_key else None
                if run and run.status == "completed":
                    self.store.update_step(
                        active.id, StepStatus.COMPLETED, evidence_ids=(run.id,),
                        summary="Recovered completed tool run from durable receipt.",
                    )
                    engagement = self.transition(engagement.id, EngagementStatus.PLANNING, active_step_id=None, progress=True, force=True)
                else:
                    self.store.update_step(
                        active.id, StepStatus.OUTCOME_UNKNOWN,
                        summary="Process stopped after invocation; external outcome is unknown and was not retried.",
                    )
                    engagement = self.transition(
                        engagement.id, EngagementStatus.BLOCKED, active_step_id=active.id,
                        unresolved_questions=("External operation outcome is unknown; human resolution may be required.",),
                        force=True,
                    )
            recovered.append(engagement)
        return recovered

    def _require(self, engagement_id: str) -> Engagement:
        engagement = self.store.engagement(engagement_id)
        if engagement is None:
            raise KeyError(f"unknown engagement: {engagement_id}")
        return engagement

    def _goal_trace(self, goal_id: str) -> str:
        goal = self.orchestrator.store.goal(goal_id)
        if goal is None:
            raise KeyError(f"unknown goal: {goal_id}")
        return goal.trace_id

    def _event(self, engagement: Engagement, type_: str, payload: dict) -> None:
        goal = self.orchestrator.store.goal(engagement.goal_session_id)
        if goal is None:
            return
        self.orchestrator.store.append_event(
            __import__("vigil.agent.models", fromlist=["DomainEvent"]).DomainEvent(
                event_id=new_domain_id("event"), type=type_, schema_version=1, trace_id=goal.trace_id,
                goal_session_id=goal.id, occurred_at=utc_now(), producer="engagement_lifecycle", payload={"engagement_id": engagement.id, **payload},
            )
        )
