"""Channel adapters (Section 17): normalize platform I/O through one interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from vigil.common.contextkey import ContextKey as ContextKey


@dataclass
class OutboundPayload:
    text: str
    context_key: str
    options: dict[str, Any] = field(default_factory=dict)


class Adapter(ABC):
    """A messaging transport adapter. Implementations must keep request/response
    handling real; network calls go through ``client`` so tests use fixtures."""

    channel: str = ""

    def __init__(self, client: Any = None) -> None:
        self.client = client

    @abstractmethod
    async def send(self, payload: OutboundPayload) -> dict[str, Any]:
        """Deliver one payload; returns an idempotency message reference."""

    @abstractmethod
    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Deliver one chunk of a longer communication."""

    @abstractmethod
    async def get_profile(self, external_id: str) -> dict[str, Any]:
        """Read-only identity lookup for the channel."""

    def capabilities(self) -> dict[str, Any]:
        return {"channel": self.channel}
