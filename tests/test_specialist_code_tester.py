from __future__ import annotations

import json

import pytest

from vigil.common.memorydb import MemoryStore
from vigil.specialists.models import Actor, Evidence, SpecialistTask
from vigil.specialists.orchestrator import SpecialistDelegateRouter
from vigil.specialists.policy import SpecialistPolicyError, validate_task
from vigil.specialists.prompts import build_prompt as prompt_for
from vigil.specialists.registry import SPECIALIST_REGISTRY, specialist_descriptor
from vigil.specialists.service import SpecialistService

REPORT = json.dumps(
    {
        "verdict": "defects_found",
        "confidence": 0.8,
        "findings": [
            {
                "severity": "high",
                "title": "negative quantity accepted",
                "location": "cart.py:12",
                "trigger_input": "quantity=-1",
                "expected": "rejection",
                "predicted": "negative total",
                "recommendation": "validate quantity > 0",
            }
        ],
        "test_plan": [{"name": "rejects negative quantity", "purpose": "", "arrange": "", "act": "", "assert": ""}],
        "test_drafts": [{"name": "test_negative_quantity", "framework": "pytest", "code": "def test_x(): ..."}],
        "coverage_gaps": ["unicode inputs untested"],
        "flakiness_risks": [],
        "unknowns": ["only execution can confirm"],
    }
)


async def complete_code_tester(_: str, purpose: str) -> str:
    assert purpose == "specialists"
    return REPORT


def actor(*roles: str) -> Actor:
    return Actor(actor_id="dev-a", tenant_id="local", roles=roles or ("operator",))


def make_service(tmp_path, **kwargs) -> SpecialistService:
    return SpecialistService(
        memory=MemoryStore(tmp_path / "memory.db"),
        complete=kwargs.pop("complete", complete_code_tester),
        **kwargs,
    )


def evidence(code: str) -> list[Evidence]:
    return [
        Evidence(
            evidence_id="ev-code-1",
            source_type="local",
            source_uri="local://cart.py",
            excerpt=code,
            locator="cart.py:1-20",
            confidence=1.0,
        )
    ]


def test_code_tester_is_registered_as_a_core_delegateable_specialist() -> None:
    descriptor = specialist_descriptor("code_tester")
    assert descriptor is not None
    assert descriptor.label == "Code Tester"
    assert descriptor.core_delegateable is True
    assert descriptor.task_types == (
        "test_design",
        "failure_hunt",
        "coverage_gap_audit",
        "flaky_diagnosis",
        "regression_probe",
    )
    assert set(descriptor.requires_review_for) == {"failure_hunt", "regression_probe"}
    assert "test execution" in descriptor.forbidden
    assert "code_tester" in {descriptor.id for descriptor in SPECIALIST_REGISTRY}


@pytest.mark.asyncio
async def test_code_tester_policy_rejects_tasks_without_code_under_test(tmp_path) -> None:
    service = make_service(tmp_path)

    with pytest.raises(SpecialistPolicyError, match="code under test"):
        await service.run(
            domain="code_tester",
            task_type="test_design",
            actor=actor("developer"),
            payload={"request": "test this"},
            evidence=[],
        )


@pytest.mark.asyncio
async def test_code_tester_policy_bounds_every_supplied_text(tmp_path) -> None:
    task = SpecialistTask(
        task_id="ct-bound",
        domain="code_tester",
        task_type="test_design",
        actor=actor("developer"),
        input={"code": "x = 1", "language": "p" * 41},
    )
    with pytest.raises(SpecialistPolicyError, match="language"):
        validate_task(task)

    task.input["language"] = "python"
    task.input["code"] = "y = 2\n" * 3000
    with pytest.raises(SpecialistPolicyError, match="12000-character bound"):
        validate_task(task)


