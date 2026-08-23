"""Single source of truth for VIGIL specialist domains and availability."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from vigil.specialists.models import Domain


@dataclass(frozen=True)
class SpecialistDescriptor:
    """Stable product contract for one bounded specialist workflow."""

    id: Domain
    label: str
    label_ja: str
    purpose: str
    task_types: tuple[str, ...]
    allowed_roles: tuple[str, ...]
    forbidden: tuple[str, ...]
    requires_review_for: tuple[str, ...]
    core_delegateable: bool = True
    core_blocked_reason: str = ""
    evidence_required_for: tuple[str, ...] = ()
    required_context: tuple[str, ...] = ()

    def to_dict(self, *, provider_ready: bool | None = None) -> dict[str, Any]:
        available = self.core_delegateable and (provider_ready is not False)
        blocked_reason = ""
        if not self.core_delegateable:
            blocked_reason = self.core_blocked_reason
        elif provider_ready is False:
            blocked_reason = "specialist model provider is not configured"
        return {
            "id": self.id,
            "label": self.label,
            "label_ja": self.label_ja,
            "purpose": self.purpose,
            "tasks": list(self.task_types),
            "allowed_roles": list(self.allowed_roles),
            "forbidden": list(self.forbidden),
            "requires_review_for": list(self.requires_review_for),
            "registered": True,
            "core_delegateable": self.core_delegateable,
            "core_available": available,
            "web_console_available": True,
            "blocked_reason": blocked_reason,
            "evidence_required_for": list(self.evidence_required_for),
            "required_context": list(self.required_context),
        }


SPECIALIST_REGISTRY: tuple[SpecialistDescriptor, ...] = (
    SpecialistDescriptor(
        id="sales",
        label="Sales",
        label_ja="営業",
        purpose="evidence-led B2B sales research and draft preparation",
        task_types=("account_brief", "crm_sync_preview", "lead_research", "meeting_extract", "proposal_draft"),
        allowed_roles=("operator", "sales_rep", "sales_manager", "revops_admin", "auditor"),
        forbidden=("external sending", "CRM writes", "price finalization", "contract changes"),
        requires_review_for=("proposal_draft", "crm_sync_preview"),
    ),
    SpecialistDescriptor(
        id="cybersecurity",
        label="Cybersecurity",
        label_ja="サイバーセキュリティ",
        purpose="defensive alert triage, investigation, threat hunting, and response planning",
        task_types=("alert_triage", "investigate", "response_plan", "threat_hunt"),
        allowed_roles=("operator", "viewer", "soc_analyst", "incident_commander", "security_admin", "auditor"),
        forbidden=("offensive security", "intrusion", "credential theft", "isolation or blocking execution"),
        requires_review_for=("alert_triage", "investigate", "response_plan", "threat_hunt"),
    ),
    SpecialistDescriptor(
        id="research",
        label="Research",
        label_ja="リサーチ",
        purpose="evidence-led research, critique, and report drafting",
        task_types=("critic", "extract", "question", "report", "search"),
        allowed_roles=("operator", "researcher", "reviewer", "research_admin", "auditor"),
        forbidden=("fabricated claims", "fabricated citations", "citation without a locator"),
        requires_review_for=("critic", "extract", "question", "report", "search"),
        evidence_required_for=("extract", "report"),
    ),
    SpecialistDescriptor(
        id="medical",
        label="Clinical Support",
        label_ja="臨床支援",
        purpose="clinical decision support for an authenticated qualified clinician",
        task_types=("clinical_summary", "guideline_search", "intake", "medication_check", "patient_communication"),
        allowed_roles=("physician", "nurse", "pharmacist", "clinical_admin", "auditor"),
        forbidden=("autonomous diagnosis", "prescription change", "final triage", "patient instruction without clinician approval"),
        requires_review_for=("clinical_summary", "guideline_search", "intake", "medication_check", "patient_communication"),
        core_delegateable=False,
        core_blocked_reason="requires authenticated clinician role, purpose, patient reference, and consent reference",
        required_context=("purpose", "patient_ref", "consent_ref", "qualified clinician role"),
    ),
    SpecialistDescriptor(
        id="coding",
        label="Coding",
        label_ja="コーディング",
        purpose=(
            "repository assessment, architecture and code review, patch drafting and application "
            "through the executor sandbox, and test planning"
        ),
        task_types=("architecture_review", "code_review", "patch_draft", "repo_assessment", "test_plan"),
        allowed_roles=("operator", "developer", "maintainer", "reviewer", "auditor"),
        forbidden=("command execution", "secret access", "deployment"),
        requires_review_for=("patch_draft",),
    ),
    SpecialistDescriptor(
        id="code_tester",
        label="Code Tester",
        label_ja="コードテスター",
        purpose=(
            "relentless adversarial testing analysis of supplied code: exhaustive test design, "
            "failure hunting, coverage-gap audits, flakiness diagnosis, and regression probes"
        ),
        task_types=(
            "test_design",
            "failure_hunt",
            "coverage_gap_audit",
            "flaky_diagnosis",
            "regression_probe",
        ),
        allowed_roles=("operator", "developer", "maintainer", "reviewer", "auditor"),
        forbidden=(
            "file writes",
            "command execution",
            "test execution",
            "secret access",
            "deployment",
            "testing against production or third-party systems",
        ),
        requires_review_for=("failure_hunt", "regression_probe"),
        required_context=("code under test as bounded input text or registered evidence",),
    ),
    SpecialistDescriptor(
        id="flamingo",
        label="Flamingo Browser",
        label_ja="Flamingo ブラウザ操作",
        purpose="bounded browser operation executed by the local Flamingo browser agent",
        task_types=("observe", "extract", "run_task"),
        allowed_roles=("operator", "researcher", "developer", "auditor"),
        forbidden=(
            "CAPTCHA or anti-bot evasion",
            "domains on Flamingo's denylist",
            "credential entry",
            "personal browser profile access",
            "unapproved file uploads",
        ),
        requires_review_for=("run_task",),
    ),
)

SPECIALISTS_BY_ID: dict[Domain, SpecialistDescriptor] = {
    descriptor.id: descriptor for descriptor in SPECIALIST_REGISTRY
}


def specialist_ids() -> tuple[Domain, ...]:
    return tuple(descriptor.id for descriptor in SPECIALIST_REGISTRY)


def specialist_descriptor(domain: str) -> SpecialistDescriptor | None:
    if domain not in SPECIALISTS_BY_ID:
        return None
    return SPECIALISTS_BY_ID[cast(Domain, domain)]


def specialist_catalog(*, provider_ready: bool | None = None) -> dict[str, Any]:
    """Return a versioned catalog suitable for all surfaces and APIs."""
    specialists = [descriptor.to_dict(provider_ready=provider_ready) for descriptor in SPECIALIST_REGISTRY]
    return {
        "schema_version": "specialist-catalog/v2",
        "source": "runtime_registry",
        "count": len(specialists),
        "provider_ready": provider_ready,
        "specialists": specialists,
    }


def specialist_definitions() -> dict[str, dict[str, Any]]:
    """Compatibility projection consumed by the Cortex delegation prompt."""
    return {
        descriptor.id: {
            "purpose": descriptor.purpose,
            "tasks": list(descriptor.task_types),
            "requires_review": list(descriptor.requires_review_for),
            "forbidden": list(descriptor.forbidden),
        }
        for descriptor in SPECIALIST_REGISTRY
    }
