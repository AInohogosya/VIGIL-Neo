"""VIGIL v3 のガバナンスされた自律実行に用いるドメインモデル。

ここには推論や外部I/Oを置かない。モデル出力を副作用へ直結させないため、
Goal、Plan、Action Intent、Policy Decision、Evidence を明示的な契約にする。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class DomainValidationError(ValueError):
    """保存・実行前のドメイン不変条件違反。"""


class GoalStatus(StrEnum):
    INTAKE = "intake"
    CLARIFYING = "clarifying"
    PLANNING = "planning"
    AUTHORIZING = "authorizing"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    REFLECTING = "reflecting"
    WAITING = "waiting"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Effect(StrEnum):
    READ = "read"
    WRITE = "write"
    PUBLISH = "publish"
    MESSAGE = "message"
    IRREVERSIBLE = "irreversible"


class Decision(StrEnum):
    ALLOW = "allow"
    HOLD = "hold"
    DENY = "deny"
    DEFER = "defer"


class DataClass(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"
    SECRET = "secret"


class Confidence(StrEnum):
    VERIFIED = "verified"
    LIKELY = "likely"
    UNCERTAIN = "uncertain"


class MemoryType(StrEnum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"
    PREFERENCE = "preference"


class RecoveryAction(StrEnum):
    RETRY = "retry"
    REPAIR = "repair"
    REPLAN = "replan"
    HOLD = "hold"
    STOP = "stop"


class EvaluationVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


class ExecutionClass(StrEnum):
    INLINE = "inline"
    WORKER = "worker"
    SANDBOX = "sandbox"
    BROWSER = "browser"


class IdempotencySupport(StrEnum):
    REQUIRED = "required"
    BEST_EFFORT = "best_effort"
    UNSUPPORTED = "unsupported"


class ApprovalMode(StrEnum):
    AUTOMATIC = "automatic"
    PER_INTENT = "per_intent"
    PER_RUN = "per_run"


TERMINAL_GOAL_STATUSES = frozenset(
    {GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.CANCELLED}
)
SIDE_EFFECTS = frozenset({Effect.WRITE, Effect.PUBLISH, Effect.MESSAGE, Effect.IRREVERSIBLE})


def new_domain_id(prefix: str) -> str:
    """衝突しにくく、監査画面で型を判別しやすい識別子を返す。"""
    return f"{prefix}_{uuid4().hex}"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def stable_digest(value: Any) -> str:
    """秘密値を保存せずに入力同一性を判定するための SHA-256。"""
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise DomainValidationError(f"invalid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise DomainValidationError("timestamps must be timezone-aware")
    return parsed.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class AcceptanceCriterion:
    id: str
    description: str
    required: bool = True

    def validate(self) -> None:
        if not self.id.strip() or not self.description.strip():
            raise DomainValidationError("acceptance criterion requires id and description")


@dataclass(frozen=True, slots=True)
class Constraint:
    kind: str
    value: str
    source: str = "user"

    def validate(self) -> None:
        if not self.kind.strip() or not self.value.strip():
            raise DomainValidationError("constraint requires kind and value")


@dataclass(frozen=True, slots=True)
class ResourceRef:
    """副作用対象の最小表現。秘密や大きなペイロードは持たせない。"""

    kind: str
    locator: str
    owner_id: str | None = None
    visibility: str = "private"

    def validate(self) -> None:
        if not self.kind.strip() or not self.locator.strip():
            raise DomainValidationError("resource reference requires kind and locator")
        if self.visibility not in {"private", "organization", "public"}:
            raise DomainValidationError(f"unsupported visibility: {self.visibility!r}")


@dataclass(frozen=True, slots=True)
class EvidenceBackedFact:
    claim: str
    source_ids: tuple[str, ...]
    observed_at: str
    confidence: Confidence = Confidence.VERIFIED
    expires_at: str | None = None

    def validate(self) -> None:
        if not self.claim.strip() or not self.source_ids:
            raise DomainValidationError("fact requires a claim and at least one evidence source")
        parse_timestamp(self.observed_at)
        if self.expires_at:
            parse_timestamp(self.expires_at)


@dataclass(frozen=True, slots=True)
class Hypothesis:
    claim: str
    basis_ids: tuple[str, ...]
    test_plan: str = ""


@dataclass(frozen=True, slots=True)
class OpenQuestion:
    question: str
    blocks_effects: tuple[Effect, ...] = ()
    critical: bool = True


@dataclass(frozen=True, slots=True)
class Risk:
    description: str
    level: str
    mitigation: str

    def validate(self) -> None:
        if self.level not in {"low", "medium", "high"}:
            raise DomainValidationError(f"unsupported risk level: {self.level!r}")
        if not self.description.strip() or not self.mitigation.strip():
            raise DomainValidationError("risk requires description and mitigation")


@dataclass(frozen=True, slots=True)
class WorldState:
    goal_session_id: str
    facts: tuple[EvidenceBackedFact, ...] = ()
    hypotheses: tuple[Hypothesis, ...] = ()
    open_questions: tuple[OpenQuestion, ...] = ()
    resources: tuple[ResourceRef, ...] = ()
    constraints: tuple[Constraint, ...] = ()
    risks: tuple[Risk, ...] = ()
    active_plan_id: str | None = None
    last_updated_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.goal_session_id:
            raise DomainValidationError("world state requires goal_session_id")
        parse_timestamp(self.last_updated_at)
        for fact in self.facts:
            fact.validate()
        for resource in self.resources:
            resource.validate()
        for constraint in self.constraints:
            constraint.validate()
        for risk in self.risks:
            risk.validate()


@dataclass(frozen=True, slots=True)
class GoalSession:
    id: str
    owner_id: str
    title: str
    goal: str
    success_criteria: tuple[AcceptanceCriterion, ...]
    non_goals: tuple[str, ...] = ()
    constraints: tuple[Constraint, ...] = ()
    autonomy_profile: str = "supervised"
    communication_mode: str = "normal"
    status: GoalStatus = GoalStatus.INTAKE
    budget_reservation: float = 0.0
    memory_scope_id: str = ""
    active_plan_id: str | None = None
    trace_id: str = ""
    correlation_key: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.owner_id or not self.title.strip() or not self.goal.strip():
            raise DomainValidationError("goal session requires id, owner, title, and goal")
        if not self.success_criteria:
            raise DomainValidationError("goal session requires at least one success criterion")
        if self.autonomy_profile not in {"supervised", "bounded", "silent"}:
            raise DomainValidationError("unsupported autonomy profile")
        if self.communication_mode not in {"normal", "silent", "critical_only", "digest_only"}:
            raise DomainValidationError("unsupported communication mode")
        if self.budget_reservation < 0:
            raise DomainValidationError("budget reservation must be non-negative")
        parse_timestamp(self.created_at)
        parse_timestamp(self.updated_at)
        for criterion in self.success_criteria:
            criterion.validate()
        for constraint in self.constraints:
            constraint.validate()


@dataclass(frozen=True, slots=True)
class PlanNode:
    id: str
    objective: str
    depends_on: tuple[str, ...]
    input_refs: tuple[str, ...]
    output_contract: dict[str, Any]
    capability_candidates: tuple[str, ...]
    acceptance_criteria: tuple[AcceptanceCriterion, ...]
    effect: Effect
    risk_level: str
    budget_cap: float
    timeout_seconds: int
    recovery: RecoveryAction
    verifier_id: str

    def validate(self) -> None:
        if not self.id or not self.objective.strip():
            raise DomainValidationError("plan node requires id and objective")
        if not self.capability_candidates or not self.verifier_id.strip():
            raise DomainValidationError("plan node requires capability candidates and verifier")
        if self.risk_level not in {"low", "medium", "high"}:
            raise DomainValidationError("unsupported plan-node risk level")
        if self.budget_cap < 0 or self.timeout_seconds <= 0:
            raise DomainValidationError("plan-node budget and timeout must be positive")
        for criterion in self.acceptance_criteria:
            criterion.validate()


@dataclass(frozen=True, slots=True)
class Plan:
    id: str
    goal_session_id: str
    version: int
    nodes: tuple[PlanNode, ...]
    created_at: str = field(default_factory=utc_now)
    reason: str = ""

    def validate(self) -> None:
        if not self.id or not self.goal_session_id or self.version <= 0:
            raise DomainValidationError("plan requires id, goal_session_id, and positive version")
        if not self.nodes:
            raise DomainValidationError("plan requires at least one node")
        node_ids = {node.id for node in self.nodes}
        if len(node_ids) != len(self.nodes):
            raise DomainValidationError("plan node ids must be unique")
        for node in self.nodes:
            node.validate()
            missing = set(node.depends_on) - node_ids
            if missing:
                raise DomainValidationError(f"plan node {node.id} depends on missing nodes: {sorted(missing)}")


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 1
    backoff: str = "exponential"

    def validate(self) -> None:
        if self.max_attempts < 1:
            raise DomainValidationError("retry max_attempts must be at least 1")
        if self.backoff not in {"fixed", "exponential"}:
            raise DomainValidationError("unsupported retry backoff")


@dataclass(frozen=True, slots=True)
class CapabilityManifest:
    id: str
    version: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    effect: Effect
    required_grants: tuple[str, ...]
    allowed_data_classes: tuple[DataClass, ...]
    execution_class: ExecutionClass
    timeout_seconds: int
    retry_policy: RetryPolicy
    idempotency: IdempotencySupport
    rollback: str = "none"
    verifier_id: str | None = None

    def validate(self) -> None:
        if not self.id.strip() or not self.version.strip() or not self.description.strip():
            raise DomainValidationError("capability manifest requires id, version, and description")
        if self.timeout_seconds <= 0:
            raise DomainValidationError("capability timeout must be positive")
        if self.rollback not in {"none", "automatic", "manual"}:
            raise DomainValidationError("unsupported rollback mode")
        if self.effect in SIDE_EFFECTS and self.idempotency is IdempotencySupport.UNSUPPORTED:
            raise DomainValidationError("side-effecting capabilities cannot declare unsupported idempotency")
        self.retry_policy.validate()


@dataclass(frozen=True, slots=True)
class ActionIntent:
    id: str
    goal_session_id: str
    plan_node_id: str
    capability_id: str
    capability_version: str
    effect: Effect
    target: ResourceRef
    parameter_digest: str
    idempotency_key: str
    grant_ref: str | None
    required_evidence_ids: tuple[str, ...]
    requested_by: str
    expires_at: str
    data_class: DataClass = DataClass.PRIVATE
    approval_id: str | None = None
    created_at: str = field(default_factory=utc_now)
    engagement_id: str | None = None
    initiative_proposal_id: str | None = None
    wake_condition_id: str | None = None

    def validate(self) -> None:
        if not all(
            (
                self.id,
                self.goal_session_id,
                self.plan_node_id,
                self.capability_id,
                self.capability_version,
                self.parameter_digest,
                self.idempotency_key,
            )
        ):
            raise DomainValidationError("intent is missing a required identifier or digest")
        if self.requested_by not in {"agent", "user", "schedule"}:
            raise DomainValidationError("intent requested_by must be agent, user, or schedule")
        if self.initiative_proposal_id and not self.engagement_id:
            raise DomainValidationError("initiative-backed intent requires an engagement")
        if self.wake_condition_id and not self.initiative_proposal_id:
            raise DomainValidationError("wake-backed intent requires an initiative proposal")
        self.target.validate()
        expires = parse_timestamp(self.expires_at)
        if expires <= datetime.now(UTC):
            raise DomainValidationError("intent must expire in the future")


@dataclass(frozen=True, slots=True)
class DelegationGrant:
    id: str
    owner_id: str
    capability_patterns: tuple[str, ...]
    effects: tuple[Effect, ...]
    target_scope: tuple[str, ...]
    visibility: str
    max_cost: float
    max_executions: int
    valid_from: str
    valid_until: str
    approval_mode: ApprovalMode
    revocable: bool = True
    revoked_at: str | None = None

    def validate(self) -> None:
        if not self.id or not self.owner_id or not self.capability_patterns or not self.effects:
            raise DomainValidationError("delegation grant is incomplete")
        if self.visibility not in {"private", "organization", "public"}:
            raise DomainValidationError("unsupported grant visibility")
        if self.max_cost < 0 or self.max_executions < 0:
            raise DomainValidationError("grant limits must be non-negative")
        if parse_timestamp(self.valid_until) <= parse_timestamp(self.valid_from):
            raise DomainValidationError("grant valid_until must be later than valid_from")
        if self.revoked_at:
            parse_timestamp(self.revoked_at)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    id: str
    intent_id: str
    decision: Decision
    reason_codes: tuple[str, ...]
    policy_version: str
    required_approvals: tuple[str, ...] = ()
    allowed_at: str | None = None
    decided_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.intent_id or not self.reason_codes or not self.policy_version:
            raise DomainValidationError("policy decision requires id, intent, reason codes, and policy version")
        if self.allowed_at:
            parse_timestamp(self.allowed_at)
        parse_timestamp(self.decided_at)


@dataclass(frozen=True, slots=True)
class ToolRun:
    id: str
    intent_id: str
    capability_id: str
    capability_version: str
    idempotency_key: str
    status: str
    input_digest: str
    output_digest: str
    environment: str
    started_at: str
    completed_at: str | None = None
    exit_code: int | None = None
    error_digest: str | None = None


@dataclass(frozen=True, slots=True)
class Artifact:
    id: str
    tool_run_id: str
    goal_session_id: str
    kind: str
    locator: str
    content_hash: str
    owner_id: str
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class CriterionResult:
    criterion_id: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class Evaluation:
    id: str
    goal_session_id: str
    plan_node_id: str
    verdict: EvaluationVerdict
    criteria_results: tuple[CriterionResult, ...]
    evidence_ids: tuple[str, ...]
    evaluator: str
    confidence: float
    recommended_recovery: RecoveryAction | None = None
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.goal_session_id or not self.plan_node_id:
            raise DomainValidationError("evaluation requires id, goal, and plan node")
        if self.evaluator not in {"deterministic", "model_assisted", "human"}:
            raise DomainValidationError("unsupported evaluator")
        if not 0.0 <= self.confidence <= 1.0:
            raise DomainValidationError("evaluation confidence must be between 0 and 1")
        if not self.evidence_ids:
            raise DomainValidationError("evaluation requires evidence")


@dataclass(frozen=True, slots=True)
class EvidenceLink:
    id: str
    goal_session_id: str
    trace_id: str
    claim_type: str
    claim_id: str
    evidence_type: str
    evidence_id: str
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class MemoryProposal:
    id: str
    goal_session_id: str
    type: MemoryType
    content: dict[str, Any]
    provenance_ids: tuple[str, ...]
    confidence: Confidence
    data_class: DataClass
    expires_at: str | None = None
    supersedes_id: str | None = None
    conflict_strategy: str = "require_review"
    requested_by: str = "agent"
    status: str = "proposed"
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.id or not self.goal_session_id or not self.provenance_ids:
            raise DomainValidationError("memory proposal requires id, goal, and provenance")
        if self.conflict_strategy not in {"reject", "keep_both", "require_review"}:
            raise DomainValidationError("unsupported memory conflict strategy")
        if self.requested_by not in {"agent", "user", "settings_api"}:
            raise DomainValidationError("unsupported memory proposal origin")
        if self.expires_at:
            parse_timestamp(self.expires_at)


@dataclass(frozen=True, slots=True)
class ImprovementProposal:
    id: str
    goal_session_id: str
    target_type: str
    change: dict[str, Any]
    evidence_ids: tuple[str, ...]
    test_plan: str
    rollout: str
    status: str = "proposed"
    approval_id: str | None = None
    created_at: str = field(default_factory=utc_now)

    def validate(self) -> None:
        if self.target_type not in {"prompt", "procedure", "capability_parameter", "capability_code", "policy", "grant"}:
            raise DomainValidationError("unsupported improvement target")
        if not self.evidence_ids or not self.test_plan.strip() or not self.rollout.strip():
            raise DomainValidationError("improvement proposal requires evidence, test plan, and rollout")


@dataclass(frozen=True, slots=True)
class DomainEvent:
    event_id: str
    type: str
    schema_version: int
    trace_id: str
    goal_session_id: str | None
    occurred_at: str
    producer: str
    payload: dict[str, Any]

    def validate(self) -> None:
        if not self.event_id or not self.type or self.schema_version < 1 or not self.trace_id or not self.producer:
            raise DomainValidationError("domain event is incomplete")
        parse_timestamp(self.occurred_at)


@dataclass(frozen=True, slots=True)
class DurableJob:
    id: str
    kind: str
    dedup_key: str
    payload: dict[str, Any]
    status: str = "pending"
    attempts: int = 0
    available_at: str = field(default_factory=utc_now)
    last_error: str | None = None
    created_at: str = field(default_factory=utc_now)


def dataclass_payload(value: Any) -> dict[str, Any]:
    """dataclass / enum を SQLite JSON 列へ安定変換する。"""
    return json.loads(json.dumps(asdict(value), default=lambda item: item.value if isinstance(item, StrEnum) else str(item), ensure_ascii=False))
