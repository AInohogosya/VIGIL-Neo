from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from vigil.common.memorydb import MemoryStore
from vigil.common.schema import Act
from vigil.executor.audit import AuditConflictError, AuditTrail
from vigil.executor.executor import AutoGate, Executor


def run(coro):
    return asyncio.run(coro)


def test_audited_replace_writes_backup_hashes_and_events(demesne: Path):
    target = demesne / "scratch" / "note.txt"
    target.parent.mkdir(parents=True)
    target.write_text("before", encoding="utf-8")
    audit = AuditTrail(demesne)

    audit.replace_if_unchanged(target, b"before", b"after", operation="replacement")

    assert target.read_text(encoding="utf-8") == "after"
    backups = list((demesne / "hearth" / "audit" / "backups").glob("note.txt.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "before"
    events = [json.loads(line) for line in (demesne / "hearth" / "audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event["event"] for event in events] == ["file_edit_started", "file_edit_completed"]
    assert events[-1]["target"] == str(target.resolve())
    assert "before_sha256" in events[-1]
    assert "after_sha256" in events[-1]


def test_conflicting_external_write_is_preserved_and_audited(demesne: Path):
    target = demesne / "scratch" / "conflict.txt"
    target.parent.mkdir(parents=True)
    target.write_text("first", encoding="utf-8")
    audit = AuditTrail(demesne)
    expected = target.read_bytes()
    target.write_text("external", encoding="utf-8")

    with pytest.raises(AuditConflictError):
        audit.replace_if_unchanged(target, expected, b"vigil", operation="replacement")

    assert target.read_text(encoding="utf-8") == "external"
    events = [json.loads(line) for line in (demesne / "hearth" / "audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[-1]["event"] == "file_edit_conflict"


def test_executor_records_every_act_start_and_finish(demesne: Path):
    memory = MemoryStore(demesne / "memory" / "memory.db")
    target = demesne / "scratch" / "notes.txt"
    target.parent.mkdir(parents=True)
    target.write_text("auditable", encoding="utf-8")
    executor = Executor(workspace=demesne, memory=memory, gate=AutoGate())

    receipt = run(executor.execute(Act(type="read", reason="check notes", params={"path": str(target)})))

    assert receipt.ok
    events = [json.loads(line) for line in (demesne / "hearth" / "audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event["event"] for event in events] == ["act_started", "act_completed"]
    assert events[0]["receipt_id"] == receipt.receipt_id
    assert events[1]["exit_code"] == 0


def test_executor_edit_creates_file_audit_and_backup(demesne: Path):
    memory = MemoryStore(demesne / "memory" / "memory.db")
    target = demesne / "scratch" / "editable.txt"
    target.parent.mkdir(parents=True)
    target.write_text("old", encoding="utf-8")
    executor = Executor(workspace=demesne, memory=memory, gate=AutoGate())

    receipt = run(
        executor.execute(
            Act(
                type="edit",
                reason="update editable note",
                params={"path": str(target), "patch": {"old": "old", "new": "new"}},
            )
        )
    )

    assert receipt.ok
    assert target.read_text(encoding="utf-8") == "new"
    events = [json.loads(line) for line in (demesne / "hearth" / "audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [event["event"] for event in events] == ["act_started", "file_edit_started", "file_edit_completed", "act_completed"]
    assert len(list((demesne / "hearth" / "audit" / "backups").glob("editable.txt.*.bak"))) == 1


def _concurrent_replace(workspace: str, target: str, replacement: bytes, ready, start, result):
    audit = AuditTrail(Path(workspace))
    before = Path(target).read_bytes()
    ready.set()
    start.wait(5)
    try:
        audit.replace_if_unchanged(Path(target), before, replacement, operation="concurrent_replacement")
        result.put("completed")
    except AuditConflictError:
        result.put("conflict")


def test_two_vigil_processes_serialize_a_shared_target(demesne: Path):
    import multiprocessing

    target = demesne / "scratch" / "shared.txt"
    target.parent.mkdir(parents=True)
    target.write_text("initial", encoding="utf-8")
    context = multiprocessing.get_context("fork")
    ready_a, ready_b, start, result = context.Event(), context.Event(), context.Event(), context.Queue()
    first = context.Process(target=_concurrent_replace, args=(str(demesne), str(target), b"first", ready_a, start, result))
    second = context.Process(target=_concurrent_replace, args=(str(demesne), str(target), b"second", ready_b, start, result))
    first.start()
    second.start()
    assert ready_a.wait(5)
    assert ready_b.wait(5)
    start.set()
    first.join(10)
    second.join(10)
    assert first.exitcode == 0
    assert second.exitcode == 0
    outcomes = sorted([result.get(timeout=2), result.get(timeout=2)])
    assert outcomes == ["completed", "conflict"]
    assert target.read_text(encoding="utf-8") in {"first", "second"}
    events = [json.loads(line)["event"] for line in (demesne / "hearth" / "audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "file_edit_completed" in events
    assert "file_edit_conflict" in events
