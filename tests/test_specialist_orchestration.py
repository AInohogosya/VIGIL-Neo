from __future__ import annotations

import json

import pytest

from vigil.common.memorydb import MemoryStore
from vigil.common.schema import Act
from vigil.core.cortex import Cortex
from vigil.executor.executor import Executor
from vigil.specialists.orchestrator import (
    SPECIALIST_DEFINITIONS,
    SpecialistDelegateRouter,
    orchestrator_instructions,
    specialist_inventory,
)
from vigil.specialists.service import SpecialistService


async def fake_complete(_: str, purpose: str) -> str:
    assert purpose == "specialists"
    return json.dumps(
        {
            "facts": [{"text": "confirmed", "evidence_ids": []}],
            "assumptions": [],
            "unknowns": [],
            "recommended_actions": ["review"],
            "proposal": {},
        }
    )


def build_router(tmp_path) -> SpecialistDelegateRouter:
    service = SpecialistService(memory=MemoryStore(tmp_path / "memory.db"), complete=fake_complete)
    return SpecialistDelegateRouter(service)


@pytest.mark.asyncio
async def test_executor_performs_real_bounded_sales_delegation(tmp_path) -> None:
    router = build_router(tmp_path)
    executor = Executor(
        workspace=tmp_path / "workspace",
        memory=MemoryStore(tmp_path / "executor.db"),
        specialist_delegate=router.delegate,
    )
    receipt = await executor.execute(
        Act(
            type="delegate_specialist",
            reason="the user requested an account research draft",
            params={"domain": "sales", "task_type": "lead_research", "input": {}, "evidence": []},
        )
    )
    assert receipt.ok
    payload = json.loads(receipt.output)
    assert payload["domain"] == "sales"
    assert payload["task_type"] == "lead_research"
    assert payload["task_id"]
    assert payload["warnings"]


@pytest.mark.asyncio
async def test_core_delegation_fails_closed_for_medical_without_clinician_context(tmp_path) -> None:
    router = build_router(tmp_path)
    with pytest.raises(ValueError, match="authenticated clinician context"):
        await router.delegate(
            {"domain": "medical", "task_type": "intake", "input": {}, "evidence": []}
        )


@pytest.mark.asyncio
async def test_router_rejects_unknown_domain_and_task_before_provider_call(tmp_path) -> None:
    router = build_router(tmp_path)
    with pytest.raises(ValueError, match="known domain"):
        await router.delegate({"domain": "unknown", "task_type": "x", "input": {}, "evidence": []})
    with pytest.raises(ValueError, match="not allowed"):
        await router.delegate({"domain": "sales", "task_type": "intake", "input": {}, "evidence": []})


def test_cortex_accepts_structured_delegate_specialist_act() -> None:
    thought = Cortex._parse(
        json.dumps(
            {
                "thought": "route this bounded request",
                "reasoning": "sales research is appropriate",
                "acts": [
                    {
                        "type": "delegate_specialist",
                        "reason": "use sales evidence drafting",
                        "params": {"domain": "sales", "task_type": "lead_research", "input": {}, "evidence": []},
                    }
                ],
            }
        )
    )
    assert thought.acts[0].type == "delegate_specialist"


def test_cortex_normalizes_single_edit_patch_list() -> None:
    thought = Cortex._parse(
        json.dumps(
            {
                "thought": "apply a minimal interface correction",
                "reasoning": "the imported symbol is missing",
                "acts": [
                    {
                        "type": "edit",
                        "reason": "add the missing prompt constant",
                        "params": {
                            "path": "config.py",
                            "patch": [{"old": "CONFIG = {", "new": "PROMPT = '>'\n\nCONFIG = {"}],
                        },
                    }
                ],
            }
        )
    )

    assert thought.acts[0].params["patch"] == {"old": "CONFIG = {", "new": "PROMPT = '>'\n\nCONFIG = {"}


def test_cortex_accepts_fenced_json_response() -> None:
    payload = {
        "thought": "answer the operator",
        "reasoning": "the fenced response is valid JSON",
        "acts": [{"type": "speak", "reason": "reply directly", "params": {"text": "done"}}],
    }
    thought = Cortex._parse(f"```json\n{json.dumps(payload)}\n```")
    assert thought.thought == "answer the operator"
    assert thought.acts[0].type == "speak"


def test_orchestrator_prompt_contains_definition_and_contract() -> None:
    prompt = orchestrator_instructions()
    assert "delegate_specialist" in prompt
    assert "SPECIALIST DEFINITIONS" in prompt
    assert "medical" in prompt
    assert "reproducible locator" in prompt


def test_core_runtime_binds_specialist_delegate_router(tmp_path) -> None:
    from vigil.cli import _build_core_runtime
    from vigil.common.config import Config

    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    runtime = _build_core_runtime(cfg, dry=True)
    assert runtime.core.executor._specialist_delegate is not None




def test_specialist_inventory_is_derived_from_the_runtime_registry() -> None:
    inventory = specialist_inventory()

    assert inventory["count"] == len(SPECIALIST_DEFINITIONS) == 7
    assert [item["id"] for item in inventory["specialists"]] == [
        "sales",
        "cybersecurity",
        "research",
        "medical",
        "coding",
        "code_tester",
        "flamingo",
    ]
    assert inventory["source"] == "runtime_registry"
    assert "Seven" not in {item["id"] for item in inventory["specialists"]}


def test_orchestrator_prompt_prohibits_unregistered_specialist_aliases() -> None:
    prompt = orchestrator_instructions()

    assert "FACTUAL SPECIALIST INVENTORY RULE" in prompt
    assert "runtime-registry facts" in prompt
    assert "SPECIALIST DEFINITIONS below" in prompt
    assert "sales|cybersecurity|research|medical|coding|code_tester|flamingo" in prompt
    assert "local Flamingo agent sandbox" in prompt
    assert "input.start_url" in prompt
    assert "host routes catalog questions without an LLM" not in prompt
    assert "Seven" not in prompt
