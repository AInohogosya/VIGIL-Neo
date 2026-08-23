from __future__ import annotations

import json

import pytest

from vigil.common.memorydb import MemoryStore
from vigil.specialists.models import Actor
from vigil.specialists.policy import SpecialistPolicyError
from vigil.specialists.service import SpecialistService


async def complete_sales(_: str, __: str) -> str:
    return json.dumps(
        {
            "facts": [],
            "assumptions": [],
            "unknowns": ["evidence unavailable"],
            "recommended_actions": ["review"],
            "proposal": {"pricing_draft": {"total": 999999}},
        }
    )


async def complete_security(_: str, __: str) -> str:
    return json.dumps(
        {
            "severity": "high",
            "response_actions": [
                {"action": "isolate host", "target": "host-1", "execution": "execute"}
            ],
        }
    )


async def complete_research(_: str, __: str) -> str:
    return json.dumps(
        {
            "claim_ledger": [
                {
                    "claim": "A claim",
                    "citations": [
                        {"evidence_id": "source-1", "locator": "p.1", "relation": "supports"}
                    ],
                }
            ]
        }
    )


async def complete_medical(_: str, __: str) -> str:
    return json.dumps({"summary": {"normalized_findings": []}, "review_required": False})


def complete_coding(edits: object):
    async def _complete(_: str, __: str) -> str:
        return json.dumps(
            {
                "findings": [],
                "patch_draft": "",
                "file_edits": edits,
                "unknowns": [],
            }
        )

    return _complete


def actor(*roles: str, **extra: str) -> Actor:
    return Actor(
        actor_id=extra.pop("actor_id", "operator-a"),
        tenant_id="local",
        roles=roles or ("operator",),
        purpose=extra.pop("purpose", "clinical support"),
        patient_ref=extra.pop("patient_ref", "patient-token"),
        consent_ref=extra.pop("consent_ref", "consent-token"),
    )


@pytest.mark.asyncio
async def test_sales_price_is_never_trusted_from_model(tmp_path) -> None:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=complete_sales)
    result = await service.run(
        domain="sales",
        task_type="proposal_draft",
        actor=actor("sales_rep"),
        payload={"unit_price": 100, "quantity": 2, "approved_discount_percent": 0},
        evidence=[],
    )
    assert result.review_required is True
    assert result.output["proposal"]["pricing_draft"]["total"] == 200
    assert result.output["proposal"]["pricing_draft"]["calculated_by"] == "vigil_deterministic_pricing"


@pytest.mark.asyncio
async def test_security_hunt_rejects_unsafe_syntax_and_response_is_proposal_only(tmp_path) -> None:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=complete_security)
    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="cybersecurity",
            task_type="threat_hunt",
            actor=actor("soc_analyst"),
            payload={
                "query": "delete from alerts",
                "data_source": "siem",
                "start_at": "2026-01-01T00:00:00Z",
                "end_at": "2026-01-02T00:00:00Z",
                "max_rows": 50,
            },
            evidence=[],
        )
    result = await service.run(
        domain="cybersecurity",
        task_type="response_plan",
        actor=actor("soc_analyst"),
        payload={},
        evidence=[],
    )
    assert result.output["response_actions"][0]["execution"] == "proposal_only"
    assert result.review_required is True


@pytest.mark.asyncio
async def test_research_requires_reproducible_evidence_locator(tmp_path) -> None:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=complete_research)
    result = await service.run(
        domain="research",
        task_type="report",
        actor=actor("researcher"),
        payload={"topic": "evidence"},
        evidence=SpecialistService.parse_evidence(
            [{"id": "source-1", "source_type": "paper", "source_uri": "local://paper", "excerpt": "Text", "locator": "p.1", "confidence": 1}]
        ),
    )
    assert result.output["claim_ledger"][0]["citations"][0]["locator"] == "p.1"


