"""Durable, operator-governed long-horizon deliberation.

A deliberation session is not a hidden chain-of-thought log.  It is a durable,
user-owned research thread that periodically re-enters the core as a focused
question.  The model may send one concise progress report only when a meaningful
update exists; the scheduler itself never fabricates a report.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from vigil.agent.models import parse_timestamp
from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.sensorium.sensorium import Sensorium


class DeliberationValidationError(ValueError):
    """Raised when a long-horizon deliberation session is malformed."""


_ACTIVE_STATUSES = frozenset({"active"})
_ALL_STATUSES = frozenset({"active", "paused", "completed", "cancelled"})


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return f"delib_{uuid4().hex}"


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        return json.loads(value) if value else fallback
    except (TypeError, json.JSONDecodeError):
        return fallback


@dataclass(frozen=True, slots=True)
class DeliberationSession:
    """A user-governed topic that VIGIL revisits over time."""

    id: str
    owner_id: str
    title: str
    topic: str
    context_key: str
    cadence_seconds: int
    min_update_interval_seconds: int = 900
    status: str = "active"
    next_run_at: str = field(default_factory=_now)
    last_reviewed_at: str | None = None
    last_update_at: str | None = None
    state: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def validate(self) -> None:
        if not self.id or not self.owner_id or not self.title.strip() or not self.topic.strip():
            raise DeliberationValidationError("session requires id, owner, title, and topic")
        if not self.context_key.strip():
            raise DeliberationValidationError("session requires a delivery context")
        if not 30 <= self.cadence_seconds <= 31_536_000:
            raise DeliberationValidationError("cadence_seconds must be between 30 seconds and one year")
        if not 0 <= self.min_update_interval_seconds <= 31_536_000:
            raise DeliberationValidationError("min_update_interval_seconds is out of range")
        if self.status not in _ALL_STATUSES:
            raise DeliberationValidationError(f"unsupported session status: {self.status!r}")
        for timestamp in (self.next_run_at, self.created_at, self.updated_at):
            parse_timestamp(timestamp)
        for optional_timestamp in (self.last_reviewed_at, self.last_update_at):
            if optional_timestamp:
                parse_timestamp(optional_timestamp)
        if not isinstance(self.state, dict):
            raise DeliberationValidationError("session state must be an object")


@dataclass(frozen=True, slots=True)
class DeliberationUpdate:
    """A sent, human-readable progress report; never raw model reasoning."""

    id: str
    session_id: str
    text: str
    created_at: str = field(default_factory=_now)


class DeliberationStore:
    """SQLite persistence for sessions and user-visible progress reports."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS deliberation_sessions (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                context_key TEXT NOT NULL,
                cadence_seconds INTEGER NOT NULL,
                min_update_interval_seconds INTEGER NOT NULL,
                status TEXT NOT NULL,
                next_run_at TEXT NOT NULL,
                last_reviewed_at TEXT,
                last_update_at TEXT,
                state TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS deliberation_sessions_due_idx "
            "ON deliberation_sessions(status, next_run_at)"
        )
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS deliberation_updates (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES deliberation_sessions(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS deliberation_updates_session_idx "
            "ON deliberation_updates(session_id, created_at DESC)"
        )

    @staticmethod
    def _session(row: dict[str, Any]) -> DeliberationSession:
        return DeliberationSession(
            id=str(row["id"]),
            owner_id=str(row["owner_id"]),
            title=str(row["title"]),
            topic=str(row["topic"]),
            context_key=str(row["context_key"]),
            cadence_seconds=int(row["cadence_seconds"]),
            min_update_interval_seconds=int(row["min_update_interval_seconds"]),
            status=str(row["status"]),
            next_run_at=str(row["next_run_at"]),
            last_reviewed_at=row.get("last_reviewed_at"),
            last_update_at=row.get("last_update_at"),
            state=dict(_loads(row.get("state"), {})),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def create(self, session: DeliberationSession) -> DeliberationSession:
        session.validate()
        self.db.execute(
            "INSERT INTO deliberation_sessions "
            "(id, owner_id, title, topic, context_key, cadence_seconds, min_update_interval_seconds, "
            "status, next_run_at, last_reviewed_at, last_update_at, state, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                session.id,
                session.owner_id,
                session.title,
                session.topic,
                session.context_key,
                session.cadence_seconds,
                session.min_update_interval_seconds,
                session.status,
                session.next_run_at,
                session.last_reviewed_at,
                session.last_update_at,
                json.dumps(session.state, ensure_ascii=False, sort_keys=True),
                session.created_at,
                session.updated_at,
            ),
        )
        return session

    def session(self, session_id: str) -> DeliberationSession | None:
        row = self.db.query_one("SELECT * FROM deliberation_sessions WHERE id = ?", (session_id,))
        return self._session(row) if row else None

    def sessions(self, *, status: str | None = None) -> list[DeliberationSession]:
        if status is None:
            rows = self.db.query("SELECT * FROM deliberation_sessions ORDER BY created_at DESC")
        else:
            rows = self.db.query(
                "SELECT * FROM deliberation_sessions WHERE status = ? ORDER BY created_at DESC", (status,)
            )
        return [self._session(row) for row in rows]

    def due(self, *, now: str | None = None, limit: int = 8) -> list[DeliberationSession]:
        timestamp = now or _now()
        parse_timestamp(timestamp)
        rows = self.db.query(
            "SELECT * FROM deliberation_sessions WHERE status = 'active' AND next_run_at <= ? "
            "ORDER BY next_run_at, created_at LIMIT ?",
            (timestamp, max(1, limit)),
        )
        return [self._session(row) for row in rows]

    def set_status(self, session_id: str, status: str) -> DeliberationSession:
        if status not in _ALL_STATUSES:
            raise DeliberationValidationError(f"unsupported session status: {status!r}")
        existing = self.session(session_id)
        if existing is None:
            raise KeyError(f"unknown deliberation session: {session_id}")
        if existing.status in {"completed", "cancelled"} and status != existing.status:
            raise DeliberationValidationError("a completed or cancelled session cannot be resumed")
        now = _now()
        self.db.execute(
            "UPDATE deliberation_sessions SET status = ?, updated_at = ? WHERE id = ?",
            (status, now, session_id),
        )
        updated = self.session(session_id)
        assert updated is not None
        return updated

    def schedule_after_review(self, session_id: str, *, reviewed_at: str | None = None) -> DeliberationSession:
        session = self.session(session_id)
        if session is None:
            raise KeyError(f"unknown deliberation session: {session_id}")
        now = reviewed_at or _now()
        reviewed = parse_timestamp(now)
        next_run = (reviewed + timedelta(seconds=session.cadence_seconds)).isoformat()
        self.db.execute(
            "UPDATE deliberation_sessions SET last_reviewed_at = ?, next_run_at = ?, updated_at = ? WHERE id = ?",
            (now, next_run, now, session_id),
        )
        updated = self.session(session_id)
        assert updated is not None
        return updated

    def defer(self, session_id: str, *, seconds: int = 30) -> DeliberationSession:
        if seconds < 1:
            raise DeliberationValidationError("defer seconds must be positive")
        now = datetime.now(UTC)
        next_run = (now + timedelta(seconds=seconds)).isoformat()
        self.db.execute(
            "UPDATE deliberation_sessions SET next_run_at = ?, updated_at = ? WHERE id = ?",
            (next_run, now.isoformat(), session_id),
        )
        updated = self.session(session_id)
        if updated is None:
            raise KeyError(f"unknown deliberation session: {session_id}")
        return updated

    def may_notify(self, session_id: str, *, at: str | None = None) -> bool:
        session = self.session(session_id)
        if session is None or session.status not in _ACTIVE_STATUSES:
            return False
        if not session.last_update_at or session.min_update_interval_seconds == 0:
            return True
        now = parse_timestamp(at or _now())
        last = parse_timestamp(session.last_update_at)
        return now >= last + timedelta(seconds=session.min_update_interval_seconds)

    def record_update(self, session_id: str, text: str, *, at: str | None = None) -> DeliberationUpdate:
        if not text.strip():
            raise DeliberationValidationError("an update must not be empty")
        session = self.session(session_id)
        if session is None:
            raise KeyError(f"unknown deliberation session: {session_id}")
        timestamp = at or _now()
        parse_timestamp(timestamp)
        update = DeliberationUpdate(id=f"delib_update_{uuid4().hex}", session_id=session_id, text=text.strip(), created_at=timestamp)
        self.db.execute(
            "INSERT INTO deliberation_updates (id, session_id, text, created_at) VALUES (?,?,?,?)",
            (update.id, update.session_id, update.text, update.created_at),
        )
        state = {**session.state, "last_report": update.text[:4_000]}
        self.db.execute(
            "UPDATE deliberation_sessions SET last_update_at = ?, state = ?, updated_at = ? WHERE id = ?",
            (timestamp, json.dumps(state, ensure_ascii=False, sort_keys=True), timestamp, session_id),
        )
        return update

    def updates(self, session_id: str, *, limit: int = 8) -> list[DeliberationUpdate]:
        rows = self.db.query(
            "SELECT * FROM deliberation_updates WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
            (session_id, max(1, limit)),
        )
        return [
            DeliberationUpdate(
                id=str(row["id"]), session_id=str(row["session_id"]), text=str(row["text"]), created_at=str(row["created_at"])
            )
            for row in rows
        ]


class DeliberationScheduler:
    """Re-enters due sessions as autonomous, low-salience core focuses."""

    def __init__(
        self,
        *,
        store: DeliberationStore,
        sensorium: Sensorium,
        clock: Clock | None = None,
        poll_interval_seconds: float = 5.0,
    ) -> None:
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        self.store = store
        self.sensorium = sensorium
        self.clock = clock or DEFAULT_CLOCK
        self.poll_interval_seconds = poll_interval_seconds

    def _prompt(self, session: DeliberationSession) -> str:
        reports = self.store.updates(session.id, limit=3)
        history = "\n\n".join(f"- {item.text}" for item in reversed(reports)) or "(no prior reports)"
        return (
            "This is a scheduled long-horizon deliberation, not a request to reveal internal reasoning. "
            f"Topic: {session.topic}\n\n"
            "Review the prior reports below. Advance exactly one unresolved question, challenge one existing hypothesis, "
            "and decide whether there is a material update for the user. If there is no material update, emit no speak act. "
            "If there is one, emit at most one concise speak act in Japanese that states: hypothesis update, basis, uncertainty, and next question. "
            "Do not claim external research or facts that you have not obtained.\n\n"
            f"Prior reports:\n{history}"
        )

    def run_once(self, *, limit: int = 4) -> list[str]:
        emitted: list[str] = []
        for session in self.store.due(now=self.clock.iso(), limit=limit):
            event = self.sensorium.normalize(
                source="deliberation",
                channel="internal",
                context_key=session.context_key,
                salience=0.55,
                dedup_key=f"deliberation:{session.id}:{session.next_run_at}",
                payload={
                    "session_id": session.id,
                    "deliberation_session_id": session.id,
                    "title": f"継続検討: {session.title}",
                    "text": self._prompt(session),
                },
            )
            if self.sensorium.emit(event):
                self.store.schedule_after_review(session.id, reviewed_at=self.clock.iso())
                emitted.append(session.id)
            else:
                self.store.defer(session.id, seconds=max(5, int(self.poll_interval_seconds)))
        return emitted

    async def run(
        self,
        stop_when: Any | None = None,
        pause_when: Any | None = None,
    ) -> None:
        while stop_when is None or not stop_when():
            if pause_when is None or not pause_when():
                self.run_once()
            await asyncio.sleep(self.poll_interval_seconds)
