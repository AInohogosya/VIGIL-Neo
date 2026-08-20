"""Durable, governed operational state for VIGIL's human-cadence agency.

The records in this module deliberately contain *explicit* operational facts only.
They never persist hidden model reasoning, and they cannot grant permissions.  An
Engagement describes the work VIGIL is accountable for; every actual side effect
continues to flow through Goal -> Intent -> Policy Decision -> Tool Run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from vigil.agent.models import DomainValidationError, parse_timestamp, utc_now


class EngagementStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    PLANNING = "planning"
    ACTIVE = "active"
    WAITING = "waiting"
    VERIFYING = "verifying"
    BLOCKED = "blocked"
    NEEDS_APPROVAL = "needs_approval"
    PAUSED = "paused"
    COMPLETED = "completed"
    ABANDONED = "abandoned"
    FAILED = "failed"


class StepStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    OUTCOME_UNKNOWN = "outcome_unknown"
    FAILED = "failed"


class ProposalMode(StrEnum):
    RESUME = "resume"
    START = "start"
    VERIFY = "verify"
    NOTIFY = "notify"


class ProposalStatus(StrEnum):
    OPEN = "open"
    CONSUMED = "consumed"
    EXPIRED = "expired"
    SUPPRESSED = "suppressed"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    FAILED = "failed"
    BLOCKED = "blocked"
    NOT_RUN = "not_run"


class WakeStatus(StrEnum):
    ACTIVE = "active"
    SATISFIED = "satisfied"
    CANCELLED = "cancelled"


class CommunicationClass(StrEnum):
    DIRECT_RESPONSE = "direct_response"
    BLOCKING_QUESTION = "blocking_question"
    REQUESTED_UPDATE = "requested_update"
    MILESTONE_UPDATE = "milestone_update"
    COMPLETION_REPORT = "completion_report"
    FAILURE_REPORT = "failure_report"
    URGENT_SAFETY_WARNING = "urgent_safety_warning"
    FOLLOW_UP = "follow_up"
    OPTIONAL_SUGGESTION = "optional_suggestion"


class ObligationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    CANCELLED = "cancelled"
    OUTCOME_UNKNOWN = "outcome_unknown"


TERMINAL_ENGAGEMENT_STATUSES = frozenset(
    {EngagementStatus.COMPLETED, EngagementStatus.ABANDONED, EngagementStatus.FAILED}
)


@dataclass(frozen=True, slots=True)
class Engagement:
    """A durable, bounded unit of collaborative work.

    ``authorized_scope`` and ``budget`` are operator-/user-owned constraints.
    They narrow work; they never substitute for a delegation grant.
    """

    id: str
    goal_session_id: str
    owner_id: str
    title: str
    desired_outcome: str
    completion_criteria: tuple[str, ...]
    origin: dict[str, Any]
    authorized_scope: dict[str, Any]
    budget: dict[str, float]
    status: EngagementStatus = EngagementStatus.PROPOSED
    plan_revision: int = 0
    active_step_id: str | None = None
    unresolved_questions: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    communication_mode: str = "responses_only"
    last_meaningful_progress_at: str = field(default_factory=utc_now)
    final_disposition: str = ""
    revision: int = 1
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.goal_session_id or not self.owner_id:
            raise DomainValidationError("engagement requires id, goal session, and owner")
        if not self.title.strip() or not self.desired_outcome.strip():
            raise DomainValidationError("engagement requires a title and desired outcome")
        if not self.completion_criteria or any(not item.strip() for item in self.completion_criteria):
            raise DomainValidationError("engagement requires explicit completion criteria")
        if not isinstance(self.origin, dict) or not isinstance(self.authorized_scope, dict):
            raise DomainValidationError("engagement origin and authorized scope must be mappings")
        if not isinstance(self.budget, dict) or any(float(value) < 0 for value in self.budget.values()):
            raise DomainValidationError("engagement budget values must be non-negative")
        if self.plan_revision < 0 or self.revision < 1:
            raise DomainValidationError("engagement revisions must be positive")
        if self.communication_mode not in {
            "responses_only", "milestones_and_blockers", "silent", "critical_only", "digest_only"
        }:
            raise DomainValidationError("unsupported engagement communication mode")
        parse_timestamp(self.last_meaningful_progress_at)
        parse_timestamp(self.created_at)
        parse_timestamp(self.updated_at)


@dataclass(frozen=True, slots=True)
class EngagementStep:
    """A versioned, evidence-backed operational step inside an Engagement."""

    id: str
    engagement_id: str
    revision: int
    ordinal: int
    title: str
    kind: str
    depends_on: tuple[str, ...]
    expected_paths: tuple[str, ...]
    invariants: tuple[str, ...]
    verification: dict[str, Any]
    risk_level: str
    rollback: str
    status: StepStatus = StepStatus.PENDING
    result_evidence_ids: tuple[str, ...] = ()
    result_summary: str = ""
    idempotency_key: str = ""
    started_at: str | None = None
    completed_at: str | None = None

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.title.strip() or not self.kind.strip():
            raise DomainValidationError("engagement step is incomplete")
        if self.revision < 1 or self.ordinal < 0:
            raise DomainValidationError("step revision and ordinal are invalid")
        if self.risk_level not in {"low", "medium", "high"}:
            raise DomainValidationError("unsupported step risk level")
        if self.rollback not in {"none", "automatic", "manual"}:
            raise DomainValidationError("unsupported rollback mode")
        if not isinstance(self.verification, dict):
            raise DomainValidationError("step verification must be a mapping")
        if self.started_at:
            parse_timestamp(self.started_at)
        if self.completed_at:
            parse_timestamp(self.completed_at)


@dataclass(frozen=True, slots=True)
class EngagementObservation:
    id: str
    engagement_id: str
    kind: str
    claim: str
    evidence_ids: tuple[str, ...]
    confidence: str
    observed_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.kind.strip() or not self.claim.strip():
            raise DomainValidationError("engagement observation is incomplete")
        if not self.evidence_ids:
            raise DomainValidationError("engagement observation requires evidence")
        if self.confidence not in {"verified", "likely", "uncertain"}:
            raise DomainValidationError("unsupported observation confidence")
        parse_timestamp(self.observed_at)


@dataclass(frozen=True, slots=True)
class WakeCondition:
    id: str
    engagement_id: str
    type: str
    payload: dict[str, Any]
    status: WakeStatus = WakeStatus.ACTIVE
    not_before: str | None = None
    dedup_key: str = ""
    created_at: str = field(default_factory=utc_now)
    satisfied_at: str | None = None

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.type.strip() or not isinstance(self.payload, dict):
            raise DomainValidationError("wake condition is incomplete")
        if self.not_before:
            parse_timestamp(self.not_before)
        if self.satisfied_at:
            parse_timestamp(self.satisfied_at)
        parse_timestamp(self.created_at)


@dataclass(frozen=True, slots=True)
class InitiativeProposal:
    id: str
    reason: str
    source: str
    engagement_id: str
    salience: float
    urgency: float
    estimated_cost: float
    recommended_mode: ProposalMode
    evidence_ids: tuple[str, ...]
    wake_condition_id: str | None = None
    status: ProposalStatus = ProposalStatus.OPEN
    expires_at: str | None = None
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.reason.strip() or not self.source.strip() or not self.engagement_id:
            raise DomainValidationError("initiative proposal is incomplete")
        if not 0.0 <= self.salience <= 1.0 or not 0.0 <= self.urgency <= 1.0:
            raise DomainValidationError("proposal salience and urgency must be in [0, 1]")
        if self.estimated_cost < 0:
            raise DomainValidationError("proposal cost must be non-negative")
        if self.expires_at:
            parse_timestamp(self.expires_at)
        parse_timestamp(self.created_at)


@dataclass(frozen=True, slots=True)
class AttentionLease:
    engagement_id: str
    holder_id: str
    revision: int
    expires_at: str
    acquired_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.engagement_id or not self.holder_id or self.revision < 1:
            raise DomainValidationError("attention lease is incomplete")
        parse_timestamp(self.expires_at)
        parse_timestamp(self.acquired_at)


@dataclass(frozen=True, slots=True)
class VerificationEvaluation:
    id: str
    engagement_id: str
    claim: str
    status: VerificationStatus
    checks: tuple[dict[str, Any], ...]
    evidence_ids: tuple[str, ...]
    remaining_uncertainty: tuple[str, ...] = ()
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.claim.strip():
            raise DomainValidationError("verification evaluation is incomplete")
        if not self.checks:
            raise DomainValidationError("verification evaluation requires checks")
        if not self.evidence_ids:
            raise DomainValidationError("verification evaluation requires evidence")
        parse_timestamp(self.created_at)


@dataclass(frozen=True, slots=True)
class CommunicationContract:
    id: str
    owner_id: str
    channel: str
    recipient_scope: str
    initiative: str
    quiet_hours_start: str
    quiet_hours_end: str
    timezone: str
    minimum_update_interval_minutes: int
    follow_up_limit: int
    urgent_bypass: bool
    allowed_content: tuple[str, ...]
    requires_approval: tuple[str, ...] = ()
    enabled: bool = True
    updated_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.owner_id or not self.channel.strip() or not self.recipient_scope.strip():
            raise DomainValidationError("communication contract is incomplete")
        if self.initiative not in {"responses_only", "milestones_and_blockers", "all_allowed", "silent"}:
            raise DomainValidationError("unsupported communication initiative")
        for value in (self.quiet_hours_start, self.quiet_hours_end):
            if len(value) != 5 or value[2] != ":":
                raise DomainValidationError("quiet hours must use HH:MM")
            try:
                hour, minute = (int(part) for part in value.split(":"))
            except ValueError as exc:
                raise DomainValidationError("quiet hours must use HH:MM") from exc
            if not 0 <= hour <= 23 or not 0 <= minute <= 59:
                raise DomainValidationError("quiet hours must use HH:MM")
        if self.minimum_update_interval_minutes < 0 or self.follow_up_limit < 0:
            raise DomainValidationError("communication limits must be non-negative")
        parse_timestamp(self.updated_at)


@dataclass(frozen=True, slots=True)
class CommunicationObligation:
    id: str
    engagement_id: str
    contract_id: str
    communication_class: CommunicationClass
    context_key: str
    content_digest: str
    content: str = ""
    initiative_proposal_id: str | None = None
    due_at: str | None = None
    follow_up_of: str | None = None
    follow_up_count: int = 0
    status: ObligationStatus = ObligationStatus.PENDING
    delivery_idempotency_key: str = ""
    created_at: str = field(default_factory=utc_now)
    sent_at: str | None = None

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.contract_id or not self.context_key:
            raise DomainValidationError("communication obligation is incomplete")
        if not self.content_digest or not self.content.strip() or not self.delivery_idempotency_key:
            raise DomainValidationError("communication obligation requires content and durable idempotency")
        if self.initiative_proposal_id is not None and not self.initiative_proposal_id.strip():
            raise DomainValidationError("initiative proposal id must not be blank")
        if self.follow_up_count < 0:
            raise DomainValidationError("follow-up count must be non-negative")
        if self.due_at:
            parse_timestamp(self.due_at)
        if self.sent_at:
            parse_timestamp(self.sent_at)
        parse_timestamp(self.created_at)


@dataclass(frozen=True, slots=True)
class CodingManifest:
    """Repository-scoped limits for the first-class coding workflow."""

    id: str
    engagement_id: str
    workspace_root: str
    repository_identity: str
    branch: str
    permitted_paths: tuple[str, ...]
    prohibited_paths: tuple[str, ...]
    commands: dict[str, tuple[str, ...]]
    allow_commits: bool
    allow_dependency_changes: bool
    max_changed_files: int
    max_diff_lines: int
    allow_network: bool = False
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.engagement_id or not self.workspace_root or not self.repository_identity:
            raise DomainValidationError("coding manifest is incomplete")
        if not self.permitted_paths:
            raise DomainValidationError("coding manifest requires permitted paths")
        if self.max_changed_files < 1 or self.max_diff_lines < 1:
            raise DomainValidationError("coding manifest limits must be positive")
        if not isinstance(self.commands, dict):
            raise DomainValidationError("coding commands must be a mapping")
        for name, command in self.commands.items():
            if not name.strip() or not command or any(not item.strip() for item in command):
                raise DomainValidationError("coding command names and argv values are required")
        parse_timestamp(self.created_at)


def dataclass_payload(value: Any) -> dict[str, Any]:
    """Local adapter to avoid coupling the agency layer to store serialization."""
    import json
    from dataclasses import asdict

    return json.loads(
        json.dumps(
            asdict(value),
            default=lambda item: item.value if isinstance(item, StrEnum) else str(item),
            ensure_ascii=False,
        )
    )
