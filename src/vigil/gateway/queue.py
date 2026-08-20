"""Delivery queues (Section 20): Redis Streams when available, else a visible,
explicitly-limited degraded queue mode. High-write queues never depend on
SQLite alone. DLQ for poison items."""

from __future__ import annotations

import asyncio
import contextlib
import time
from abc import ABC, abstractmethod
from typing import Any

from vigil.common.log import get_logger
from vigil.common.naming import new_id

log = get_logger("queue")


class DeliveryQueue(ABC):
    name: str = "queue"

    @abstractmethod
    async def enqueue(self, item: dict[str, Any]) -> str: ...

    @abstractmethod
    async def dequeue(self) -> dict[str, Any] | None: ...

    @abstractmethod
    async def deadletter(self, item: dict[str, Any], reason: str) -> None: ...

    @abstractmethod
    async def pending(self) -> int: ...


class RedisStreamsQueue(DeliveryQueue):
    """Redis Streams-backed queue: streams + consumer groups, with DLQ."""

    name = "redis_streams"

    def __init__(
        self,
        redis: Any,
        stream: str = "vigil:delivery",
        group: str = "vigil",
        dlq: str = "vigil:dlq",
    ) -> None:
        self.redis = redis
        self.stream = stream
        self.group = group
        self.dlq = dlq

    async def start(self) -> None:
        try:
            await self.redis.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:  # noqa: BLE001 - group may already exist
            if "BUSYGROUP" not in str(exc):
                log.warning("stream group setup issue: %s", exc)

    async def enqueue(self, item: dict[str, Any]) -> str:
        item = dict(item)
        item.setdefault("item_id", new_id("q"))
        item.setdefault("enqueued_at", time.time())
        await self.redis.xadd(self.stream, item)
        return item["item_id"]

    async def dequeue(self) -> dict[str, Any] | None:
        try:
            entries = await self.redis.xreadgroup(
                self.group, "worker", {self.stream: ">"}, count=1, block=1
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("xreadgroup failed: %s", exc)
            return None
        if not entries:
            return None
        for _stream_name, messages in entries:
            for msg_id, fields in messages:
                item = {k: v for k, v in fields.items()}
                item["_stream_id"] = msg_id
                return item
        return None

    async def deadletter(self, item: dict[str, Any], reason: str) -> None:
        item["deadletter_reason"] = reason
        await self.redis.xadd(self.dlq, item)
        sid = item.get("_stream_id")
        if sid:
            with contextlib.suppress(Exception):  # noqa: BLE001 - ACK is best-effort
                await self.redis.xack(self.stream, self.group, sid)

    async def ack(self, item: dict[str, Any]) -> None:
        sid = item.get("_stream_id")
        if sid:
            await self.redis.xack(self.stream, self.group, sid)

    async def pending(self) -> int:
        try:
            info = await self.redis.xlen(self.stream)
            return int(info or 0)
        except Exception:  # noqa: BLE001
            return 0


class MemoryQueue(DeliveryQueue):
    """Degraded queue mode used when Redis is unavailable. Explicitly limited
    durability: in-memory only, with a visible warning on construction. Never
    silently drops items — DLQ is in-memory and swept to a file at shutdown."""

    name = "memory_degraded"

    def __init__(self, sweep_path: str | None = None) -> None:
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._dlq: list[dict[str, Any]] = []
        self._sweep = sweep_path
        log.warning(
            "REDIS UNAVAILABLE — using degraded in-memory delivery queue. "
            "Durability is limited to this process; configure Redis for production."
        )

    async def enqueue(self, item: dict[str, Any]) -> str:
        item = dict(item)
        item.setdefault("item_id", new_id("q"))
        item.setdefault("enqueued_at", time.time())
        self._queue.put_nowait(item)
        return item["item_id"]

    async def dequeue(self) -> dict[str, Any] | None:
        try:
            return self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

    async def deadletter(self, item: dict[str, Any], reason: str) -> None:
        item["deadletter_reason"] = reason
        self._dlq.append(item)
        if self._sweep:
            import json

            with open(self._sweep, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, default=str) + "\n")

    async def ack(self, item: dict[str, Any]) -> None:
        with contextlib.suppress(ValueError):
            self._queue.task_done()

    async def pending(self) -> int:
        return self._queue.qsize()


def build_queue(mode: str, *, redis: Any = None, sweep_path: str | None = None) -> DeliveryQueue:
    """``mode``: auto | redis | memory."""
    if mode == "redis" or (mode == "auto" and redis is not None):
        try:
            return RedisStreamsQueue(redis)
        except Exception as exc:  # noqa: BLE001
            log.warning("redis unavailable (%s); degrading", exc)
    return MemoryQueue(sweep_path=sweep_path)
