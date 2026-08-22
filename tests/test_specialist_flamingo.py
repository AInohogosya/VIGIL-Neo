from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from vigil.common.memorydb import MemoryStore
from vigil.specialists.flamingo import FlamingoAgentError, FlamingoBrowserAgent
from vigil.specialists.models import Actor, SpecialistTask
from vigil.specialists.orchestrator import SpecialistDelegateRouter
from vigil.specialists.policy import SpecialistPolicyError
from vigil.specialists.prompts import build_prompt
from vigil.specialists.registry import SPECIALIST_REGISTRY, specialist_descriptor
from vigil.specialists.service import SpecialistService

REPORT_JSON = json.dumps(
    {
        "task_id": "fl-task-1",
        "status": "completed",
        "steps": 3,
        "duration_seconds": 1.5,
        "result": "Searched the demo page.",
        "facts": {"heading": "Example Domain"},
    }
)


def actor(*roles: str) -> Actor:
    return Actor(actor_id="operator-a", tenant_id="local", roles=roles or ("operator",))


def make_service(tmp_path: Path, **kwargs) -> SpecialistService:
    from vigil.specialists.flamingo import default_flamingo_executors

    return SpecialistService(
        memory=MemoryStore(tmp_path / "memory.db"),
        complete=None,
        executors=kwargs.pop("executors", None) or default_flamingo_executors(),
        **kwargs,
    )


def test_flamingo_is_registered_as_a_core_delegateable_specialist() -> None:
    descriptor = specialist_descriptor("flamingo")
    assert descriptor is not None
    assert descriptor.core_delegateable is True
    assert descriptor.task_types == ("observe", "extract", "run_task")
    assert "run_task" in descriptor.requires_review_for
    assert any("denylist" in item for item in descriptor.forbidden)
    assert not any("allowlist" in item for item in descriptor.forbidden)
    assert "flamingo" in {descriptor.id for descriptor in SPECIALIST_REGISTRY}


@pytest.mark.asyncio
async def test_flamingo_policy_rejects_unbounded_inputs(tmp_path) -> None:
    service = make_service(tmp_path)

    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="flamingo", task_type="observe", actor=actor(), payload={}, evidence=[]
        )
    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="flamingo",
            task_type="run_task",
            actor=actor(),
            payload={"task": ""},
            evidence=[],
        )
    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="flamingo",
            task_type="observe",
            actor=actor(),
            payload={"url": "file:///etc/passwd"},
            evidence=[],
        )
    with pytest.raises(SpecialistPolicyError):
        await service.run(
            domain="flamingo",
            task_type="extract",
            actor=actor(),
            payload={"task": "x", "allow_domains": ["example.com/path"]},
            evidence=[],
        )


