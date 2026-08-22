"""Sandbox work-area permission settings.

Covers the operator-facing work-area screen end to end: validation of
dangerous paths, mandatory confirmation, JSON persistence across restarts,
sandbox/executor enforcement, the PolicyHold reflection, and the dashboard
API.  The acceptance test changes a registered work area and verifies that a
real file is created on disk through the governed execution path.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest

from vigil.agent.orchestrator import GoalOrchestrator
from vigil.agent.store import GovernanceStore
from vigil.common.memorydb import MemoryStore
from vigil.common.schema import Act
from vigil.executor.executor import AutoGate, Executor
from vigil.executor.workareas import (
    WorkAreaConfirmationError,
    WorkAreaError,
    WorkAreaManager,
    validate_work_area,
)
from vigil.web.runtime import WebRuntime
from vigil.web.server import DashboardServer


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def primary(demesne: Path) -> Path:
    workspace = demesne / "primary"
    workspace.mkdir()
    return workspace


@pytest.fixture
def tmp_areas_allowed(monkeypatch, tmp_path: Path):
    """Keep the production system-tree refusals except the ones containing
    pytest's tmp directory (macOS resolves tmp_path under /private/var)."""
    from vigil.executor import workareas as wa

    inside = lambda root: tmp_path == root or tmp_path.is_relative_to(root)  # noqa: E731
    monkeypatch.setattr(wa, "DANGEROUS_TREES", tuple(root for root in wa.DANGEROUS_TREES if not inside(root)))
    monkeypatch.setattr(wa, "DANGEROUS_EXACT", tuple(root for root in wa.DANGEROUS_EXACT if not inside(root)))


@pytest.fixture
def manager(demesne: Path, memory: MemoryStore, primary: Path, tmp_areas_allowed) -> WorkAreaManager:
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    store = GovernanceStore(memory)
    return WorkAreaManager(
        demesne_root=demesne,
        executor=executor,
        store=store,
        primary_workspace=primary,
    )


# ------------------------------------------------------------- validation --

def test_dangerous_system_paths_are_refused():
    for raw in ("/", "/System", "/Library/Caches", "/private/etc", "/etc", "/usr/local",
                "/tmp/scratch", "/var/log", str(Path.home()), str(Path.home() / ".ssh")):
        with pytest.raises(WorkAreaError):
            validate_work_area(raw)


def test_relative_paths_are_refused():
    with pytest.raises(WorkAreaError):
        validate_work_area("relative/path")


def test_valid_user_directory_is_accepted(tmp_path, tmp_areas_allowed):
    resolved = validate_work_area(tmp_path / "projects" / "demo")
    assert resolved == (tmp_path / "projects" / "demo").resolve()


# ------------------------------------------------------------ confirmation --

def test_every_mutation_requires_explicit_confirmation(manager, tmp_path):
    area = tmp_path / "area-confirm"
    with pytest.raises(WorkAreaConfirmationError):
        manager.add(area, "rw", confirm=False)
    manager.add(area, "rw", confirm=True)
    with pytest.raises(WorkAreaConfirmationError):
        manager.set_mode(area, "ro", confirm=False)
    with pytest.raises(WorkAreaConfirmationError):
        manager.remove(area, confirm=False)
    assert manager._areas == {str(area.resolve()): "rw"}


# ------------------------------------------------------------- persistence --

def test_settings_persist_across_restart(demesne, tmp_path, tmp_areas_allowed):
    first = WorkAreaManager(demesne_root=demesne, primary_workspace=tmp_path / "p1")
    first.add(tmp_path / "persisted-area", "ro", confirm=True)

    second = WorkAreaManager(demesne_root=demesne, primary_workspace=tmp_path / "p1")
    modes = dict(second.area_modes())
    assert modes[str((tmp_path / "persisted-area").resolve())] == "ro"

    payload = json.loads((demesne / "hearth" / "work_areas.json").read_text(encoding="utf-8"))
    assert any(entry["path"] == str((tmp_path / "persisted-area").resolve()) for entry in payload["areas"])


def test_hand_edited_dangerous_entries_are_dropped_on_load(demesne, tmp_path, tmp_areas_allowed):
    path = demesne / "hearth" / "work_areas.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "areas": [
            {"path": "/System", "mode": "rw"},
            {"path": str(tmp_path / "legit"), "mode": "rw"},
        ]}),
        encoding="utf-8",
    )
    manager = WorkAreaManager(demesne_root=demesne)
    listed = [entry["path"] for entry in manager.areas()]
    assert str((tmp_path / "legit").resolve()) in listed
    assert "/System" not in listed


def test_overlapping_and_duplicate_areas_are_refused(manager, tmp_path):
    outer = tmp_path / "outer"
    manager.add(outer, "rw", confirm=True)
    with pytest.raises(WorkAreaError):
        manager.add(outer / "inner", "rw", confirm=True)
    with pytest.raises(WorkAreaError):
        manager.add(tmp_path, "rw", confirm=True)


