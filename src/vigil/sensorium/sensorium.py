"""The Sensorium: inbound event collection and normalization (Section 5.2)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import weakref
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.contextkey import parse as parse_context_key
from vigil.common.errors import ContextKeyError
from vigil.common.log import get_logger
from vigil.common.metrics import gateway_inbound_total
from vigil.common.naming import new_id
from vigil.common.redact import redact
from vigil.common.schema import SensorEvent

log = get_logger("sensorium")

SOURCE_CHANNELS = (
    "cli",
    "cui",
    "web",
    "telegram",
    "discord",
    "whatsapp",
    "wechat",
    "filesystem",
    "deed_result",
    "savant_distillate",
    "system_clock",
    "test_execution",
    "approval",
    "operator",
    "undercurrent",
    "deliberation",
)

USER_CHANNELS = frozenset(
    {"cli", "cui", "web", "telegram", "discord", "whatsapp", "wechat"}
)

USER_EVENT_SOURCES = USER_CHANNELS

OnUserEvent = Callable[[SensorEvent], Awaitable[None]] | None


class Sensorium:
    """Normalize every inbound stream into SensorEvent records.

    Events are deduplicated by ``dedup_key`` in a small LRU; groups are
    isolated per context key, which is validated on ingest."""

    def __init__(
        self,
        clock: Clock | None = None,
        dedup_capacity: int = 4096,
        on_user_event: OnUserEvent = None,
    ) -> None:
        self.clock = clock or DEFAULT_CLOCK
        self._dedup: OrderedDict[str, None] = OrderedDict()
        self._cap = dedup_capacity
        self.queue: asyncio.Queue[SensorEvent] = asyncio.Queue(maxsize=4096)
        self._subscribers: set[asyncio.Queue[SensorEvent]] = set()
        self.on_user_event = on_user_event
        self._owner_loop: asyncio.AbstractEventLoop | None = None
        self._background_tasks: weakref.WeakSet[asyncio.Task] = weakref.WeakSet()

    def normalize(
        self,
        *,
        source: str,
        channel: str,
        context_key: str,
        salience: float = 0.5,
        payload: dict[str, Any] | None = None,
        dedup_key: str = "",
        timestamp: str | None = None,
    ) -> SensorEvent:
        if source not in SOURCE_CHANNELS:
            raise ValueError(f"unknown sensor source {source!r}")
        parse_context_key(context_key)
        if context_key not in ("cli:local:session_default",) and not _is_valid_context(context_key):
            raise ContextKeyError(f"context key {context_key!r} failed validation")
        event = SensorEvent(
            event_id=new_id("evt"),
            source=source,
            channel=channel,
            context_key=context_key,
            timestamp=timestamp or self.clock.iso(),
            salience=max(0.0, min(1.0, salience)),
            payload=redact_payload(payload or {}),
            dedup_key=dedup_key,
        )
        return event

    def _not_duplicate(self, event: SensorEvent) -> bool:
        if not event.dedup_key:
            return True
        key = hashlib.sha256(event.dedup_key.encode()).hexdigest()
        if key in self._dedup:
            return False
        self._dedup[key] = None
        while len(self._dedup) > self._cap:
            self._dedup.popitem(last=False)
        return True

    def emit(self, event: SensorEvent) -> bool:
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None
        if self._owner_loop is None and current_loop is not None:
            self._owner_loop = current_loop
        if self._owner_loop is not None and current_loop is not self._owner_loop:
            if self._owner_loop.is_closed():
                return False
            self._owner_loop.call_soon_threadsafe(self._emit_now, event)
            return True
        return self._emit_now(event)

    def _emit_now(self, event: SensorEvent) -> bool:
        """Push into the system queue. Returns True when accepted."""
        if not self._not_duplicate(event):
            log.debug("dropped duplicate event %s", event.dedup_key)
            return False
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            log.warning("sensorium queue full; dropping event %s", event.event_id)
            return False
        gateway_inbound_total.inc()
        if self.on_user_event is not None and event.source in USER_CHANNELS:
            with contextlib.suppress(RuntimeError):
                task = asyncio.create_task(self._safe_user_event(event))
                self._background_tasks.add(task)
                task.add_done_callback(self._discard_task)
        return True

    def _discard_task(self, task: asyncio.Task) -> None:
        self._background_tasks.discard(task)
        with contextlib.suppress(asyncio.CancelledError):
            task.exception()

    async def wait_for_background_tasks(self) -> None:
        """Await in-flight user-event handlers during shutdown."""
        tasks = [task for task in list(self._background_tasks) if not task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _safe_user_event(self, event: SensorEvent) -> None:
        try:
            await self.on_user_event(event)  # type: ignore[misc]
        except Exception:  # noqa: BLE001
            log.exception("on_user_event handler failed")

    def subscribe(self, queue: asyncio.Queue[SensorEvent]) -> None:
        self._subscribers.add(queue)

    def unsubscribe(self, queue: asyncio.Queue[SensorEvent]) -> None:
        self._subscribers.discard(queue)

    async def fanout(self) -> None:
        """Deliver queued events to subscribers."""
        while True:
            event = await self.queue.get()
            for queue in list(self._subscribers):
                queue.put_nowait(event)
            self.queue.task_done()

    async def drain_once(self, limit: int = 256) -> list[SensorEvent]:
        events: list[SensorEvent] = []
        while not self.queue.empty() and len(events) < limit:
            events.append(self.queue.get_nowait())
            self.queue.task_done()
        return events

    def pending_count(self) -> int:
        return self.queue.qsize()


def _is_valid_context(key: str) -> bool:
    return True  # parse() already validated; kept for explicitness


def redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: redact(str(v)) if isinstance(v, str) else v for k, v in payload.items()}
