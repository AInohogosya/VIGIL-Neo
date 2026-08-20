from __future__ import annotations

import asyncio
from pathlib import Path

from vigil.cli import _build_core_runtime
from vigil.common.config import Config
from vigil.core.core import explicit_code_savant_act
from vigil.specialists.orchestrator import (
    SPECIALIST_DEFINITIONS,
    is_specialist_inventory_question,
    specialist_catalog,
    specialist_inventory_response,
)
from vigil.specialists.policy import DOMAIN_ROLES, PROHIBITED, TASK_TYPES
from vigil.specialists.registry import SPECIALIST_REGISTRY


def test_catalog_and_policy_are_derived_from_one_registry() -> None:
    catalog = specialist_catalog(provider_ready=True)
    ids = [descriptor.id for descriptor in SPECIALIST_REGISTRY]

    assert catalog["schema_version"] == "specialist-catalog/v2"
    assert catalog["source"] == "runtime_registry"
    assert catalog["count"] == len(ids) == 5
    assert [item["id"] for item in catalog["specialists"]] == ids
    assert list(SPECIALIST_DEFINITIONS) == ids
    assert list(TASK_TYPES) == ids
    assert list(DOMAIN_ROLES) == ids
    assert list(PROHIBITED) == ids
    assert "Seven" not in str(catalog)


def test_catalog_distinguishes_registered_and_core_delegateable() -> None:
    catalog = specialist_catalog(provider_ready=True)
    medical = next(item for item in catalog["specialists"] if item["id"] == "medical")

    assert medical["registered"] is True
    assert medical["web_console_available"] is True
    assert medical["core_delegateable"] is False
    assert medical["core_available"] is False
    assert "authenticated clinician" in medical["blocked_reason"]


def test_unknown_name_is_deterministically_rejected_without_repeating_it() -> None:
    question = "Is Seven a registered specialist?"

    assert is_specialist_inventory_question(question)
    response = specialist_inventory_response(question, lang="en", provider_ready=True)
    assert "not registered" in response
    assert "Seven" not in response


def test_explicit_code_savant_request_normalizes_to_code_act() -> None:
    request = (
        'type=spawn_savant, params.kind=code, '
        'params.payload={"path":"~/Desktop/tic_tac_toe.html"}'
    )
    act = explicit_code_savant_act(request)
    assert act is not None
    assert act.type == "spawn_savant"
    assert act.params["kind"] == "code"
    assert act.params["payload"] == {"path": "~/Desktop/tic_tac_toe.html"}



def test_explicit_code_savant_execution_replaces_conflicting_model_narration() -> None:
    source = Path("src/vigil/core/core.py").read_text(encoding="utf-8")
    assert "accurate code savant execution report" in source
    assert "コードサヴァント実行結果: {{tool_output}}" in source
    assert "acts = [\n                requested_act," in source


def test_code_execution_request_is_not_intercepted_as_catalog_query() -> None:
    request = (
        "今すぐ spawn_savant を kind=code で実行し、payload.path=~/Desktop/tic_tac_toe.html "
        "に完全なスタンドアロンHTMLを作成・上書きしてください。"
    )
    assert not is_specialist_inventory_question(request)


def test_core_answers_catalog_request_before_cortex_on_cui_surface(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    delivered: list[dict] = []

    async def speak_sink(params: dict) -> str:
        delivered.append(params)
        return "catalog-receipt"

    runtime = _build_core_runtime(cfg, dry=True, speak_sink=speak_sink)
    event = runtime.core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key="cui:local:catalog-test",
        salience=0.95,
        payload={"text": "What specialist subagents are available?"},
    )

    asyncio.run(runtime.core._consume_event(event))

    assert len(delivered) == 1
    assert delivered[0]["context_key"] == "cui:local:catalog-test"
    assert "5 registered specialist domains" in delivered[0]["text"]
    assert "Seven" not in delivered[0]["text"]
    assert not runtime.core.bazaar.user_interrupt


def test_core_answers_catalog_followup_from_thread_history(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    delivered: list[dict] = []

    async def speak_sink(params: dict) -> str:
        delivered.append(params)
        return "catalog-receipt"

    runtime = _build_core_runtime(cfg, dry=True, speak_sink=speak_sink)
    context_key = "cui:local:catalog-followup"
    initial = runtime.core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key=context_key,
        salience=0.95,
        payload={"text": "サブエージェントは何個ある？"},
    )
    followup = runtime.core.sensorium.normalize(
        source="cui",
        channel="cui",
        context_key=context_key,
        salience=0.95,
        payload={"text": "そんなはずがない"},
    )

    asyncio.run(runtime.core._consume_event(initial))
    asyncio.run(runtime.core._consume_event(followup))

    assert len(delivered) == 2
    assert "登録済みの専門サブエージェントは5つです" in delivered[-1]["text"]
    assert not runtime.core.bazaar.user_interrupt


def test_core_runtime_owns_shared_specialist_service(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)

    runtime = _build_core_runtime(cfg, dry=True)

    assert runtime.specialists is not None
    assert runtime.core.executor._specialist_delegate is not None


def test_specialist_surface_is_catalog_driven_and_reachable() -> None:
    server = Path("src/vigil/web/server.py").read_text(encoding="utf-8")
    script = Path("src/vigil/web/static/specialists.js").read_text(encoding="utf-8")
    page = Path("src/vigil/web/static/specialists.html").read_text(encoding="utf-8")
    dashboard = Path("src/vigil/web/static/index.html").read_text(encoding="utf-8")
    css = Path("src/vigil/web/static/specialists.css").read_text(encoding="utf-8")

    assert 'path in ("/specialists", "/specialists.html")' in server
    assert 'data-specialists-host' in page
    assert 'api("/api/specialists/catalog")' in script
    assert 'const domains = {' not in script
    assert '.specialist-medical[hidden] { display: none; }' in css
    assert 'href="/specialists"' in dashboard
