"""SQLite repository for durable Engagement operational state.

This layer is deterministic and side-effect free.  It records why work may be
resumed, uses compare-and-swap revisions for lifecycle transitions, and uses a
short attention lease to keep concurrent ticks from advancing the same work.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from vigil.agency.models import (
    AttentionLease,
    CodingManifest,
    CommunicationClass,
    CommunicationContract,
    CommunicationObligation,
    Engagement,
    EngagementObservation,
    EngagementStatus,
    EngagementStep,
    InitiativeProposal,
    ObligationStatus,
    ProposalMode,
    ProposalStatus,
    StepStatus,
    VerificationEvaluation,
    VerificationStatus,
    WakeCondition,
    WakeStatus,
    dataclass_payload,
)
from vigil.agent.models import new_domain_id, parse_timestamp, utc_now
from vigil.agent.store import GovernanceStore


class ConcurrentEngagementUpdate(RuntimeError):
    """A different tick advanced the Engagement before this operation completed."""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value) if value is not None else fallback
    except (TypeError, json.JSONDecodeError):
        return fallback


def _engagement(row: dict[str, Any]) -> Engagement:
    return Engagement(
        id=str(row["id"]), goal_session_id=str(row["goal_session_id"]), owner_id=str(row["owner_id"]),
        title=str(row["title"]), desired_outcome=str(row["desired_outcome"]),
        completion_criteria=tuple(str(item) for item in _loads(row["completion_criteria"], [])),
        origin=dict(_loads(row["origin"], {})), authorized_scope=dict(_loads(row["authorized_scope"], {})),
        budget={str(key): float(value) for key, value in dict(_loads(row["budget"], {})).items()},
        status=EngagementStatus(str(row["status"])), plan_revision=int(row["plan_revision"]),
        active_step_id=row.get("active_step_id"),
        unresolved_questions=tuple(str(item) for item in _loads(row["unresolved_questions"], [])),
        dependencies=tuple(str(item) for item in _loads(row["dependencies"], [])),
        communication_mode=str(row["communication_mode"]),
        last_meaningful_progress_at=str(row["last_meaningful_progress_at"]),
        final_disposition=str(row.get("final_disposition") or ""), revision=int(row["revision"]),
        created_at=str(row["created_at"]), updated_at=str(row["updated_at"]),
    )


def _step(row: dict[str, Any]) -> EngagementStep:
    payload = dict(_loads(row["payload"], {}))
    return EngagementStep(
        id=str(row["id"]), engagement_id=str(row["engagement_id"]), revision=int(row["revision"]),
        ordinal=int(row["ordinal"]), title=str(payload["title"]), kind=str(payload["kind"]),
        depends_on=tuple(str(item) for item in payload.get("depends_on", [])),
        expected_paths=tuple(str(item) for item in payload.get("expected_paths", [])),
        invariants=tuple(str(item) for item in payload.get("invariants", [])),
        verification=dict(payload.get("verification", {})), risk_level=str(payload.get("risk_level", "low")),
        rollback=str(payload.get("rollback", "none")), status=StepStatus(str(row["status"])),
        result_evidence_ids=tuple(str(item) for item in _loads(row.get("result_evidence_ids"), [])),
        result_summary=str(row.get("result_summary") or ""), idempotency_key=str(row.get("idempotency_key") or ""),
        started_at=row.get("started_at"), completed_at=row.get("completed_at"),
    )


def _wake(row: dict[str, Any]) -> WakeCondition:
    return WakeCondition(
        id=str(row["id"]), engagement_id=str(row["engagement_id"]), type=str(row["type"]),
        payload=dict(_loads(row["payload"], {})), status=WakeStatus(str(row["status"])),
        not_before=row.get("not_before"), dedup_key=str(row.get("dedup_key") or ""),
        created_at=str(row["created_at"]), satisfied_at=row.get("satisfied_at"),
    )


def _proposal(row: dict[str, Any]) -> InitiativeProposal:
    return InitiativeProposal(
        id=str(row["id"]), reason=str(row["reason"]), source=str(row["source"]),
        engagement_id=str(row["engagement_id"]), salience=float(row["salience"]), urgency=float(row["urgency"]),
        estimated_cost=float(row["estimated_cost"]), recommended_mode=ProposalMode(str(row["recommended_mode"])),
        evidence_ids=tuple(str(item) for item in _loads(row["evidence_ids"], [])),
        wake_condition_id=row.get("wake_condition_id"), status=ProposalStatus(str(row["status"])),
        expires_at=row.get("expires_at"), created_at=str(row["created_at"]),
    )


def _contract(row: dict[str, Any]) -> CommunicationContract:
    return CommunicationContract(
        id=str(row["id"]), owner_id=str(row["owner_id"]), channel=str(row["channel"]),
        recipient_scope=str(row["recipient_scope"]), initiative=str(row["initiative"]),
        quiet_hours_start=str(row["quiet_hours_start"]), quiet_hours_end=str(row["quiet_hours_end"]),
        timezone=str(row["timezone"]), minimum_update_interval_minutes=int(row["minimum_update_interval_minutes"]),
        follow_up_limit=int(row["follow_up_limit"]), urgent_bypass=bool(row["urgent_bypass"]),
        allowed_content=tuple(str(item) for item in _loads(row["allowed_content"], [])),
        requires_approval=tuple(str(item) for item in _loads(row["requires_approval"], [])),
        enabled=bool(row["enabled"]), updated_at=str(row["updated_at"]),
    )


def _obligation(row: dict[str, Any]) -> CommunicationObligation:
    return CommunicationObligation(
        id=str(row["id"]), engagement_id=str(row["engagement_id"]), contract_id=str(row["contract_id"]),
        communication_class=CommunicationClass(str(row["communication_class"])), context_key=str(row["context_key"]),
        content_digest=str(row["content_digest"]), content=str(row.get("content") or ""),
        initiative_proposal_id=row.get("initiative_proposal_id"), due_at=row.get("due_at"), follow_up_of=row.get("follow_up_of"),
        follow_up_count=int(row["follow_up_count"]), status=ObligationStatus(str(row["status"])),
        delivery_idempotency_key=str(row["delivery_idempotency_key"]), created_at=str(row["created_at"]), sent_at=row.get("sent_at"),
    )


def _manifest(row: dict[str, Any]) -> CodingManifest:
    return CodingManifest(
        id=str(row["id"]), engagement_id=str(row["engagement_id"]), workspace_root=str(row["workspace_root"]),
        repository_identity=str(row["repository_identity"]), branch=str(row["branch"]),
        permitted_paths=tuple(str(item) for item in _loads(row["permitted_paths"], [])),
        prohibited_paths=tuple(str(item) for item in _loads(row["prohibited_paths"], [])),
        commands={str(key): tuple(str(arg) for arg in value) for key, value in dict(_loads(row["commands"], {})).items()},
        allow_commits=bool(row["allow_commits"]), allow_dependency_changes=bool(row["allow_dependency_changes"]),
        max_changed_files=int(row["max_changed_files"]), max_diff_lines=int(row["max_diff_lines"]),
        allow_network=bool(row["allow_network"]), created_at=str(row["created_at"]),
    )


class AgencyStore:
    """Persistence API for the human-cadence agency layer."""

    def __init__(self, governance: GovernanceStore) -> None:
        self.governance = governance
        self.db = governance.db

    # --- engagements -----------------------------------------------------
    def create_engagement(self, engagement: Engagement) -> Engagement:
        engagement.validate()
        self.db.execute(
            "INSERT INTO governance_engagements (id, goal_session_id, owner_id, title, desired_outcome, "
            "completion_criteria, origin, authorized_scope, budget, status, plan_revision, active_step_id, "
            "unresolved_questions, dependencies, communication_mode, last_meaningful_progress_at, final_disposition, "
            "revision, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                engagement.id, engagement.goal_session_id, engagement.owner_id, engagement.title,
                engagement.desired_outcome, _json(engagement.completion_criteria), _json(engagement.origin),
                _json(engagement.authorized_scope), _json(engagement.budget), engagement.status.value,
                engagement.plan_revision, engagement.active_step_id, _json(engagement.unresolved_questions),
                _json(engagement.dependencies), engagement.communication_mode, engagement.last_meaningful_progress_at,
                engagement.final_disposition, engagement.revision, engagement.created_at, engagement.updated_at,
            ),
        )
        for kind, limit in engagement.budget.items():
            self.db.execute(
                "INSERT INTO governance_resource_budgets (engagement_id, kind, limit_value, consumed_value, updated_at) VALUES (?,?,?,?,?)",
                (engagement.id, str(kind), float(limit), 0.0, engagement.created_at),
            )
        return engagement

    def engagement(self, engagement_id: str) -> Engagement | None:
        row = self.db.query_one("SELECT * FROM governance_engagements WHERE id = ?", (engagement_id,))
        return _engagement(row) if row else None

    def engagements(self, *, statuses: tuple[EngagementStatus, ...] | None = None) -> list[Engagement]:
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            rows = self.db.query(
                f"SELECT * FROM governance_engagements WHERE status IN ({placeholders}) ORDER BY updated_at",  # noqa: S608
                tuple(status.value for status in statuses),
            )
        else:
            rows = self.db.query("SELECT * FROM governance_engagements ORDER BY updated_at")
        return [_engagement(row) for row in rows]

    def update_engagement(self, engagement: Engagement, *, expected_revision: int) -> Engagement:
        engagement.validate()
        if expected_revision != engagement.revision:
            raise ConcurrentEngagementUpdate("updated record must be based on its current revision")
        updated = replace(engagement, revision=engagement.revision + 1, updated_at=utc_now())
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE governance_engagements SET status=?, plan_revision=?, active_step_id=?, unresolved_questions=?, "
                "dependencies=?, communication_mode=?, last_meaningful_progress_at=?, final_disposition=?, revision=?, updated_at=? "
                "WHERE id=? AND revision=?",
                (
                    updated.status.value, updated.plan_revision, updated.active_step_id,
                    _json(updated.unresolved_questions), _json(updated.dependencies), updated.communication_mode,
                    updated.last_meaningful_progress_at, updated.final_disposition, updated.revision, updated.updated_at,
                    updated.id, expected_revision,
                ),
            )
            if cursor.rowcount != 1:
                raise ConcurrentEngagementUpdate(f"engagement {engagement.id} changed concurrently")
        return updated

    def transition_engagement(
        self,
        engagement_id: str,
        target: EngagementStatus,
        *,
        expected_revision: int | None = None,
        active_step_id: str | None = None,
        final_disposition: str | None = None,
        unresolved_questions: tuple[str, ...] | None = None,
        progress: bool = False,
    ) -> Engagement:
        current = self.engagement(engagement_id)
        if current is None:
            raise KeyError(f"unknown engagement: {engagement_id}")
        if expected_revision is not None and current.revision != expected_revision:
            raise ConcurrentEngagementUpdate(f"engagement {engagement_id} changed concurrently")
        replacement = replace(
            current,
            status=target,
            active_step_id=active_step_id if active_step_id is not None else current.active_step_id,
            final_disposition=final_disposition if final_disposition is not None else current.final_disposition,
            unresolved_questions=unresolved_questions if unresolved_questions is not None else current.unresolved_questions,
            last_meaningful_progress_at=utc_now() if progress else current.last_meaningful_progress_at,
        )
        return self.update_engagement(replacement, expected_revision=current.revision)

    # --- plan steps and observations ------------------------------------
    def save_steps(self, engagement_id: str, revision: int, steps: tuple[EngagementStep, ...]) -> None:
        if not steps:
            raise ValueError("engagement plan requires at least one step")
        for step in steps:
            step.validate()
            if step.engagement_id != engagement_id or step.revision != revision:
                raise ValueError("step does not belong to the engagement plan revision")
        ids = {step.id for step in steps}
        if len(ids) != len(steps):
            raise ValueError("engagement step ids must be unique")
        with self.db.transaction() as conn:
            for step in steps:
                conn.execute(
                    "INSERT INTO governance_engagement_steps (id, engagement_id, revision, ordinal, payload, status, "
                    "result_evidence_ids, result_summary, idempotency_key, started_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        step.id, step.engagement_id, step.revision, step.ordinal, _json(dataclass_payload(step)),
                        step.status.value, _json(step.result_evidence_ids), step.result_summary, step.idempotency_key,
                        step.started_at, step.completed_at,
                    ),
                )
            cursor = conn.execute(
                "UPDATE governance_engagements SET plan_revision=?, revision=revision+1, updated_at=? WHERE id=? AND plan_revision < ?",
                (revision, utc_now(), engagement_id, revision),
            )
            if cursor.rowcount != 1:
                raise ConcurrentEngagementUpdate("engagement plan changed concurrently")

    def steps(self, engagement_id: str, *, revision: int | None = None) -> list[EngagementStep]:
        if revision is None:
            row = self.engagement(engagement_id)
            if row is None:
                return []
            revision = row.plan_revision
        rows = self.db.query(
            "SELECT * FROM governance_engagement_steps WHERE engagement_id=? AND revision=? ORDER BY ordinal",
            (engagement_id, revision),
        )
        return [_step(row) for row in rows]

    def step(self, step_id: str) -> EngagementStep | None:
        row = self.db.query_one("SELECT * FROM governance_engagement_steps WHERE id=?", (step_id,))
        return _step(row) if row else None

    def update_step(
        self,
        step_id: str,
        status: StepStatus,
        *,
        evidence_ids: tuple[str, ...] = (),
        summary: str = "",
        idempotency_key: str | None = None,
    ) -> EngagementStep:
        current = self.step(step_id)
        if current is None:
            raise KeyError(f"unknown engagement step: {step_id}")
        now = utc_now()
        started = current.started_at or (now if status is StepStatus.ACTIVE else None)
        completed = now if status in {StepStatus.COMPLETED, StepStatus.SKIPPED, StepStatus.FAILED, StepStatus.OUTCOME_UNKNOWN} else current.completed_at
        self.db.execute(
            "UPDATE governance_engagement_steps SET status=?, result_evidence_ids=?, result_summary=?, idempotency_key=?, started_at=?, completed_at=? WHERE id=?",
            (status.value, _json(evidence_ids or current.result_evidence_ids), summary or current.result_summary,
             idempotency_key if idempotency_key is not None else current.idempotency_key, started, completed, step_id),
        )
        changed = self.step(step_id)
        assert changed is not None
        return changed

    def add_observation(self, observation: EngagementObservation) -> EngagementObservation:
        observation.validate()
        self.db.execute(
            "INSERT INTO governance_engagement_observations (id, engagement_id, kind, claim, evidence_ids, confidence, observed_at) VALUES (?,?,?,?,?,?,?)",
            (observation.id, observation.engagement_id, observation.kind, observation.claim,
             _json(observation.evidence_ids), observation.confidence, observation.observed_at),
        )
        return observation

    def observations(self, engagement_id: str) -> list[EngagementObservation]:
        rows = self.db.query(
            "SELECT * FROM governance_engagement_observations WHERE engagement_id=? ORDER BY observed_at", (engagement_id,)
        )
        return [
            EngagementObservation(
                id=str(row["id"]), engagement_id=str(row["engagement_id"]), kind=str(row["kind"]),
                claim=str(row["claim"]), evidence_ids=tuple(str(item) for item in _loads(row["evidence_ids"], [])),
                confidence=str(row["confidence"]), observed_at=str(row["observed_at"]),
            )
            for row in rows
        ]

    # --- wake conditions and autonomous attention -----------------------
    def create_wake_condition(self, wake: WakeCondition) -> WakeCondition:
        wake.validate()
        if wake.dedup_key:
            existing = self.db.query_one(
                "SELECT * FROM governance_wake_conditions WHERE engagement_id=? AND dedup_key=? AND status='active'",
                (wake.engagement_id, wake.dedup_key),
            )
            if existing:
                return _wake(existing)
        self.db.execute(
            "INSERT INTO governance_wake_conditions (id, engagement_id, type, payload, status, not_before, dedup_key, created_at, satisfied_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (wake.id, wake.engagement_id, wake.type, _json(wake.payload), wake.status.value, wake.not_before,
             wake.dedup_key, wake.created_at, wake.satisfied_at),
        )
        return wake

    def active_wake_conditions(self, *, now: str | None = None) -> list[WakeCondition]:
        now = now or utc_now()
        rows = self.db.query(
            "SELECT * FROM governance_wake_conditions WHERE status='active' AND (not_before IS NULL OR not_before <= ?) ORDER BY created_at",
            (now,),
        )
        return [_wake(row) for row in rows]

    def satisfy_wake_condition(self, wake_id: str) -> WakeCondition:
        now = utc_now()
        self.db.execute(
            "UPDATE governance_wake_conditions SET status='satisfied', satisfied_at=? WHERE id=? AND status='active'",
            (now, wake_id),
        )
        row = self.db.query_one("SELECT * FROM governance_wake_conditions WHERE id=?", (wake_id,))
        if row is None:
            raise KeyError(f"unknown wake condition: {wake_id}")
        return _wake(row)

    def cancel_wake_conditions(self, engagement_id: str) -> int:
        return self.db.execute(
            "UPDATE governance_wake_conditions SET status='cancelled' WHERE engagement_id=? AND status='active'", (engagement_id,)
        )

    def create_initiative_proposal(self, proposal: InitiativeProposal) -> InitiativeProposal:
        proposal.validate()
        existing = self.db.query_one(
            "SELECT * FROM governance_initiative_proposals WHERE engagement_id=? AND source=? AND wake_condition_id IS ? AND status='open'",
            (proposal.engagement_id, proposal.source, proposal.wake_condition_id),
        )
        if existing:
            return _proposal(existing)
        self.db.execute(
            "INSERT INTO governance_initiative_proposals (id, reason, source, engagement_id, salience, urgency, estimated_cost, "
            "recommended_mode, evidence_ids, wake_condition_id, status, expires_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (proposal.id, proposal.reason, proposal.source, proposal.engagement_id, proposal.salience, proposal.urgency,
             proposal.estimated_cost, proposal.recommended_mode.value, _json(proposal.evidence_ids), proposal.wake_condition_id,
             proposal.status.value, proposal.expires_at, proposal.created_at),
        )
        return proposal

    def proposal(self, proposal_id: str) -> InitiativeProposal | None:
        row = self.db.query_one("SELECT * FROM governance_initiative_proposals WHERE id=?", (proposal_id,))
        return _proposal(row) if row else None

    def open_initiative_proposals(self) -> list[InitiativeProposal]:
        now = utc_now()
        self.db.execute(
            "UPDATE governance_initiative_proposals SET status='expired' WHERE status='open' AND expires_at IS NOT NULL AND expires_at <= ?", (now,)
        )
        rows = self.db.query(
            "SELECT * FROM governance_initiative_proposals WHERE status='open' ORDER BY urgency DESC, salience DESC, created_at", ()
        )
        return [_proposal(row) for row in rows]

    def set_proposal_status(self, proposal_id: str, status: ProposalStatus) -> None:
        self.db.execute("UPDATE governance_initiative_proposals SET status=? WHERE id=?", (status.value, proposal_id))

    def acquire_attention_lease(
        self, engagement_id: str, holder_id: str, revision: int, expires_at: str
    ) -> AttentionLease | None:
        parse_timestamp(expires_at)
        now = utc_now()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM governance_attention_leases WHERE expires_at <= ?", (now,))
            cursor = conn.execute(
                "INSERT INTO governance_attention_leases (engagement_id, holder_id, revision, expires_at, acquired_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(engagement_id) DO UPDATE SET holder_id=excluded.holder_id, revision=excluded.revision, "
                "expires_at=excluded.expires_at, acquired_at=excluded.acquired_at WHERE governance_attention_leases.expires_at <= ?",
                (engagement_id, holder_id, revision, expires_at, now, now),
            )
            if cursor.rowcount != 1:
                return None
        return AttentionLease(engagement_id, holder_id, revision, expires_at, now)

    def release_attention_lease(self, engagement_id: str, holder_id: str) -> None:
        self.db.execute("DELETE FROM governance_attention_leases WHERE engagement_id=? AND holder_id=?", (engagement_id, holder_id))

    # --- verification ----------------------------------------------------
    def save_verification(self, evaluation: VerificationEvaluation) -> VerificationEvaluation:
        evaluation.validate()
        self.db.execute(
            "INSERT INTO governance_verification_evaluations (id, engagement_id, claim, status, checks, evidence_ids, remaining_uncertainty, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (evaluation.id, evaluation.engagement_id, evaluation.claim, evaluation.status.value,
             _json(evaluation.checks), _json(evaluation.evidence_ids), _json(evaluation.remaining_uncertainty), evaluation.created_at),
        )
        return evaluation

    def latest_verification(self, engagement_id: str) -> VerificationEvaluation | None:
        row = self.db.query_one(
            "SELECT * FROM governance_verification_evaluations WHERE engagement_id=? ORDER BY created_at DESC LIMIT 1", (engagement_id,)
        )
        if row is None:
            return None
        return VerificationEvaluation(
            id=str(row["id"]), engagement_id=str(row["engagement_id"]), claim=str(row["claim"]),
            status=VerificationStatus(str(row["status"])), checks=tuple(dict(item) for item in _loads(row["checks"], [])),
            evidence_ids=tuple(str(item) for item in _loads(row["evidence_ids"], [])),
            remaining_uncertainty=tuple(str(item) for item in _loads(row["remaining_uncertainty"], [])),
            created_at=str(row["created_at"]),
        )

    # --- communication ---------------------------------------------------
    def save_communication_contract(self, contract: CommunicationContract) -> CommunicationContract:
        contract.validate()
        self.db.execute(
            "INSERT INTO governance_communication_contracts (id, owner_id, channel, recipient_scope, initiative, quiet_hours_start, "
            "quiet_hours_end, timezone, minimum_update_interval_minutes, follow_up_limit, urgent_bypass, allowed_content, "
            "requires_approval, enabled, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET recipient_scope=excluded.recipient_scope, initiative=excluded.initiative, "
            "quiet_hours_start=excluded.quiet_hours_start, quiet_hours_end=excluded.quiet_hours_end, timezone=excluded.timezone, "
            "minimum_update_interval_minutes=excluded.minimum_update_interval_minutes, follow_up_limit=excluded.follow_up_limit, "
            "urgent_bypass=excluded.urgent_bypass, allowed_content=excluded.allowed_content, requires_approval=excluded.requires_approval, "
            "enabled=excluded.enabled, updated_at=excluded.updated_at",
            (
                contract.id, contract.owner_id, contract.channel, contract.recipient_scope, contract.initiative,
                contract.quiet_hours_start, contract.quiet_hours_end, contract.timezone,
                contract.minimum_update_interval_minutes, contract.follow_up_limit, int(contract.urgent_bypass),
                _json(contract.allowed_content), _json(contract.requires_approval), int(contract.enabled), contract.updated_at,
            ),
        )
        return contract

    def communication_contract(self, contract_id: str) -> CommunicationContract | None:
        row = self.db.query_one("SELECT * FROM governance_communication_contracts WHERE id=?", (contract_id,))
        return _contract(row) if row else None

    def communication_contracts(self, owner_id: str) -> list[CommunicationContract]:
        rows = self.db.query(
            "SELECT * FROM governance_communication_contracts WHERE owner_id=? ORDER BY updated_at DESC", (owner_id,)
        )
        return [_contract(row) for row in rows]

    def create_communication_obligation(self, obligation: CommunicationObligation) -> CommunicationObligation:
        obligation.validate()
        existing = self.db.query_one(
            "SELECT * FROM governance_communication_obligations WHERE delivery_idempotency_key=?", (obligation.delivery_idempotency_key,)
        )
        if existing:
            return _obligation(existing)
        self.db.execute(
            "INSERT INTO governance_communication_obligations (id, engagement_id, contract_id, communication_class, context_key, "
            "content_digest, content, initiative_proposal_id, due_at, follow_up_of, follow_up_count, status, delivery_idempotency_key, created_at, sent_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (obligation.id, obligation.engagement_id, obligation.contract_id, obligation.communication_class.value,
             obligation.context_key, obligation.content_digest, obligation.content, obligation.initiative_proposal_id,
             obligation.due_at, obligation.follow_up_of, obligation.follow_up_count, obligation.status.value,
             obligation.delivery_idempotency_key, obligation.created_at, obligation.sent_at),
        )
        return obligation

    def set_obligation_status(self, obligation_id: str, status: ObligationStatus) -> None:
        sent_at = utc_now() if status is ObligationStatus.SENT else None
        self.db.execute(
            "UPDATE governance_communication_obligations SET status=?, sent_at=COALESCE(?, sent_at) WHERE id=?",
            (status.value, sent_at, obligation_id),
        )

    def obligations(self, engagement_id: str) -> list[CommunicationObligation]:
        rows = self.db.query(
            "SELECT * FROM governance_communication_obligations WHERE engagement_id=? ORDER BY created_at", (engagement_id,)
        )
        return [_obligation(row) for row in rows]

    def cancel_followups_for_context(self, context_key: str) -> int:
        return self.db.execute(
            "UPDATE governance_communication_obligations SET status='cancelled' WHERE context_key=? AND communication_class='follow_up' AND status='pending'",
            (context_key,),
        )

    # --- coding and budgets ---------------------------------------------
    def save_coding_manifest(self, manifest: CodingManifest) -> CodingManifest:
        manifest.validate()
        self.db.execute(
            "INSERT INTO governance_coding_manifests (id, engagement_id, workspace_root, repository_identity, branch, permitted_paths, "
            "prohibited_paths, commands, allow_commits, allow_dependency_changes, max_changed_files, max_diff_lines, allow_network, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (manifest.id, manifest.engagement_id, manifest.workspace_root, manifest.repository_identity, manifest.branch,
             _json(manifest.permitted_paths), _json(manifest.prohibited_paths), _json(manifest.commands), int(manifest.allow_commits),
             int(manifest.allow_dependency_changes), manifest.max_changed_files, manifest.max_diff_lines, int(manifest.allow_network),
             manifest.created_at),
        )
        return manifest

    def coding_manifest(self, engagement_id: str) -> CodingManifest | None:
        row = self.db.query_one(
            "SELECT * FROM governance_coding_manifests WHERE engagement_id=? ORDER BY created_at DESC LIMIT 1", (engagement_id,)
        )
        return _manifest(row) if row else None

    def consume_budget(self, engagement_id: str, kind: str, amount: float) -> bool:
        if amount < 0:
            raise ValueError("budget consumption must be non-negative")
        now = utc_now()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT limit_value, consumed_value FROM governance_resource_budgets WHERE engagement_id=? AND kind=?",
                (engagement_id, kind),
            ).fetchone()
            if row is None:
                return False
            if float(row["consumed_value"]) + amount > float(row["limit_value"]):
                return False
            conn.execute(
                "UPDATE governance_resource_budgets SET consumed_value=consumed_value+?, updated_at=? WHERE engagement_id=? AND kind=?",
                (amount, now, engagement_id, kind),
            )
        return True

    def budget_status(self, engagement_id: str) -> dict[str, dict[str, float]]:
        rows = self.db.query(
            "SELECT kind, limit_value, consumed_value FROM governance_resource_budgets WHERE engagement_id=? ORDER BY kind", (engagement_id,)
        )
        return {
            str(row["kind"]): {"limit": float(row["limit_value"]), "consumed": float(row["consumed_value"])}
            for row in rows
        }

    # --- recovery / inspection ------------------------------------------
    def autonomy_paused(self, owner_id: str) -> bool:
        return bool(self.governance.preference(owner_id, "agency_paused", False))

    def recoverable_engagements(self) -> list[Engagement]:
        return self.engagements(
            statuses=(
                EngagementStatus.ACTIVE, EngagementStatus.VERIFYING, EngagementStatus.WAITING,
                EngagementStatus.BLOCKED, EngagementStatus.NEEDS_APPROVAL,
            )
        )

    def trace(self, engagement_id: str) -> dict[str, Any]:
        engagement = self.engagement(engagement_id)
        if engagement is None:
            raise KeyError(f"unknown engagement: {engagement_id}")
        return {
            "engagement": dataclass_payload(engagement),
            "steps": [dataclass_payload(step) for step in self.steps(engagement_id)],
            "observations": [dataclass_payload(item) for item in self.observations(engagement_id)],
            "wake_conditions": [
                dataclass_payload(item)
                for item in self.active_wake_conditions()
                if item.engagement_id == engagement_id
            ],
            "initiatives": [dataclass_payload(item) for item in self.open_initiative_proposals() if item.engagement_id == engagement_id],
            "verification": dataclass_payload(self.latest_verification(engagement_id)) if self.latest_verification(engagement_id) else None,
            "budget": self.budget_status(engagement_id),
            "communication": [dataclass_payload(item) for item in self.obligations(engagement_id)],
        }


def future_iso(seconds: int) -> str:
    from datetime import timedelta

    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def new_agency_id(prefix: str) -> str:
    return new_domain_id(prefix)
