"""Vitals: drives, mood, fatigue, arousal, sleep pressure (Section 7)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vigil.common.clock import Clock
from vigil.common.demesne import load_json
from vigil.common.log import get_logger
from vigil.common.schema import SensorEvent

log = get_logger("vitals")

DRIVES = (
    "curiosity",
    "craft",
    "order",
    "grudge",
    "beauty",
    "company",
    "consequence",
    "understanding",
)

# λ_i per drive: how quickly the drive decays toward its base.
DECAY_LAMBDAS: dict[str, float] = {
    "curiosity": 0.12,
    "craft": 0.08,
    "order": 0.16,
    "grudge": 0.02,  # grudges cool slowly
    "beauty": 0.18,
    "company": 0.22,
    "consequence": 0.10,
    "understanding": 0.09,
}

BASE_DRIVES: dict[str, float] = {
    "curiosity": 0.30,
    "craft": 0.20,
    "order": 0.25,
    "grudge": 0.05,
    "beauty": 0.10,
    "company": 0.08,
    "consequence": 0.15,
    "understanding": 0.25,
}

MOOD_LABELS = [
    (0.85, "exalted"),
    (0.70, "focused"),
    (0.55, "curious"),
    (0.40, "weary"),
    (0.25, "brooding"),
    (0.0, "hollow"),
]


@dataclass
class Vitals:
    """Continuous interior state. Persisted to ``hearth/vitals.json``."""

    drives: dict[str, float] = field(default_factory=lambda: dict(BASE_DRIVES))
    mood: str = "focused"
    arousal: float = 0.65
    fatigue: float = 0.35
    sleep_pressure: float = 0.28
    obsession_active: bool = False
    last_tick_at: float = 0.0
    last_sleep_at: float = 0.0
    mood_ema: float = 0.5

    def drift(self, dt: float) -> None:
        """D_i(t) = D_i(t0)·e^(−λ_i·dt) + Base_i·(1 − e^(−λ_i·dt)) — the continuous
        interpretation of Section 7.1's recurrence."""
        if dt <= 0:
            return
        for key in DRIVES:
            lam = DECAY_LAMBDAS[key]
            base = BASE_DRIVES[key]
            current = self.drives.get(key, base)
            exp = math.exp(-lam * dt)
            self.drives[key] = min(1.0, max(0.0, current * exp + base * (1.0 - exp)))
        self.drives_bounded()

    def drives_bounded(self) -> None:
        for key in DRIVES:
            self.drives[key] = min(1.0, max(0.0, self.drives.get(key, BASE_DRIVES[key])))

    def boost(self, key: str, amount: float) -> None:
        self.drives[key] = min(1.0, self.drives.get(key, 0.0) + amount)

    def feed(self, event: SensorEvent) -> None:
        """User events and recurring events feed the drives."""
        if not event:
            return
        if event.channel in ("cli", "cui", "telegram", "discord", "whatsapp", "wechat"):
            self.boost("company", 0.08)
            if "letter" in event.payload:
                self.boost("company", 0.10)
            self.boost("understanding", 0.05)
            self.boost("curiosity", 0.03)
            self.fatigue = max(0.0, self.fatigue - 0.02)
        elif event.source == "act_result":
            self.boost("craft", 0.06)
            self.boost("consequence", 0.04)
        elif event.source == "undercurrent":
            self.boost("curiosity", 0.03)

    def update_mood_ema(self, alpha: float = 0.25) -> None:
        mean = sum(self.drives.values()) / len(DRIVES)
        self.mood_ema = alpha * mean + (1 - alpha) * self.mood_ema
        for threshold, label in MOOD_LABELS:
            if self.mood_ema >= threshold:
                self.mood = label
                break
        else:
            self.mood = "hollow"

    def update_arousal(self) -> None:
        mean = sum(self.drives.values()) / len(DRIVES)
        self.arousal = max(
            0.0,
            min(
                1.0,
                0.30
                + (0.35 * mean)
                - (0.25 * self.fatigue)
                + (0.20 if self.obsession_active else 0.0),
            ),
        )

    def integrate(self, dt: float) -> None:
        self.drift(dt)
        self.update_mood_ema()
        self.update_arousal()

    def fatigue_drift(self, dt: float) -> None:
        self.fatigue = min(1.0, self.fatigue + 0.0015 * dt * 60)

    def compute_sleep_pressure(self, loom_size: int, time_since_sleep: float) -> float:
        """P = Fatigue·0.5 + TimeSinceSleepRatio·0.3 + LoomSizeRatio·0.2 (Section 7.3)."""
        sleep_size_ratio = min(1.0, time_since_sleep / (24 * 3600)) if time_since_sleep else 0.0
        loom_ratio = min(1.0, loom_size / 2000.0) if loom_size else 0.0
        pressure = self.fatigue * 0.5 + sleep_size_ratio * 0.3 + loom_ratio * 0.2
        self.sleep_pressure = min(1.0, max(0.0, pressure))
        return self.sleep_pressure

    def snapshot(self) -> dict[str, Any]:
        return {
            "drive_state": dict(sorted(self.drives.items())),
            "mood": self.mood,
            "arousal": round(self.arousal, 3),
            "fatigue": round(self.fatigue, 3),
            "sleep_pressure": round(self.sleep_pressure, 3),
            "obsession_active": self.obsession_active,
        }

    # --- persistence -------------------------------------------------------
    def save(self, root: Path) -> None:
        payload = self.snapshot()
        path = Path(root) / "hearth" / "vitals.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True))
        tmp.replace(path)

    @classmethod
    def load(cls, root: Path, clock: Clock | None = None) -> Vitals:
        path = Path(root) / "hearth" / "vitals.json"
        data = load_json(path, {})
        vitals = cls()
        drives = data.get("drive_state", data.get("drives", {}))
        for key, value in drives.items():
            if key in DRIVES and isinstance(value, (int, float)):
                vitals.drives[key] = float(value)
        vitals.mood = data.get("mood", vitals.mood)
        vitals.arousal = float(data.get("arousal", vitals.arousal))
        vitals.fatigue = float(data.get("fatigue", vitals.fatigue))
        vitals.sleep_pressure = float(data.get("sleep_pressure", vitals.sleep_pressure))
        vitals.obsession_active = bool(data.get("obsession_active", False))
        return vitals