@pytest.mark.asyncio
async def test_flamingo_run_task_executes_and_requires_review(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run_task(self: FlamingoBrowserAgent, task: SpecialistTask) -> dict:
        assert task.input["task"] == "extract the heading"
        return {"agent": "flamingo", "status": "completed", "result": "Example Domain"}

    monkeypatch.setattr(FlamingoBrowserAgent, "run_task", fake_run_task)
    service = make_service(tmp_path)

    result = await service.run(
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        payload={"task": "extract the heading"},
        evidence=[],
    )

    assert result.review_required is True
    assert result.status == "needs_review"
    assert result.output["agent"] == "flamingo"
    assert result.warnings


@pytest.mark.asyncio
async def test_flamingo_observe_completes_without_review(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_observe(self: FlamingoBrowserAgent, task: SpecialistTask) -> dict:
        return {"agent": "flamingo", "status": "completed", "title": "Example Domain"}

    monkeypatch.setattr(FlamingoBrowserAgent, "observe", fake_observe)
    service = make_service(tmp_path)

    result = await service.run(
        domain="flamingo",
        task_type="observe",
        actor=actor(),
        payload={"url": "https://example.com"},
        evidence=[],
    )

    assert result.review_required is False
    assert result.status == "completed"


def _write_fake_agent(home: Path, body: str, exit_code: int = 0) -> Path:
    python_bin = home / ".venv" / "bin"
    python_bin.mkdir(parents=True)
    script = python_bin / "python"
    script.write_text(f"#!/bin/sh\ncat <<'JSON'\n{body}\nJSON\nexit {exit_code}\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def _write_argv_echo_agent(home: Path) -> Path:
    """Fake interpreter whose report embeds the CLI argv it was called with."""
    python_bin = home / ".venv" / "bin"
    python_bin.mkdir(parents=True)
    script = python_bin / "python"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        'print(json.dumps({"task_id": "fl-argv", "status": "completed", "steps": 1,\n'
        '                  "duration_seconds": 0.1, "result": "ok",\n'
        '                  "facts": {"argv": sys.argv[1:]}}))\n'
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def _clear_planner_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BROWSER_AGENT_API_KEY", raising=False)
    monkeypatch.delenv("VIGIL_FLAMINGO_CONFIG", raising=False)
    monkeypatch.delenv("VIGIL_FLAMINGO_HEADLESS", raising=False)


@pytest.mark.asyncio
async def test_flamingo_adapter_launches_the_llm_planner_and_honors_start_url_alias(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "browser-agent"
    (home / "config").mkdir(parents=True)
    (home / "config" / "openrouter.yaml").write_text("planner:\n  mode: remote_llm\n")
    _write_argv_echo_agent(home)
    _clear_planner_env(monkeypatch)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t5",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={
            "task": "extract the heading",
            "start_url": "https://example.com",
            "allow_domains": ["example.com"],
        },
    )

    output = await agent(task)

    argv = output["facts"]["argv"]
    assert "--headed" in argv
    assert "--headless" not in argv
    config_index = argv.index("--config")
    assert argv[config_index + 1].endswith("openrouter.yaml")
    instruction = argv[argv.index("run") + 1]
    assert instruction == "Go to https://example.com and then: extract the heading"
    assert argv[argv.index("--allow") + 1] == "example.com"


@pytest.mark.asyncio
async def test_flamingo_adapter_falls_back_to_remote_llm_flag_on_api_key(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    _write_argv_echo_agent(home)
    monkeypatch.delenv("VIGIL_FLAMINGO_CONFIG", raising=False)
    monkeypatch.setenv("BROWSER_AGENT_API_KEY", "test-key")
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t6",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={"task": "research apples"},
    )

    output = await agent(task)

    argv = output["facts"]["argv"]
    assert "--config" not in argv
    planner_index = argv.index("--planner")
    assert argv[planner_index + 1] == "remote_llm"


@pytest.mark.asyncio
async def test_flamingo_adapter_config_override_wins_over_bundled_config(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "browser-agent"
    (home / "config").mkdir(parents=True)
    (home / "config" / "openrouter.yaml").write_text("planner:\n  mode: remote_llm\n")
    custom = tmp_path / "custom-planner.yaml"
    custom.write_text("planner:\n  mode: remote_llm\n")
    _write_argv_echo_agent(home)
    _clear_planner_env(monkeypatch)
    monkeypatch.setenv("VIGIL_FLAMINGO_CONFIG", str(custom))
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t7",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={"task": "research apples"},
    )

    output = await agent(task)

    argv = output["facts"]["argv"]
    assert argv[argv.index("--config") + 1] == str(custom)


@pytest.mark.asyncio
async def test_flamingo_adapter_shows_the_window_by_default_and_honors_headless_env(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    _write_argv_echo_agent(home)
    monkeypatch.delenv("VIGIL_FLAMINGO_CONFIG", raising=False)
    monkeypatch.delenv("VIGIL_FLAMINGO_HEADLESS", raising=False)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t8",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={"task": "research apples"},
    )

    output = await agent(task)
    argv = output["facts"]["argv"]
    assert "--headed" in argv
    assert "--headless" not in argv

    for value in ("1", "true", "yes", "on"):
        monkeypatch.setenv("VIGIL_FLAMINGO_HEADLESS", value)
        argv = (await agent(task))["facts"]["argv"]
        assert "--headless" in argv
        assert "--headed" not in argv

    monkeypatch.setenv("VIGIL_FLAMINGO_HEADLESS", "0")
    argv = (await agent(task))["facts"]["argv"]
    assert "--headed" in argv
    assert "--headless" not in argv


@pytest.mark.asyncio
async def test_flamingo_observe_passes_the_visibility_flag(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    _write_argv_echo_agent(home)
    _clear_planner_env(monkeypatch)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t9",
        domain="flamingo",
        task_type="observe",
        actor=actor(),
        input={"url": "https://example.com"},
    )

    output = await agent(task)
    argv = output["observation"]["facts"]["argv"]
    assert "--headed" in argv
    assert "--headless" not in argv

    monkeypatch.setenv("VIGIL_FLAMINGO_HEADLESS", "1")
    output = await agent(task)
    argv = output["observation"]["facts"]["argv"]
    assert "--headless" in argv
    assert "--headed" not in argv


@pytest.mark.asyncio
async def test_flamingo_delegation_accepts_start_url_through_the_service(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run_task(self: FlamingoBrowserAgent, task: SpecialistTask) -> dict:
        return {"agent": "flamingo", "status": "completed", "result": "Example Domain"}

    monkeypatch.setattr(FlamingoBrowserAgent, "run_task", fake_run_task)
    service = make_service(tmp_path)

    result = await service.run(
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        payload={
            "task": "extract the heading",
            "start_url": "https://ja.wikipedia.org/wiki/りんご",
        },
        evidence=[],
    )

    assert result.status == "needs_review"
    assert result.output["agent"] == "flamingo"


@pytest.mark.asyncio
async def test_flamingo_adapter_runs_the_cli_subprocess(tmp_path) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    _write_fake_agent(home, REPORT_JSON)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t1",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={
            "task": "extract the heading",
            "url": "https://example.com",
            "allow_domains": ["example.com"],
        },
    )

    output = await agent(task)

    assert output["agent"] == "flamingo"
    assert output["status"] == "completed"
    assert output["steps"] == 3
    assert output["facts"]["heading"] == "Example Domain"
    assert output["flamingo_task_id"] == "fl-task-1"
    assert "user_action_required" not in output


@pytest.mark.asyncio
async def test_flamingo_adapter_flags_unanswered_human_questions_as_user_actions(
    tmp_path,
) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    report = json.dumps(
        {
            "task_id": "fl-task-2",
            "status": "failed",
            "steps": 4,
            "duration_seconds": 2.0,
            "error": None,
            "result": "Sign-in required to continue.",
            "facts": {},
            "human_questions": ["Please sign in with your account and reply 'done'."],
        }
    )
    _write_fake_agent(home, report)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t4",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={"task": "read my account dashboard", "url": "https://example.com"},
    )

    output = await agent(task)

    assert output["user_action_required"] is True
    assert any("sign in" in item for item in output["user_action_instructions"])
    assert any("Only you can perform this step" in item for item in output["user_action_instructions"])


