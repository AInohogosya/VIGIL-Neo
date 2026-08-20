"""The undercurrent (Section 8): cheap subconscious ideation producing urges only.

The undercurrent NEVER executes acts or sends messages. It emits urges into the
sensorium; the core's bazaar decides whether an urge earns focus.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.log import get_logger
from vigil.common.memorydb import MemoryStore
from vigil.common.metrics import undercurrent_urges_total
from vigil.common.naming import new_id
from vigil.sensorium.sensorium import Sensorium

log = get_logger("undercurrent")

OPERATIONS = ("random_walk", "anomaly", "grudge", "bisociation")


class Undercurrent:
    def __init__(
        self,
        *,
        memory: MemoryStore,
        sensorium: Sensorium,
        loom: Any = None,
        grudge_registry: Any = None,
        clock: Clock | None = None,
        interval_seconds: float = 120.0,
    ) -> None:
        self.memory = memory
        self.sensorium = sensorium
        self.loom = loom
        self.grudge_registry = grudge_registry
        self.clock = clock or DEFAULT_CLOCK
        self.interval = interval_seconds

    async def run(self, stop_when: Any | None = None) -> None:
        """Loop: emit one urge per operation per cycle."""
        while True:
            if stop_when is not None and stop_when():
                return
            for op in OPERATIONS:
                urge = await self.tick(op)
                if urge is not None:
                    self._emit(urge)
            await asyncio.sleep(self.interval)

    async def tick(self, source_op: str) -> dict[str, Any] | None:
        """Produce a single urge (or None). Cheap; no LLM required."""
        if source_op == "random_walk":
            return await self._probe_random_walk()
        if source_op == "anomaly":
            return await self._probe_anomaly()
        if source_op == "grudge":
            return await self._probe_grudge_accrual()
        if source_op == "bisociation":
            return await self._probe_bisociation()
        raise ValueError(f"unknown undercurrent operation {source_op!r}")

    def _emit(self, urge: dict[str, Any]) -> None:
        event = self.sensorium.normalize(
            source="undercurrent",
            channel=["cli", "local", "session_default"][0],
            context_key="cli:local:session_default",
            salience=float(urge["salience"]),
            payload=urge,
            dedup_key=f"urge:{urge['urge_id']}",
        )
        self.sensorium.emit(event)
        undercurrent_urges_total.inc()

    # --- operations ---------------------------------------------------------------
    async def _probe_random_walk(self) -> dict[str, Any] | None:
        walk = self.memory.random_walk(hops=5)
        if len(walk) < 2:
            return None
        names = " → ".join(n["name"] for n in walk[:4])
        return {
            "urge_id": new_id("urge"),
            "source_op": "random_walk",
            "title": f"Revisit the trail: {names}",
            "salience": round(0.35 + 0.1 * len(walk), 2),
            "payload": {"path": [n["id"] for n in walk], "reason": "near-remembered link"},
        }

    async def _probe_anomaly(self) -> dict[str, Any] | None:
        """Detect repeated failure patterns in the loom window (test latency
        shifts, flakiness, stale TODOs)."""
        if self.loom is None:
            return None
        window = self.loom.window(200)
        failures = [
            e
            for e in window
            if "fail" in str(e.get("content", "")).lower() or e.get("kind") == "murmur"
        ]
        if not failures:
            return None
        topics = {str(e.get("content", ""))[:80] for e in failures}
        return {
            "urge_id": new_id("urge"),
            "source_op": "anomaly",
            "title": f"Anomaly: {len(failures)} failures echo in the loom window",
            "salience": round(0.5 + 0.3 * min(1.0, len(failures) / 10), 2),
            "payload": {
                "count": len(failures),
                "echoes": list(topics)[:5],
                "reason": "repeated failure pattern",
            },
        }

    async def _probe_grudge_accrual(self) -> dict[str, Any] | None:
        """Unresolved grudges quietly gain salience (grudge interest accrual)."""
        if self.grudge_registry is None:
            return None
        open_grudges = self.grudge_registry.open_grudges()
        if not open_grudges:
            return None
        oldest = max(open_grudges, key=lambda g: g.get("age_days", 0))
        salience = round(min(0.90, 0.3 + 0.08 * float(oldest.get("age_days", 0))), 2)
        return {
            "urge_id": new_id("urge"),
            "source_op": "grudge",
            "title": f"Grudge aging: {oldest.get('title', 'open grudge')}",
            "salience": salience,
            "payload": {"grudge_id": oldest.get("grudge_id"), "reason": "interest accrual"},
        }

    async def _probe_bisociation(self) -> dict[str, Any] | None:
        nodes = self.memory.search_nodes("", limit=200)
        if len(nodes) < 2:
            return None
        a, b = random.sample(nodes, 2)
        return {
            "urge_id": new_id("urge"),
            "source_op": "bisociation",
            "title": f"Bisociation: {a['name']} × {b['name']}",
            "salience": round(0.4 + 0.3 * random.random(), 2),
            "payload": {"a": a["id"], "b": b["id"], "reason": "distant concepts paired"},
        }
