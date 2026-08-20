from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from vigil.common.config import Config
from vigil.common.memorydb import MemoryStore
from vigil.web.runtime import WebRuntime


class FakeRegistry:
    async def complete(self, purpose: str, _: str) -> str:
        assert purpose == "specialists"
        return json.dumps(
            {
                "facts": [],
                "assumptions": [],
                "unknowns": ["none"],
                "recommended_actions": ["review"],
                "proposal": {"pricing_draft": {"total": -1}},
            }
        )


def test_web_runtime_runs_specialist_with_bound_registry(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    memory = MemoryStore(tmp_path / "memory" / "memory.db")
    core_runtime = SimpleNamespace(registry=FakeRegistry(), memory=memory, core=SimpleNamespace())
    runtime = WebRuntime(cfg)
    runtime._runtime = core_runtime
    runtime._core = core_runtime.core
    runtime._configure_specialists()

    result = runtime.specialist_task(
        {
            "domain": "sales",
            "task_type": "proposal_draft",
            "actor": {"actor_id": "seller", "tenant_id": "local", "roles": ["sales_rep"]},
            "input": {"unit_price": 75000, "quantity": 2, "approved_discount_percent": 10},
            "evidence": [],
        }
    )

    assert result["review_required"] is True
    assert result["output"]["proposal"]["pricing_draft"]["total"] == 135000
    snapshot = runtime.specialist_snapshot({"actor_id": "seller", "tenant_id": "local", "roles": ["sales_rep"]})
    assert snapshot["tasks"][0]["task_id"] == result["task_id"]
    specialist_events = [event for event in runtime.hub.snapshot()["history"] if event["type"] == "specialist"]
    assert [event["audit"]["event_type"] for event in specialist_events] == ["task.started", "task.completed"]
    assert all(event["audit"]["task_id"] == result["task_id"] for event in specialist_events)


def test_specialist_routes_and_assets_are_registered() -> None:
    server_source = ("src/vigil/web/server.py")
    index_source = ("src/vigil/web/static/index.html")
    with open(server_source, encoding="utf-8") as handle:
        server = handle.read()
    with open(index_source, encoding="utf-8") as handle:
        index = handle.read()
    assert 'path == "/api/specialists"' in server
    assert 'path == "/api/specialists/tasks"' in server
    assert 'path == "/api/specialists/approvals"' in server
    assert "/specialists.css" in index
    assert "/specialists.js" in index
    app = Path("src/vigil/web/static/app.js").read_text(encoding="utf-8")
    assert 'case "specialist"' in app
    assert 'fetch("/api/specialists")' in app


def test_web_chat_answers_specialist_inventory_without_cortex(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)
    runtime = WebRuntime(cfg)
    runtime._core = object()

    result = runtime.chat(
        "How many specialist subagents are available?",
        message_id="specialist-inventory",
    )

    assert result == {
        "ok": True,
        "deterministic": True,
        "source": "runtime_registry",
    }
    messages = runtime.pending_lines()
    assert [message["kind"] for message in messages[-2:]] == ["user", "vigil"]
    assert "5 registered specialist domains" in messages[-1]["text"]
    assert "medical (requires authenticated clinician role" in messages[-1]["text"]
    assert "Seven" not in messages[-1]["text"]


def test_web_runtime_exposes_runtime_specialist_catalog(tmp_path) -> None:
    cfg = Config()
    cfg.data["demesne_root"] = str(tmp_path)

    catalog = WebRuntime(cfg).specialist_inventory()

    assert catalog["count"] == 5
    assert [item["id"] for item in catalog["specialists"]] == [
        "sales",
        "cybersecurity",
        "research",
        "medical",
        "coding",
    ]


def test_specialists_console_requires_an_explicit_host() -> None:
    source_path = "src/vigil/web/static/specialists.js"
    with open(source_path, encoding="utf-8") as handle:
        source = handle.read()

    assert 'qs("[data-specialists-host]")' in source
    assert 'qs("main")' not in source


def test_web_specialist_surface_cannot_self_assign_authority() -> None:
    server = Path("src/vigil/web/server.py").read_text(encoding="utf-8")
    script = Path("src/vigil/web/static/specialists.js").read_text(encoding="utf-8")
    assert 'body = {**body, "actor": self._dashboard_actor()}' in server
    assert '"physician"' not in server.split("DASHBOARD_ROLES", 1)[1].split("DASHBOARD_AUTH_PATHS", 1)[0]
    assert "function actor()" not in script
    assert "actor: actor()" not in script
    assert "specialistRoles" not in script


def test_specialist_recovery_and_lan_proxy_are_bounded() -> None:
    service = Path("src/vigil/specialists/service.py").read_text(encoding="utf-8")
    proxy = Path("scripts/vigil_lan_proxy.py").read_text(encoding="utf-8")
    telegram = Path("src/vigil/gateway/telegram_bot.py").read_text(encoding="utf-8")
    assert "SPECIALIST_GENERATION_TIMEOUT_SECONDS = 75.0" in service
    assert "--tls-cert" in proxy and "--tls-key" in proxy
    assert "BoundedSemaphore" in proxy and "settimeout(idle_timeout)" in proxy
    assert "type(exc).__name__" in telegram and "consecutive=%d" in telegram
