"""The Threshold (Section 13): proactive outbound letter governance.

8 pressure sources: discovery, completion, contradiction, gift,
stuck-in-a-good-way, anniversary, loneliness, delight.

A letter must pass ALL applicable restraint checks before delivery. Every
rejection is logged with its reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from vigil.common.errors import RestraintError
from vigil.common.log import get_logger
from vigil.common.memorydb import MemoryStore

log = get_logger("threshold")

PRESSURE_SOURCES = (
    "discovery",
    "completion",
    "contradiction",
    "gift",
    "stuck-in-a-good-way",
    "anniversary",
    "loneliness",
    "delight",
)


@dataclass
class Letter:
    letter_id: str
    context_key: str
    subject: str
    body: str
    pressure: list[str] = field(default_factory=list)
    created_at: str = ""
    kind: str = "letter"

    def to_dict(self) -> dict[str, Any]:
        return {
            "letter_id": self.letter_id,
            "context_key": self.context_key,
            "subject": self.subject,
            "body": self.body,
            "pressure": self.pressure,
            "created_at": self.created_at,
        }


class Threshold:
    """Evaluates whether a letter may fly. Pure policy; no I/O except the log."""

    def __init__(
        self,
        *,
        memory: MemoryStore,
        quiet_hours: tuple[str, str] = ("22:00", "08:00"),
        max_daily_letters: int = 6,
        social_debt_limit: int = 3,
        hysteresis_minutes: int = 60,
        consent_ok: bool = True,
        clock: Any = None,
    ) -> None:
        self.memory = memory
        self.quiet_hours = quiet_hours
        self.max_daily = max_daily_letters
        self.debt_limit = social_debt_limit
        self.hysteresis_minutes = hysteresis_minutes
        self.consent_default = consent_ok
        self._clock = clock

    def now_iso(self) -> str:
        if self._clock is not None:
            return self._clock.iso()
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def evaluate(self, letter: Letter, context: dict[str, Any] | None = None) -> Letter:
        """Return the letter if it may fly; otherwise raise RestraintError."""
        context = context or {}
        checks: list[str] = []
        if not letter.pressure:
            checks.append("no pressure source declared")
        unpresent = [p for p in letter.pressure if p not in PRESSURE_SOURCES]
        if unpresent:
            checks.append(f"unknown pressure source(s): {unpresent}")
        if not letter.body.strip():
            checks.append("empty letter body")
        if not self.consent_ok(context):
            checks.append("user consent revoked for proactive letters")
        if not self.consent_default:
            checks.append("proactive messaging disabled by operator")

        now = self.now_iso()
        if self._in_quiet_hours(now):
            checks.append(f"quiet hours {self.quiet_hours[0]}-{self.quiet_hours[1]}")

        today_letters = self.memory.letters_in_window(day_start_iso(now))
        # count only delivered letters
        delivered = [letter for letter in today_letters if letter.get("status") == "delivered"]
        if len(delivered) >= self.max_daily:
            checks.append(f"daily letter budget exhausted ({self.max_daily})")

        # social debt: how many unanswered incoming messages we owe
        debt = int(context.get("social_debt", 0) or 0)
        if debt > self.debt_limit:
            checks.append(f"social debt {debt} beyond limit {self.debt_limit}")

        # hysteresis: minimum gap since last letter on this context
        last = self.memory.db.query_one(
            "SELECT delivered_at FROM letters WHERE context_key = ? AND status='delivered' ORDER BY delivered_at DESC LIMIT 1",
            (letter.context_key,),
        )
        if last and last.get("delivered_at"):
            from datetime import datetime as _dt

            try:
                prev = _dt.fromisoformat(last["delivered_at"])
                gap_min = (datetime.fromisoformat(now) - prev).total_seconds() / 60
                if gap_min < self.hysteresis_minutes:
                    checks.append(
                        f"hysteresis: last letter {gap_min:.0f}min ago (<{self.hysteresis_minutes})"
                    )
            except ValueError:
                pass
        if checks:
            raise RestraintError("; ".join(checks))
        return letter

    def now(self) -> str:
        return self.now_iso()

    def _in_quiet_hours(self, now_iso_str: str) -> bool:
        try:
            t = datetime.fromisoformat(now_iso_str).time()
        except ValueError:
            return False
        start_s, end_s = self.quiet_hours
        try:
            start = datetime.strptime(start_s, "%H:%M").time()
            end = datetime.strptime(end_s, "%H:%M").time()
        except ValueError:
            return False
        if start <= end:
            return start <= t <= end
        return t >= start or t <= end

    def consent_ok(self, context: dict[str, Any]) -> bool:
        explicit = context.get("letter_consent")
        if explicit is not None:
            return bool(explicit)
        return self.consent_default

    def stage(self, letter: Letter) -> Letter:
        """Stage a letter, logging its rejection reasons when refused."""
        try:
            self.evaluate(letter)
        except RestraintError as exc:
            log.info("letter %s rejected: %s", letter.letter_id, exc)
            raise
        self.memory.create_letter(
            letter.letter_id, letter.context_key, letter.subject, letter.body, letter.pressure
        )
        return letter


def day_start_iso(now_iso: str) -> str:
    d = datetime.fromisoformat(now_iso).date().isoformat()
    return f"{d}T00:00:00Z"


def now_factory() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
