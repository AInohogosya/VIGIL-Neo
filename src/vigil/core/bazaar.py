"""The Bazaar: focus auction among candidate actions and urges (Section 9).

Bid = Salience × 0.4 + DriveAlignment × 0.3 + Urgency × 0.2 + (1 − Cost) × 0.1

Priority overrides (highest to lowest):
1. Safety stop / Operator veto
2. User interrupt
3. Obsession lock
4. Vow deadline
5. Normal auction
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from vigil.common.schema import Urge


@dataclass
class Focus:
    """A single auction candidate."""

    focus_id: str
    title: str
    salience: float = 0.5
    drive_alignment: float = 0.5
    urgency: float = 0.2
    cost: float = 0.3
    source: str = "bazaar"
    payload: dict[str, Any] = field(default_factory=dict)
    deadline: str | None = None

    @property
    def bid(self) -> float:
        return (
            self.salience * 0.4
            + self.drive_alignment * 0.3
            + self.urgency * 0.2
            + (1.0 - self.cost) * 0.1
        )


class Bazaar:
    """Auction house. One seat: operator veto, user interrupt, obsession,
    vows, then normal auction."""

    def __init__(self) -> None:
        self.veto: bool = False
        self.user_interrupt: list[Focus] = []
        self.obsession: Focus | None = None

    def raise_veto(self) -> None:
        self.veto = True

    def clear_veto(self) -> None:
        self.veto = False

    def set_obsession(self, focus: Focus | None) -> None:
        self.obsession = focus

    def interrupt(self, focus: Focus) -> None:
        self.user_interrupt.append(focus)

    def select(self, candidates: list[Focus], vows: list[Focus] | None = None) -> Focus | None:
        """Run the auction per the priority ladder. Returns the winning focus."""
        if self.veto:
            return None
        if self.user_interrupt:
            return self.user_interrupt.pop(0)
        if self.obsession is not None:
            return self.obsession
        pool = list(candidates or [])
        if vows:
            pool.extend(vows)
        if not pool:
            return None
        pool.sort(key=lambda f: f.bid, reverse=True)
        return pool[0]

    @staticmethod
    def from_urge(urge: Urge) -> Focus:
        return Focus(
            focus_id=urge.urge_id,
            title=urge.title,
            salience=urge.salience,
            source="undercurrent",
            payload=urge.payload,
        )

    @staticmethod
    def to_dict(focus: Focus) -> dict[str, Any]:
        return {
            "focus_id": focus.focus_id,
            "title": focus.title,
            "salience": focus.salience,
            "drive_alignment": focus.drive_alignment,
            "urgency": focus.urgency,
            "cost": focus.cost,
            "source": focus.source,
            "payload": focus.payload,
            "deadline": focus.deadline,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> Focus:
        return Focus(
            focus_id=str(data.get("focus_id", "")),
            title=str(data.get("title", "")),
            salience=float(data.get("salience", 0.5)),
            drive_alignment=float(data.get("drive_alignment", 0.5)),
            urgency=float(data.get("urgency", 0.2)),
            cost=float(data.get("cost", 0.3)),
            source=str(data.get("source", "bazaar")),
            payload=data.get("payload") or {},
            deadline=data.get("deadline"),
        )

    @staticmethod
    def obsession_threshold() -> float:
        return 0.90
