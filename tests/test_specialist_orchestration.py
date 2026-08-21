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
    is_specialist_inventory_followup,
    is_specialist_inventory_question,
    orchestrator_instructions,
    specialist_inventory,
    specialist_inventory_response,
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

    assert inventory["count"] == len(SPECIALIST_DEFINITIONS) == 5
    assert [item["id"] for item in inventory["specialists"]] == [
        "sales",
        "cybersecurity",
        "research",
        "medical",
        "coding",
    ]
    assert inventory["source"] == "runtime_registry"
    assert "Seven" not in {item["id"] for item in inventory["specialists"]}


def test_inventory_questions_are_detected_and_answered_from_the_registry() -> None:
    question = "\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u306f\u4f55\u500b\u3042\u308b\uff1f"
    assert is_specialist_inventory_question(question)
    assert is_specialist_inventory_question("What specialist subagents are available?")
    assert not is_specialist_inventory_question(
        "coding 専門サブエージェントを使って test_plan を実行してください"
    )
    assert not is_specialist_inventory_question(
        "Use the coding specialist to create a draft-only test plan."
    )
    assert is_specialist_inventory_question("\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u3092\u6301\u3063\u3066\u308b\uff1f")
    assert is_specialist_inventory_question("\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u306f\u3069\u3093\u306a\u306e\u3092\u6301\u3063\u3066\u308b\uff1f")
    assert is_specialist_inventory_question("\u30b3\u30fc\u30c7\u30a3\u30f3\u30b0\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u3057\u304b\u306a\u3044\u306e\uff1f")
    assert is_specialist_inventory_question("\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u306f\u305d\u308c\u3060\u3051\uff1f")

    response = specialist_inventory_response(question, lang="ja")
    for domain in ("sales", "cybersecurity", "research", "medical", "coding"):
        assert domain in response
    assert "5\u3064" in response
    assert "Seven" not in response

    unknown_name_response = specialist_inventory_response(
        "Is Seven a registered specialist?", lang="en"
    )
    assert "not registered" in unknown_name_response
    assert "Seven" not in unknown_name_response


def test_orchestrator_prompt_prohibits_unregistered_specialist_aliases() -> None:
    prompt = orchestrator_instructions()

    assert "FACTUAL SPECIALIST INVENTORY RULE" in prompt
    assert "runtime-registry facts" in prompt
    assert "sales|cybersecurity|research|medical|coding" in prompt
    assert "Seven" not in prompt


def test_specialist_inventory_followup_uses_prior_specialist_question() -> None:
    messages = [
        {"kind": "user", "text": "\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u3092\u6301\u3063\u3066\u308b\uff1f"},
        {"kind": "vigil", "text": "\u767b\u9332\u6e08\u307f\u306e\u5c02\u9580\u30b5\u30d6\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u306f5\u3064\u3067\u3059\u3002"},
        {"kind": "user", "text": "\u305d\u3093\u306a\u306f\u305a\u304c\u306a\u3044\u306a"},
    ]

    assert is_specialist_inventory_followup(messages[-1]["text"], messages)
    assert not is_specialist_inventory_followup("\u3053\u3093\u306b\u3061\u306f", messages)