@pytest.mark.asyncio
async def test_medical_requires_clinical_context_and_always_requires_review(tmp_path) -> None:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=complete_medical)
    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="medical",
            task_type="intake",
            actor=Actor(actor_id="nurse-a", tenant_id="local", roles=("nurse",)),
            payload={"free_text": "synthetic data"},
            evidence=[],
        )
    result = await service.run(
        domain="medical",
        task_type="intake",
        actor=actor("nurse"),
        payload={"free_text": "synthetic data"},
        evidence=[],
    )
    assert result.review_required is True
    assert result.output["review_required"] is True


@pytest.mark.asyncio
async def test_coding_file_edits_are_normalized_for_executor_application(tmp_path) -> None:
    service = SpecialistService(
        memory=MemoryStore(tmp_path / "memory.db"),
        complete=complete_coding([{"path": "src/app.py", "content": "print('hi')\n"}]),
    )
    result = await service.run(
        domain="coding",
        task_type="patch_draft",
        actor=actor("developer"),
        payload={"request": "fix the greeting"},
        evidence=[],
    )
    assert result.output["apply_status"] == "ready_to_apply"
    assert result.output["file_edits"] == [{"path": "src/app.py", "content": "print('hi')\n"}]
    assert any("ワークスペース" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_coding_without_file_edits_stays_draft_only(tmp_path) -> None:
    service = SpecialistService(
        memory=MemoryStore(tmp_path / "memory.db"),
        complete=complete_coding([]),
    )
    result = await service.run(
        domain="coding",
        task_type="code_review",
        actor=actor("reviewer"),
        payload={"code": "x = 1\n"},
        evidence=[],
    )
    assert result.output["apply_status"] == "draft_only"
    assert "file_edits" not in result.output


@pytest.mark.asyncio
async def test_coding_file_edits_fail_closed_on_policy_bounds(tmp_path) -> None:
    too_many = [{"path": f"f{i}.txt", "content": "x"} for i in range(9)]
    oversized = [{"path": "big.txt", "content": "x" * 120_001}]
    for edits in (too_many, oversized):
        service = SpecialistService(
            memory=MemoryStore(tmp_path / "memory.db"),
            complete=complete_coding(edits),
        )
        with pytest.raises(ValueError, match=r"bound|120000"):
            await service.run(
                domain="coding",
                task_type="patch_draft",
                actor=actor("developer"),
                payload={},
                evidence=[],
            )


@pytest.mark.asyncio
async def test_approval_requires_a_second_actor(tmp_path) -> None:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=complete_sales)
    requester = actor("sales_rep", actor_id="requester")
    result = await service.run(
        domain="sales",
        task_type="lead_research",
        actor=requester,
        payload={"company_name": "Example"},
        evidence=[],
    )
    approval = service.request_approval(
        tenant_id="local",
        task_id=result.task_id,
        actor=requester,
        action_type="crm_write",
        payload={"account": "example"},
    )
    with pytest.raises(ValueError):
        service.decide_approval(actor=requester, approval_id=approval["approval_id"], approved=True)
    reviewer = actor("sales_manager", actor_id="reviewer")
    assert service.decide_approval(actor=reviewer, approval_id=approval["approval_id"], approved=True)
    assert service.snapshot(actor=reviewer)["pending_approvals"] == []


@pytest.mark.asyncio
async def test_specialist_audit_observer_receives_durable_lifecycle_events(tmp_path) -> None:
    observed: list[dict[str, object]] = []
    service = SpecialistService(
        memory=MemoryStore(tmp_path / "memory.db"),
        complete=complete_sales,
        audit_observer=observed.append,
    )

    result = await service.run(
        domain="sales",
        task_type="lead_research",
        actor=actor("sales_rep"),
        payload={"company_name": "Example"},
        evidence=[],
    )

    assert [event["event_type"] for event in observed] == ["task.started", "task.completed"]
    assert all(event["task_id"] == result.task_id for event in observed)
    persisted = service.snapshot(actor=actor("sales_rep"))["audit"]
    assert [event["event_id"] for event in persisted] == [event["event_id"] for event in reversed(observed)]
    assert observed[-1]["detail_json"] == {"task_type": "lead_research", "review_required": False}
