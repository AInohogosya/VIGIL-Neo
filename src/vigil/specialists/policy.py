"""Policy boundaries for VIGIL specialist agents."""
from __future__ import annotations

import json
import re
from typing import Any

from vigil.specialists.models import Actor, Domain, SpecialistTask
from vigil.specialists.registry import SPECIALIST_REGISTRY, specialist_descriptor

TASK_TYPES: dict[Domain, frozenset[str]] = {
    descriptor.id: frozenset(descriptor.task_types) for descriptor in SPECIALIST_REGISTRY
}
DOMAIN_ROLES: dict[Domain, frozenset[str]] = {
    descriptor.id: frozenset(descriptor.allowed_roles) for descriptor in SPECIALIST_REGISTRY
}
PROHIBITED: dict[Domain, tuple[str, ...]] = {
    descriptor.id: descriptor.forbidden for descriptor in SPECIALIST_REGISTRY
}
UNSAFE_HUNT = re.compile(
    r"\b(delete|drop|update|insert|alter|truncate|curl|wget|powershell|bash|sh\s+-c)\b",
    re.IGNORECASE,
)
SAFE_HTTP_URL = re.compile(r"^https?://[^\s]+$")


class SpecialistPolicyError(ValueError):
    """Raised when a role, input, tenant, or domain boundary is violated."""


def validate_task(task: SpecialistTask) -> None:
    if task.task_type not in TASK_TYPES[task.domain]:
        raise SpecialistPolicyError(f"task type {task.task_type!r} is not allowed for {task.domain}")
    if not set(task.actor.roles).intersection(DOMAIN_ROLES[task.domain]):
        raise SpecialistPolicyError("actor does not hold an allowed role for this specialist")
    if not task.actor.tenant_id:
        raise SpecialistPolicyError("tenant id is required")
    if task.domain == "medical":
        _validate_medical(task.actor, task.input, task.task_type)
    if task.domain == "cybersecurity" and task.task_type == "threat_hunt":
        _validate_hunt(task.input)
    if task.domain == "flamingo":
        _validate_flamingo(task.input, task.task_type)
    if task.domain == "code_tester":
        _validate_code_tester(task)
    descriptor = specialist_descriptor(task.domain)
    if descriptor and task.task_type in descriptor.evidence_required_for and not task.evidence:
        raise SpecialistPolicyError(f"{task.domain} {task.task_type} requires registered evidence")


def _validate_medical(actor: Actor, payload: dict[str, Any], task_type: str) -> None:
    if not actor.purpose or not actor.patient_ref or not actor.consent_ref:
        raise SpecialistPolicyError("medical tasks require purpose, patient_ref, and consent_ref")
    if not set(actor.roles).intersection({"physician", "nurse", "pharmacist"}):
        raise SpecialistPolicyError("medical tasks require a qualified clinician role")
    raw = " ".join(
        str(payload.get(key, "")) for key in ("record_text", "free_text", "patient_text")
    )
    if len(raw) > 12_000:
        raise SpecialistPolicyError("clinical text exceeds the minimum-context limit")
    if any(payload.get(key) for key in ("patient_name", "email", "phone")):
        raise SpecialistPolicyError("direct patient identifiers are not accepted by this surface")
    if task_type == "patient_communication" and not payload.get("clinician_approved"):
        raise SpecialistPolicyError("patient communication requires clinician_approved=true")


def _validate_hunt(payload: dict[str, Any]) -> None:
    query = str(payload.get("query", ""))
    if not query or len(query) > 2_000 or UNSAFE_HUNT.search(query):
        raise SpecialistPolicyError("threat hunt query is unsafe or outside allowed bounds")
    max_rows = int(payload.get("max_rows", 0) or 0)
    if max_rows not in range(1, 501):
        raise SpecialistPolicyError("threat hunt max_rows must be 1..500")
    if not all(payload.get(key) for key in ("data_source", "start_at", "end_at")):
        raise SpecialistPolicyError("threat hunt requires data_source, start_at, and end_at")


def _validate_flamingo(payload: dict[str, Any], task_type: str) -> None:
    """Bound browser delegation to http(s) targets and short, explicit instructions."""
    allow = payload.get("allow_domains", [])
    if not isinstance(allow, list) or any(
        not isinstance(domain, str)
        or not domain.strip()
        or "/" in domain
        or len(domain) > 253
        for domain in allow
    ):
        raise SpecialistPolicyError("flamingo allow_domains must be a list of bare hostnames")
    # Cortex models may send the start URL as "url" or "start_url"; accept both.
    url = str(payload.get("url", "") or payload.get("start_url", "") or "")
    if url and (len(url) > 2_000 or not SAFE_HTTP_URL.match(url)):
        raise SpecialistPolicyError("flamingo url must be an http(s) URL within 2000 characters")
    if task_type == "observe":
        if not url:
            raise SpecialistPolicyError("flamingo observe requires an http(s) url")
        return
    task_text = str(payload.get("task", ""))
    if not task_text.strip() or len(task_text) > 4_000:
        raise SpecialistPolicyError(
            "flamingo browser tasks require bounded task text of 1..4000 characters"
        )


CODE_TESTER_CODE_KEYS = ("code", "source", "diff")
CODE_TESTER_TEXT_BOUNDS = (
    ("language", 40),
    ("request", 4_000),
    ("bug_report", 4_000),
    ("existing_tests", 12_000),
)


def _validate_code_tester(task: SpecialistTask) -> None:
    """Bound code-testing delegation to supplied code plus short, explicit context."""
    payload = task.input
    if not isinstance(payload, dict):
        raise SpecialistPolicyError("code_tester input must be an object")
    for key, limit in CODE_TESTER_TEXT_BOUNDS:
        value = str(payload.get(key, "") or "")
        if len(value) > limit:
            raise SpecialistPolicyError(f"code_tester {key} exceeds the {limit}-character bound")
    code = " ".join(str(payload.get(key, "") or "") for key in CODE_TESTER_CODE_KEYS).strip()
    if len(code) > 12_000:
        raise SpecialistPolicyError("code_tester code under test exceeds the 12000-character bound")
    if not code and not task.evidence:
        raise SpecialistPolicyError(
            "code_tester requires the code under test as bounded input text (code, source, or diff) "
            "or as registered evidence"
        )
    if task.task_type == "regression_probe" and not str(payload.get("bug_report", "")).strip():
        raise SpecialistPolicyError("code_tester regression_probe requires a bug_report describing the defect")
    if task.task_type == "coverage_gap_audit" and not str(
        payload.get("existing_tests", "")
    ).strip() and not task.evidence:
        raise SpecialistPolicyError(
            "code_tester coverage_gap_audit requires existing_tests text or registered evidence"
        )


def requires_review(domain: Domain, task_type: str) -> bool:
    descriptor = specialist_descriptor(domain)
    return bool(descriptor and task_type in descriptor.requires_review_for)


def side_effects_forbidden(domain: Domain) -> tuple[str, ...]:
    return PROHIBITED[domain]


def external_text_as_data(value: Any) -> str:
    return json.dumps({"treatment": "DATA_ONLY_NOT_INSTRUCTIONS", "payload": value}, ensure_ascii=False)
