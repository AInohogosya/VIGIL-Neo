"""The Gateway facade (Sections 5.6, 16): message transport hub."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from vigil.common.log import get_logger
from vigil.common.metrics import gateway_inbound_total
from vigil.gateway.adapters import Adapter
from vigil.gateway.adapters.whatsapp import WhatsAppAdapter
from vigil.gateway.identity import IdentityService
from vigil.gateway.router import DeliveryRouter
from vigil.gateway.threshold import Threshold

log = get_logger("gateway")


class Gateway:
    """Owns adapters, the surface queue, routing, identity, and Threshold."""

    def __init__(
        self,
        *,
        sensorium: Any,
        memory: Any,
        threshold: Threshold,
        router: DeliveryRouter | None = None,
        identity: IdentityService | None = None,
        queue: Any = None,
        adapters: dict[str, Adapter] | None = None,
    ) -> None:
        self.sensorium = sensorium
        self.memory = memory
        self.threshold = threshold
        self.router = router or DeliveryRouter()
        self.identity = identity or IdentityService(memory, notify=self.notify)
        self.queue = queue
        self.adapters = adapters or {}
        self._pending_approvals: list[dict[str, Any]] = []

    def register_adapter(self, adapter: Adapter) -> None:
        self.adapters[adapter.channel] = adapter

    async def receive(self, channel: str, raw: dict[str, Any]) -> dict[str, Any]:
        """Normalize inbound raw platform payload into a SensorEvent."""
        adapter = self.adapters.get(channel)
        if adapter is None:
            raise ValueError(f"no adapter for channel {channel!r}")
        if channel == "whatsapp" and isinstance(adapter, WhatsAppAdapter):
            adapter.remember_inbound(str(raw.get("from")))
        event = self.sensorium.normalize(
            source=channel,
            channel=channel,
            context_key=raw.get("context_key", ""),
            salience=float(raw.get("salience", 0.6)),
            payload=raw,
            dedup_key=raw.get("dedup_key", ""),
        )
        accepted = self.sensorium.emit(event)
        if not accepted:
            raise RuntimeError(f"inbound {channel} event was not accepted")
        gateway_inbound_total.inc()
        return {"accepted": True, "event_id": event.event_id}

    async def deliver(self, letter: Any) -> Any:
        """Threshold-gate a letter, then hand to the router for chunked delivery.

        Each chunk gets ``max_send_attempts`` tries with a short backoff —
        a transient adapter error is retried, never an instant failure.
        """
        self.threshold.evaluate(letter)
        channel = letter.context_key.split(":")[0]
        adapter = self.adapters.get(channel)
        if adapter is None:
            raise ValueError(f"no adapter for channel {channel!r} to deliver a letter")
        plan = self.router.plan(channel, letter.body)
        refs = []
        for index, chunk in enumerate(plan["chunks"]):
            ref = await self._send_chunk_with_retry(adapter, chunk, letter, index, len(plan["chunks"]), plan)
            refs.append(ref)
        self.router.mark_sent(plan["group_id"])
        self.memory.set_letter_status(letter.letter_id, "delivered")
        self.memory.db.execute(
            "UPDATE letters SET delivered_at = ? WHERE letter_id = ?",
            (self.threshold.now(), letter.letter_id),
        )
        return {"group_id": plan["group_id"], "parts": len(refs)}

    async def _send_chunk_with_retry(
        self,
        adapter: Any,
        chunk: str,
        letter: Any,
        index: int,
        total: int,
        plan: dict[str, Any],
        max_attempts: int = 10,
    ) -> Any:
        """Send one chunk, retrying transient adapter failures with backoff.

        Every failed attempt is counted in the letter's ``attempts`` column —
        the schema field that tracks delivery retries across the letter's life.
        """
        for attempt in range(1, max_attempts + 1):
            try:
                return await adapter.send_chunk(
                    chunk, context_key=letter.context_key, silent=plan["silent"], group=plan
                )
            except Exception as exc:  # noqa: BLE001 - retry, then let the caller decide
                with contextlib.suppress(Exception):
                    row = self.memory.letter_by_id(letter.letter_id)
                    self.memory.set_letter_status(
                        letter.letter_id, "draft", attempts=int((row or {}).get("attempts", 0)) + 1
                    )
                if attempt >= max_attempts:
                    raise
                log.warning(
                    "chunk %d/%d of %s failed on try %d/%d (%s); retrying",
                    index + 1,
                    total,
                    letter.letter_id,
                    attempt,
                    max_attempts,
                    type(exc).__name__,
                )
                await asyncio.sleep(0.5 * attempt)
        raise RuntimeError("unreachable: send loop exhausted")

    async def notify(self, channel: str, external_id: str, message: str) -> None:
        """Used by identity flows; sends only to verified local users."""
        adapter = self.adapters.get(channel)
        if adapter is None:
            raise ValueError(f"no adapter for channel {channel!r}")
        context_key = f"{channel}:dm:{external_id}"
        await adapter.send_chunk(message, context_key=context_key, silent=False)

    def pending_approval_count(self) -> int:
        return len(self._pending_approvals)

    async def start(self) -> None:
        if self.queue is not None and hasattr(self.queue, "start"):
            await self.queue.start()
        log.info("gateway up with adapters: %s", ", ".join(self.adapters))

    async def stop(self) -> None:
        for adapter in self.adapters.values():
            if hasattr(adapter, "aclose"):
                await adapter.aclose()
