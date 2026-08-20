"""Metronome: the loop's own clock (Section 6).

Interval = Interval_min + (Interval_max − Interval_min) × (1 − Arousal)
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.log import get_logger
from vigil.common.naming import tick_id

log = get_logger("metronome")


@dataclass
class Tick:
    """A metronome tick payload (Section 6.2)."""

    tick_id: str
    timestamp: str
    arousal: float
    interval_seconds: float
    pending_events_count: int
    active_obsession: str | None = None


def compute_interval(interval_min: float, interval_max: float, arousal: float) -> float:
    """Section 6.1 formula, clamped to bounds."""
    arousal = max(0.0, min(1.0, arousal))
    return interval_min + (interval_max - interval_min) * (1.0 - arousal)


class Metronome:
    """Emit ticks independently of LLM execution delays.

    The metronome never awaits an LLM call; ``tick_handler`` must be cheap or
    hand long work to background tasks. Interval is recomputed from arousal on
    every beat.
    """

    def __init__(
        self,
        interval_min: float = 2.0,
        interval_max: float = 60.0,
        *,
        clock: Clock | None = None,
    ) -> None:
        self.interval_min = interval_min
        self.interval_max = interval_max
        self.clock = clock or DEFAULT_CLOCK
        self.started_at: float = 0.0
        self.beats: int = 0

    def interval_for(self, arousal: float) -> float:
        return compute_interval(self.interval_min, self.interval_max, arousal)

    async def run(
        self,
        handler: Callable[[Tick], Awaitable[None]],
        *,
        arousal_provider: Callable[[], float] | None = None,
        pending_events_provider: Callable[[], int] | None = None,
        obsession_provider: Callable[[], str | None] | None = None,
        stop_when: Callable[[], bool] | None = None,
        pause_when: Callable[[], bool] | None = None,
        resilient: bool = False,
    ) -> None:
        """Loop until cancelled or ``stop_when()`` turns truthy.

        When ``resilient`` is set, a failing tick is logged and the loop keeps
        beating instead of killing the session. The next tick gets a fresh
        chance — one bad beat must never end the run.
        """

        def _stopped() -> bool:
            return stop_when is not None and stop_when()

        self.started_at = self.clock.monotonic()
        while True:
            if _stopped():
                return
            # Keep the loop alive while the operator pauses VIGIL, but do not
            # create a tick or consume queued work until it is resumed.
            if pause_when is not None and pause_when():
                await asyncio.sleep(0.1)
                continue
            arousal = (arousal_provider or (lambda: 0.5))()
            interval = self.interval_for(arousal)
            start = self.clock.monotonic()
            tick = Tick(
                tick_id=tick_id(self.clock.now()),
                timestamp=self.clock.iso(),
                arousal=arousal,
                interval_seconds=round(interval, 2),
                pending_events_count=(pending_events_provider or (lambda: 0))(),
                active_obsession=obsession_provider() if obsession_provider is not None else None,
            )
            try:
                await handler(tick)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - resilient mode: the loop outlives a bad tick
                if not resilient:
                    raise
                log.warning(
                    "metronome tick %s failed; continuing the loop", tick.tick_id, exc_info=True
                )
            if _stopped():
                return
            elapsed = self.clock.monotonic() - start
            delay = max(0.0, interval - elapsed)
            self.beats += 1
            await asyncio.sleep(delay)