@pytest.mark.asyncio
async def test_flamingo_receipt_relay_contract_mentions_user_actions() -> None:
    from vigil.specialists.orchestrator import orchestrator_instructions

    prompt = orchestrator_instructions()

    assert "user_action_required" in prompt
    assert "relay user_action_instructions to the user verbatim" in prompt


@pytest.mark.asyncio
async def test_flamingo_adapter_surfaces_cli_failures(tmp_path) -> None:
    home = tmp_path / "browser-agent"
    home.mkdir()
    _write_fake_agent(home, "", exit_code=2)
    agent = FlamingoBrowserAgent(home=home, timeout_seconds=30)
    task = SpecialistTask(
        task_id="t2",
        domain="flamingo",
        task_type="observe",
        actor=actor(),
        input={"url": "https://example.com"},
    )

    with pytest.raises(FlamingoAgentError):
        await agent(task)


@pytest.mark.asyncio
async def test_flamingo_delegation_receipt_round_trips_through_the_router(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run_task(self: FlamingoBrowserAgent, task: SpecialistTask) -> dict:
        return {"agent": "flamingo", "status": "completed", "result": "Example Domain"}

    monkeypatch.setattr(FlamingoBrowserAgent, "run_task", fake_run_task)
    router = SpecialistDelegateRouter(make_service(tmp_path))

    receipt = await router.delegate(
        {
            "domain": "flamingo",
            "task_type": "run_task",
            "input": {"task": "extract the heading"},
            "evidence": [],
        }
    )
    payload = json.loads(receipt["output"])

    assert payload["domain"] == "flamingo"
    assert payload["review_required"] is True
    assert payload["result"]["agent"] == "flamingo"
    assert payload["warnings"]


def test_flamingo_prompt_contract_covers_browser_boundaries() -> None:
    task = SpecialistTask(
        task_id="t3",
        domain="flamingo",
        task_type="run_task",
        actor=actor(),
        input={"task": "extract the heading"},
    )
    prompt = build_prompt(task, {})

    assert "Flamingo structured-action API" in prompt
    assert '"agent": "flamingo"' in prompt
