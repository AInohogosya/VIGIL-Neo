"""Small, durable worker runtime for governed jobs.

The local implementation intentionally uses the existing SQLite store.  It is a
correctness-first queue: deduplication is durable, leasing is transactional, and
handlers are explicit.  A future distributed queue may use the same job
contracts without changing Goal/Intent/Policy semantics.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from vigil.agent.models import DurableJob
from vigil.agent.store import GovernanceStore

JobHandler = Callable[[DurableJob], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class WorkerResult:
    job_id: str | None
    status: str
    attempts: int = 0
    error: str | None = None


class DurableWorker:
    """Lease exactly one job and complete, retry, or dead-letter it safely."""

    def __init__(self, store: GovernanceStore, *, max_attempts: int = 3, base_backoff_seconds: int = 2) -> None:
        if max_attempts < 1 or base_backoff_seconds < 1:
            raise ValueError("worker max_attempts and base_backoff_seconds must be positive")
        self.store = store
        self.max_attempts = max_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self._handlers: dict[str, JobHandler] = {}

    def register(self, kind: str, handler: JobHandler) -> None:
        if not kind.strip():
            raise ValueError("job kind must not be empty")
        if kind in self._handlers:
            raise ValueError(f"handler already registered for {kind!r}")
        self._handlers[kind] = handler

    async def run_once(self, kinds: tuple[str, ...] | None = None) -> WorkerResult:
        job = self.store.lease_next_job(kinds)
        if job is None:
            return WorkerResult(job_id=None, status="idle")
        handler = self._handlers.get(job.kind)
        if handler is None:
            self.store.resolve_job(job.id, success=False, error="no_registered_handler")
            return WorkerResult(job_id=job.id, status="dead_letter", attempts=job.attempts, error="no_registered_handler")
        try:
            await handler(job)
        except Exception as exc:  # noqa: BLE001 - boundary turns arbitrary adapter errors into job state
            error = f"{type(exc).__name__}: {str(exc)[:500]}"
            if job.attempts >= self.max_attempts:
                self.store.resolve_job(job.id, success=False, error=error)
                return WorkerResult(job_id=job.id, status="dead_letter", attempts=job.attempts, error=error)
            delay = self.base_backoff_seconds * (2 ** max(0, job.attempts - 1))
            retry_at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
            self.store.resolve_job(job.id, success=False, error=error, retry_at=retry_at)
            return WorkerResult(job_id=job.id, status="retry_scheduled", attempts=job.attempts, error=error)
        self.store.resolve_job(job.id, success=True)
        return WorkerResult(job_id=job.id, status="completed", attempts=job.attempts)

    async def run_until_idle(self, kinds: tuple[str, ...] | None = None, *, limit: int = 100) -> list[WorkerResult]:
        """Useful for controlled local processing and deterministic integration tests."""
        results: list[WorkerResult] = []
        for _ in range(limit):
            result = await self.run_once(kinds)
            results.append(result)
            if result.status == "idle":
                return results
            await asyncio.sleep(0)
        raise RuntimeError("durable worker exceeded run_until_idle limit")