def test_primary_area_cannot_be_removed(manager, primary):
    with pytest.raises(WorkAreaError, match="primary"):
        manager.remove(primary, confirm=True)


# ------------------------------------------------- sandbox / executor flow --

# Live provider slot so the GoalOrchestrator under test always reads the
# manager's *current* area modes, exactly like the assembled runtime does.
_WORK_AREA_MODES: dict[str, Any] = {"provider": None}


def _edit_act(path: Path, patch: str = "created by VIGIL") -> Act:
    return Act(type="edit", reason="create file in work area", params={"path": str(path), "patch": patch})


async def _governed_edit(memory: MemoryStore, executor: Executor, path: Path):
    orchestrator = GoalOrchestrator(
        store=GovernanceStore(memory),
        executor=executor,
        work_areas=_WORK_AREA_MODES["provider"],
    )
    goal = orchestrator.ensure_goal(
        correlation_key=f"focus:edit:{path}",
        title="Work area write",
        goal_text="Write inside an operator-managed work area.",
    )
    return await orchestrator.execute_act(
        goal_id=goal.id, act=_edit_act(path), requested_by="user", autonomous=False
    )


async def test_changing_work_area_allows_file_creation(demesne, memory, primary, tmp_path, tmp_areas_allowed):
    """Acceptance: registering a new work area lets the next tool run create a
    real file there; removing it holds subsequent writes again."""
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    store = GovernanceStore(memory)
    manager = WorkAreaManager(
        demesne_root=demesne, executor=executor, store=store, primary_workspace=primary
    )
    manager.ensure_primary()

    area_b = (tmp_path / "area-b").resolve()
    target = area_b / "generated" / "hello.txt"
    _WORK_AREA_MODES["provider"] = manager.area_modes

    # Before registration the write is held with the delegation hold.
    held = await _governed_edit(memory, executor, target)
    assert held.decision.value == "hold"
    assert "delegation.grant_required" in held.held_reason_codes
    assert not target.exists()

    # The operator confirms the new area; the next tool run must succeed.
    manager.add(area_b, "rw", confirm=True)
    outcome = await _governed_edit(memory, executor, target)
    assert outcome.decision.value == "allow"
    assert outcome.receipt.ok
    assert outcome.receipt.approved_by.startswith("governed-grant:workarea_")
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == "created by VIGIL"

    # Removing the area holds writes again.
    manager.remove(area_b, confirm=True)
    after = await _governed_edit(memory, executor, target)
    assert after.decision.value == "hold"
    assert "delegation.grant_required" in after.held_reason_codes


async def test_read_only_area_holds_writes_but_allows_reads(demesne, memory, primary, tmp_path, tmp_areas_allowed):
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    store = GovernanceStore(memory)
    manager = WorkAreaManager(
        demesne_root=demesne, executor=executor, store=store, primary_workspace=primary
    )
    area = (tmp_path / "readonly").resolve()
    area.mkdir(parents=True)
    (area / "note.txt").write_text("existing", encoding="utf-8")
    manager.add(area, "ro", confirm=True)
    _WORK_AREA_MODES["provider"] = manager.area_modes

    outcome = await _governed_edit(memory, executor, area / "new.txt")
    assert outcome.decision.value == "hold"
    assert "workarea.read_only" in outcome.held_reason_codes
    assert not (area / "new.txt").exists()

    receipt = await executor.execute(
        Act(type="read", reason="read existing note", params={"path": str(area / "note.txt")})
    )
    assert receipt.ok
    assert "existing" in receipt.output


async def test_direct_write_inside_read_only_area_is_refused(memory, primary, tmp_path, tmp_areas_allowed):
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    executor.set_work_areas([((tmp_path / "locked").resolve(), "ro")])
    locked = (tmp_path / "locked" / "f.txt").resolve()
    receipt = await executor.execute(
        Act(type="edit", reason="direct write", params={"path": str(locked), "patch": "x"})
    )
    assert not receipt.ok
    assert "read-only" in receipt.error
    assert not locked.exists()


async def test_shell_cwd_is_confined_to_registered_areas(memory, primary, tmp_path, tmp_areas_allowed):
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    outside = (tmp_path / "outside").resolve()
    outside.mkdir(parents=True)
    receipt = await executor.execute(
        Act(type="shell", reason="escape attempt", params={"command": "pwd", "cwd": str(outside)})
    )
    assert not receipt.ok
    assert "outside the workspace" in receipt.error

    executor.set_work_areas([(outside, "rw")])
    ok = await executor.execute(
        Act(type="shell", reason="work inside area", params={"command": "pwd", "cwd": str(outside)})
    )
    assert ok.ok


async def test_read_outside_all_areas_stays_denied(memory, primary, tmp_path, tmp_areas_allowed):
    executor = Executor(workspace=primary, memory=memory, gate=AutoGate())
    stranger = tmp_path / "stranger.txt"
    stranger.write_text("secret", encoding="utf-8")
    receipt = await executor.execute(
        Act(type="read", reason="peek", params={"path": str(stranger)})
    )
    assert not receipt.ok

    executor.set_work_areas([(tmp_path, "ro")])
    allowed = await executor.execute(
        Act(type="read", reason="peek again", params={"path": str(stranger)})
    )
    assert allowed.ok


