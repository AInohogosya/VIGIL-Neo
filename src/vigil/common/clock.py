"""Clock and time.

A `Clock` over wall-clock and monotonic time so tests can freeze or advance
time without touching code internals.
"""

from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import UTC, datetime

from vigil.common.naming import utcnow


class Clock:
    """Injectable time sources."""

    def __init__(
        self,
        *,
        wall: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        self._wall = wall or utcnow
        self._mono = monotonic or _time.monotonic

    def now(self) -> datetime:
        return self._wall()

    def utc(self) -> datetime:
        return self._now().astimezone(UTC)

    def monotonic(self) -> float:
        return self._mono()

    def iso(self) -> str:
        return self.utc().isoformat().replace("+00:00", "Z")

    def _now(self) -> datetime:
        return self._wall()


DEFAULT_CLOCK = Clock()
