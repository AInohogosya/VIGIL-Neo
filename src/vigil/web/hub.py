"""ActivityHub — thread-safe realtime event bus for the localhost dashboard.

The core loop runs in its own thread and the HTTP/SSE server in the main
thread, so every publish comes in under a lock. The hub keeps:

- a bounded history ring so a freshly connected dashboard can replay what
  happened while it was closed,
- live snapshots of in-flight LLM calls and the current phase, so the
  visualization can render current state instantly,
- subscriber queues for Server-Sent Events (one queue per SSE connection).

The hub knows nothing about the core or the providers: observers in
``vigil.web.runtime`` translate core activity into hub events.
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from vigil.common.clock import DEFAULT_CLOCK, Clock

_CAPACITY = 400


class ActivityHub:
    """Collects dashboard events and fans them out to SSE subscribers."""

    def __init__(self, clock: Clock | None = None, capacity: int = _CAPACITY) -> None:
        self._clock = clock or DEFAULT_CLOCK
        self._lock = threading.Lock()
        self._history: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._phase: dict[str, Any] = {"name": "idle", "detail": ""}
        self._active_llms: dict[str, dict[str, Any]] = {}
        self._channels: dict[str, dict[str, Any]] = {}
        self._sleeping: bool = False
        self._sleep_stage: str = ""
        self._llm_seq = itertools.count(1)
        self._event_seq = itertools.count(1)

    # --- publication ----------------------------------------------------------
    def emit(self, event: dict[str, Any]) -> None:
        """Publish one event to history and all current subscribers."""
        event["at"] = self._clock.iso()
        event.setdefault("event_id", f"evt-{next(self._event_seq)}")
        with self._lock:
            self._history.append(event)
            for callback in list(self._callbacks):
                try:
                    callback(event)
                except Exception:  # noqa: BLE001 - observers must never break the hub
                    continue
            for sub in list(self._subscribers):
                try:
                    sub.put_nowait(event)
                except queue.Full:
                    continue

    # --- observers (runtime hooks) -------------------------------------------
    def add_observer(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register a synchronous watcher; called on every emit under the lock."""
        with self._lock:
            self._callbacks.append(callback)

    def phase(self, name: str, detail: str = "", **extra: Any) -> None:
        self._phase = {"name": name, "detail": detail, **extra}
        self.emit({"type": "phase", "phase": dict(self._phase)})

    def llm_start(
        self, *, purpose: str, provider: str, model: str, prompt: str, channel: str = ""
    ) -> str:
        call_id = f"llm-{next(self._llm_seq)}"
        preview = prompt[:160].replace("\n", " ")
        call: dict[str, Any] = {
            "call_id": call_id,
            "purpose": purpose,
            "provider": provider,
            "model": model,
            "channel": channel or "core",
            "prompt_preview": preview,
            "started_at": time.monotonic(),
            "state": "running",
        }
        with self._lock:
            self._active_llms[call_id] = call
        self.emit({"type": "llm.start", "call": {k: v for k, v in call.items() if k != "started_at"}})
        return call_id

    def llm_end(self, call_id: str, *, ok: bool = True, chars: int = 0, error: str = "") -> None:
        with self._lock:
            call = self._active_llms.pop(call_id, None)
        if call is None:
            return
        started = call["started_at"]
        duration_ms = int((time.monotonic() - started) * 1000)
        self.emit(
            {
                "type": "llm.end",
                "call": {
                    "call_id": call_id,
                    "purpose": call["purpose"],
                    "provider": call["provider"],
                    "model": call["model"],
                    "duration_ms": duration_ms,
                    "ok": ok,
                    "chars": chars,
                    "error": error,
                },
            }
        )

    def channel_event(
        self, *, source: str, channel: str, context_key: str, text: str, salience: float
    ) -> None:
        entry = {
            "source": source,
            "channel": channel,
            "context_key": context_key,
            "text": text[:200],
            "salience": salience,
            "at": self._clock.iso(),
        }
        with self._lock:
            self._channels[channel] = entry
            self._channels[source] = entry
        self.emit({"type": "channel", "activity": dict(entry)})

    def sleep_start(self, stage: str = "settling") -> None:
        self._sleeping = True
        self._sleep_stage = stage
        self.emit({"type": "sleep", "state": "start", "stage": stage})

    def sleep_stage(self, stage: str) -> None:
        self._sleep_stage = stage
        self.emit({"type": "sleep", "state": "stage", "stage": stage})

    def sleep_end(self) -> None:
        self._sleeping = False
        self._sleep_stage = ""
        self.emit({"type": "sleep", "state": "end"})

    def speak(
        self, *, channel: str, context_key: str, text: str, message_id: str = ""
    ) -> None:
        event: dict[str, Any] = {
            "type": "speak",
            "channel": channel,
            "context_key": context_key,
            "text": text,
        }
        # A stable identity lets dashboards match the live stream against the
        # persisted transcript instead of guessing by text + timestamp.
        if message_id:
            event["message_id"] = message_id
        self.emit(event)

    def chat_message(self, message: dict[str, Any]) -> None:
        """Publish a persisted web-chat message to every open dashboard."""
        self.emit({"type": "chat", "message": dict(message)})
    # --- subscriptions (SSE) --------------------------------------------------
    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        """Subscribe to future events; reconnect history travels in snapshot only."""
        capacity = self._history.maxlen or _CAPACITY
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=capacity * 2)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def clear_history(self) -> None:
        """Clear dashboard activity history explicitly at the operator request."""
        with self._lock:
            self._history.clear()

    # --- snapshots ------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        """Compact view of live state, sent right after a reconnection."""
        with self._lock:
            active = [
                {
                    "call_id": c["call_id"],
                    "purpose": c["purpose"],
                    "provider": c["provider"],
                    "model": c["model"],
                    "channel": c["channel"],
                    "prompt_preview": c["prompt_preview"],
                    "elapsed_ms": int((time.monotonic() - c["started_at"]) * 1000),
                }
                for c in self._active_llms.values()
            ]
            channels = {
                ch: {"text": e["text"], "at": e["at"]} for ch, e in self._channels.items()
            }
            return {
                "phase": dict(self._phase),
                "active_llms": active,
                "channels": channels,
                "sleeping": self._sleeping,
                "sleep_stage": self._sleep_stage,
                "history": list(self._history)[-80:],
            }