def test_manager_sync_applies_areas_to_executor_and_grants(manager, tmp_path):
    area = (tmp_path / "sync-area").resolve()
    manager.add(area, "rw", confirm=True)
    modes = dict(manager.executor.sandbox._work_areas)
    assert modes[area] == "rw"
    prefix = f"workarea_{hashlib.sha256(str(area).encode()).hexdigest()[:16]}"
    grants = [g.id for g in manager.store.grants_for_owner(manager.owner_id) if g.id.startswith(prefix)]
    assert any(g.endswith("_edit") for g in grants)
    assert any(g.endswith("_shell") for g in grants)

    # Downgrade to read-only: this area's write grants are revoked.
    manager.set_mode(area, "ro", confirm=True)
    live = [
        g.id
        for g in manager.store.grants_for_owner(manager.owner_id)
        if g.id.startswith(prefix) and g.revoked_at is None
    ]
    assert live == []

    # Re-registration provisions fresh grants despite the revoked rows.
    manager.set_mode(area, "rw", confirm=True)
    live = [
        g.id
        for g in manager.store.grants_for_owner(manager.owner_id)
        if g.id.startswith(prefix) and g.revoked_at is None
    ]
    assert len(live) == 2


# ------------------------------------------------------------------ API -----

def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def work_area_server(demesne, tmp_areas_allowed):
    from vigil.common.config import Config

    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.path = None
    memory = MemoryStore(demesne / "memory" / "memory.db")
    executor = Executor(workspace=(demesne / "primary").resolve(), memory=memory, gate=AutoGate())

    class _Runtime:
        pass

    rt = WebRuntime(cfg)
    runtime_stub = _Runtime()
    runtime_stub.memory = memory
    runtime_stub.executor = executor
    rt._runtime = runtime_stub
    rt._core = None
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt, auth_token="")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/", rt
    server.shutdown()
    server.server_close()


def test_api_lists_primary_work_area(work_area_server, demesne):
    url, _rt = work_area_server
    r = httpx.get(url + "api/work-areas")
    assert r.status_code == 200
    data = r.json()
    paths = {entry["path"]: entry for entry in data["areas"]}
    primary = str((demesne / "primary").resolve())
    assert primary in paths
    assert paths[primary]["primary"] is True
    assert paths[primary]["mode"] == "rw"


def test_api_add_requires_confirmation(work_area_server, tmp_path):
    url, _rt = work_area_server
    r = httpx.post(url + "api/work-areas", json={"action": "add", "path": str(tmp_path / "no-confirm"), "mode": "rw"})
    assert r.status_code == 400
    assert r.json()["code"] == "confirmation_required"


def test_api_add_change_remove_round_trip(work_area_server, tmp_path, demesne):
    url, _rt = work_area_server
    area = str(tmp_path / "api-area")
    added = httpx.post(
        url + "api/work-areas",
        json={"action": "add", "path": area, "mode": "rw", "confirm": True},
    )
    assert added.status_code == 200
    assert any(entry["path"] == area and entry["mode"] == "rw" for entry in added.json()["work_areas"]["areas"])

    changed = httpx.post(
        url + "api/work-areas",
        json={"action": "mode", "path": area, "mode": "ro", "confirm": True},
    )
    assert changed.status_code == 200
    entry = next(e for e in changed.json()["work_areas"]["areas"] if e["path"] == area)
    assert entry["mode"] == "ro"

    removed = httpx.post(
        url + "api/work-areas",
        json={"action": "remove", "path": area, "confirm": True},
    )
    assert removed.status_code == 200
    assert all(e["path"] != area for e in removed.json()["work_areas"]["areas"])
    persisted = json.loads((demesne / "hearth" / "work_areas.json").read_text(encoding="utf-8"))
    assert all(entry["path"] != area for entry in persisted["areas"])


def test_api_rejects_dangerous_paths_and_unknown_actions(work_area_server):
    url, _rt = work_area_server
    dangerous = httpx.post(
        url + "api/work-areas",
        json={"action": "add", "path": "/System", "mode": "rw", "confirm": True},
    )
    assert dangerous.status_code == 400
    unknown = httpx.post(
        url + "api/work-areas",
        json={"action": "explode", "path": "/somewhere", "confirm": True},
    )
    assert unknown.status_code == 400


def test_api_change_reflects_in_live_executor(work_area_server, tmp_path):
    url, rt = work_area_server
    area = str(tmp_path / "live-area")
    httpx.post(url + "api/work-areas", json={"action": "add", "path": area, "mode": "rw", "confirm": True})
    modes = dict(rt._runtime.executor.sandbox._work_areas)
    assert modes.get(Path(area).resolve()) == "rw"