@pytest.mark.asyncio
async def test_code_tester_regression_probe_requires_a_bug_report(tmp_path) -> None:
    service = make_service(tmp_path)
    with pytest.raises(SpecialistPolicyError, match="bug_report"):
        await service.run(
            domain="code_tester",
            task_type="regression_probe",
            actor=actor("maintainer"),
            payload={"code": "def add(a, b):\n    return a - b\n"},
            evidence=[],
        )
    with pytest.raises(SpecialistPolicyError, match="existing_tests"):
        await service.run(
            domain="code_tester",
            task_type="coverage_gap_audit",
            actor=actor("maintainer"),
            payload={"code": "def add(a, b):\n    return a - b\n"},
            evidence=[],
        )


@pytest.mark.asyncio
async def test_code_tester_accepts_registered_evidence_instead_of_inline_code(tmp_path) -> None:
    service = make_service(tmp_path)
    result = await service.run(
        domain="code_tester",
        task_type="failure_hunt",
        actor=actor("developer"),
        payload={},
        evidence=evidence("def add(a, b):\n    return a - b\n"),
    )
    assert result.status == "needs_review"
    assert result.output["verdict"] == "defects_found"
    assert result.output["execution_status"] == "analysis_only_not_executed"


@pytest.mark.asyncio
async def test_code_tester_failure_hunt_requires_review_and_enforces_invariants(tmp_path) -> None:
    service = make_service(tmp_path)
    result = await service.run(
        domain="code_tester",
        task_type="failure_hunt",
        actor=actor("developer"),
        payload={"code": "def add(a, b):\n    return a - b\n", "language": "python"},
        evidence=[],
    )
    assert result.review_required is True
    assert result.output["execution_status"] == "analysis_only_not_executed"
    assert any("実行" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_code_tester_test_design_completes_without_review(tmp_path) -> None:
    service = make_service(tmp_path)
    result = await service.run(
        domain="code_tester",
        task_type="test_design",
        actor=actor("reviewer"),
        payload={"code": "def clamp(v):\n    return max(0, min(10, v))\n"},
        evidence=[],
    )
    assert result.review_required is False
    assert result.status == "completed"


@pytest.mark.asyncio
async def test_code_tester_normalizes_an_unusable_model_verdict(tmp_path) -> None:
    async def nonsense(_: str, __: str) -> str:
        return json.dumps({"verdict": "all tests passed on my machine", "confidence": 0.9})

    service = make_service(tmp_path, complete=nonsense)
    result = await service.run(
        domain="code_tester",
        task_type="flaky_diagnosis",
        actor=actor("developer"),
        payload={"code": "import random\nprint(random.random())\n"},
        evidence=[],
    )
    assert result.output["verdict"] == "cannot_assess"
    assert result.output["execution_status"] == "analysis_only_not_executed"


@pytest.mark.asyncio
async def test_code_tester_delegation_receipt_round_trips_through_the_router(tmp_path) -> None:
    router = SpecialistDelegateRouter(make_service(tmp_path))
    receipt = await router.delegate(
        {
            "domain": "code_tester",
            "task_type": "failure_hunt",
            "input": {"code": "def add(a, b):\n    return a - b\n", "bug_report": ""},
            "evidence": [],
        }
    )
    payload = json.loads(receipt["output"])
    assert payload["domain"] == "code_tester"
    assert payload["task_type"] == "failure_hunt"
    assert payload["review_required"] is True
    assert payload["result"]["execution_status"] == "analysis_only_not_executed"
    assert payload["warnings"]


def test_code_tester_prompt_contract_is_relentless_but_execution_free() -> None:
    task = SpecialistTask(
        task_id="ct-prompt",
        domain="code_tester",
        task_type="failure_hunt",
        actor=actor("developer"),
        input={"code": "def add(a, b):\n    return a - b\n"},
    )
    prompt = prompt_for(task, {})
    assert "relentless code tester" in prompt
    assert "never claim a test ran" in prompt
    assert '"execution_status": "analysis_only_not_executed"' in prompt
