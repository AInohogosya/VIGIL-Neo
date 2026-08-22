"""Typed domain model for VIGIL's product specialist agents.

The agents are deliberately policy-first: their outputs are drafts, evidence,
and review requests. No domain model represents an unattended high-impact action.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Domain = Literal["sales", "cybersecurity", "research", "medical", "coding", "code_tester", "flamingo"]
TaskStatus = Literal["queued", "running", "completed", "failed", "needs_review"]
ApprovalStatus = Literal["pending", "approved", "rejected", "expired", "executed"]


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    source_type: str
    source_uri: str
    excerpt: str
    locator: str = ""
    confidence: float = 0.0
    content_hash: str = ""
    relation: str = "supports"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.evidence_id,
            "source_type": self.source_type,
            "source_uri": self.source_uri,
            "excerpt": self.excerpt,
            "locator": self.locator,
            "confidence": self.confidence,
            "content_hash": self.content_hash,
            "relation": self.relation,
        }


@dataclass(frozen=True)
class Actor:
    actor_id: str
    roles: tuple[str, ...] = ("operator",)
    tenant_id: str = "local"
    purpose: str = ""
    patient_ref: str = ""
    consent_ref: str = ""

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None = None) -> Actor:
        payload = payload or {}
        raw_roles = payload.get("roles", ["operator"])
        roles = tuple(str(role).strip() for role in raw_roles if str(role).strip())
        return cls(
            actor_id=str(payload.get("actor_id") or "local-operator"),
            roles=roles or ("operator",),
            tenant_id=str(payload.get("tenant_id") or "local"),
            purpose=str(payload.get("purpose") or ""),
            patient_ref=str(payload.get("patient_ref") or ""),
            consent_ref=str(payload.get("consent_ref") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "actor_id": self.actor_id,
            "roles": list(self.roles),
            "tenant_id": self.tenant_id,
            "purpose": self.purpose,
            "patient_ref": self.patient_ref,
            "consent_ref": self.consent_ref,
        }


@dataclass
class SpecialistTask:
    task_id: str
    domain: Domain
    task_type: str
    actor: Actor
    input: dict[str, Any]
    evidence: list[Evidence] = field(default_factory=list)
    risk_level: str = "medium"
    status: TaskStatus = "queued"
    created_at: str = ""
    completed_at: str = ""


@dataclass
class SpecialistResult:
    task_id: str
    status: TaskStatus
    output: dict[str, Any]
    evidence: list[Evidence] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    review_required: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "output": self.output,
            "evidence": [item.to_dict() for item in self.evidence],
            "warnings": self.warnings,
            "review_required": self.review_required,
        }


@dataclass(frozen=True)
class Approval:
    approval_id: str
    task_id: str
    tenant_id: str
    action_type: str
    payload_digest: str
    requested_by: str
    status: ApprovalStatus
    expires_at: str
    created_at: str
    decided_by: str = ""
    decision_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "task_id": self.task_id,
            "tenant_id": self.tenant_id,
            "action_type": self.action_type,
            "payload_digest": self.payload_digest,
            "requested_by": self.requested_by,
            "status": self.status,
            "expires_at": self.expires_at,
            "created_at": self.created_at,
            "decided_by": self.decided_by,
            "decision_reason": self.decision_reason,
        }
