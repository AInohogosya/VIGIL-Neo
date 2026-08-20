from __future__ import annotations

from datetime import UTC, datetime, timedelta

from vigil.deliberation.service import DeliberationScheduler, DeliberationSession, DeliberationStore
from vigil.sensorium.sensorium import Sensorium


def make_session(*, session_id: str = "delib_test", next_run_at: str | None = None) -> DeliberationSession:
    now = datetime.now(UTC).isoformat()
    return DeliberationSession(
        id=session_id,
        owner_id="local-owner",
        title="AIの未来",
        topic="AIの未来について、仮説と反証を継続的に検討する。",
        context_key="cli:local:session_default",
        cadence_seconds=60,
        min_update_interval_seconds=600,
        next_run_at=next_run_at or now,
        created_at=now,
        updated_at=now,
    )


def test_due_session_is_injected_once_and_rescheduled(memory):
    store = DeliberationStore(memory.db)
    session = store.create(make_session())
    sensorium = Sensorium()
    scheduler = DeliberationScheduler(store=store, sensorium=sensorium)

    assert scheduler.run_once() == [session.id]
    event = sensorium.queue.get_nowait()
    assert event.source == "deliberation"
    assert event.context_key == session.context_key
    assert event.payload["deliberation_session_id"] == session.id
    assert "internal reasoning" in event.payload["text"]

    rescheduled = store.session(session.id)
    assert rescheduled is not None
    assert rescheduled.last_reviewed_at is not None
    assert datetime.fromisoformat(rescheduled.next_run_at) > datetime.fromisoformat(rescheduled.last_reviewed_at)
    assert scheduler.run_once() == []


def test_notifications_are_rate_limited_and_preserve_user_visible_history(memory):
    store = DeliberationStore(memory.db)
    session = store.create(make_session())

    assert store.may_notify(session.id)
    update = store.record_update(session.id, "仮説更新: 導入能力が差を広げる可能性。")
    assert update.session_id == session.id
    assert not store.may_notify(session.id)
    assert [item.text for item in store.updates(session.id)] == [update.text]

    future = (datetime.now(UTC) + timedelta(seconds=601)).isoformat()
    assert store.may_notify(session.id, at=future)


def test_paused_or_cancelled_session_is_never_scheduled(memory):
    store = DeliberationStore(memory.db)
    session = store.create(make_session())
    sensorium = Sensorium()
    scheduler = DeliberationScheduler(store=store, sensorium=sensorium)

    assert store.set_status(session.id, "paused").status == "paused"
    assert scheduler.run_once() == []
    assert sensorium.pending_count() == 0

    assert store.set_status(session.id, "cancelled").status == "cancelled"
    assert not store.may_notify(session.id)


def test_core_deliberation_focus_records_only_the_user_visible_report(demesne):
    import asyncio
    import json

    from vigil.common.loom import Creed, Loom
    from vigil.common.memorydb import MemoryStore
    from vigil.core.bazaar import Bazaar
    from vigil.core.core import VigilCore
    from vigil.core.cortex import Cortex
    from vigil.core.metronome import Metronome
    from vigil.core.vitals import Vitals
    from vigil.executor.executor import AutoGate, Executor

    memory = MemoryStore(demesne / "memory" / "memory.db")
    store = DeliberationStore(memory.db)
    session = store.create(make_session(session_id="delib_core"))
    sensorium = Sensorium()

    async def llm(_prompt: str, _purpose: str) -> str:
        return json.dumps(
            {
                "thought": "private model reasoning is not delivered",
                "reasoning": "grounded in the prior report",
                "acts": [
                    {
                        "type": "speak",
                        "reason": "a material hypothesis update exists",
                        "params": {"text": "仮説更新: 導入能力が格差を広げる可能性。"},
                    }
                ],
            }
        )

    core = VigilCore(
        demesne_root=demesne,
        memory=memory,
        sensorium=sensorium,
        loom=Loom(demesne),
        creed=Creed(demesne),
        metronome=Metronome(interval_min=0.0, interval_max=0.0),
        vitals=Vitals(),
        bazaar=Bazaar(),
        cortex=Cortex(llm=llm),
        executor=Executor(workspace=demesne, memory=memory, gate=AutoGate()),
        deliberation_store=store,
    )
    event = sensorium.normalize(
        source="deliberation",
        channel="internal",
        context_key=session.context_key,
        payload={
            "deliberation_session_id": session.id,
            "title": session.title,
            "text": "Review the topic and report only a material update.",
        },
    )
    sensorium.emit(event)

    asyncio.run(core.run(ticks=1))

    updates = store.updates(session.id)
    assert [update.text for update in updates] == ["仮説更新: 導入能力が格差を広げる可能性。"]
    assert "private model reasoning" not in updates[0].text


def test_cancelled_session_cannot_be_resumed(memory):
    import pytest

    from vigil.deliberation.service import DeliberationValidationError

    store = DeliberationStore(memory.db)
    session = store.create(make_session())
    assert store.set_status(session.id, "cancelled").status == "cancelled"
    with pytest.raises(DeliberationValidationError, match="cannot be resumed"):
        store.set_status(session.id, "active")
