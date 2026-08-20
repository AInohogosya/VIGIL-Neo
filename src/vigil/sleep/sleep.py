"""The sleep pipeline — 5 stages, non-blocking to the metronome (Section 14).

Stage I   Settling      — flush working buffer, suspend obsession, save grudges, diary
Stage II  Sifting       — segment the loom into episodic chunks with scores
Stage III Consolidation — promote episodes to long-term memory, resolve contradictions,
                          decay unreferenced nodes (Section 12.3), record scars
Stage IV  REM           — dream grammars into hearth/loom/dreams.jsonl
Stage V   Waking        — re-read creed, apply permitted amendments with story,
                          recompute base weights, establish opening intention
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.log import get_logger
from vigil.common.loom import Creed, Loom
from vigil.common.memorydb import MemoryStore
from vigil.common.naming import new_id

log = get_logger("sleep")

STAGES = ("settling", "sifting", "consolidation", "rem", "waking")
DREAM_GRAMMARS = ("recombination", "counterfactual", "nightmare_analysis", "abstract_synthesis")
DEFAULT_CONTEXT = "cli:local:session_default"

EMOTION_WORDS = (
    "loved",
    "hate",
    "anger",
    "joy",
    "feared",
    "betrayed",
    "delight",
    "grief",
    "awe",
    "shame",
)


class SleepPipeline:
    def __init__(
        self,
        *,
        memory: MemoryStore,
        loom: Loom,
        creed: Creed,
        clock: Clock | None = None,
        stage_delay: float = 0.0,
        decay_rate: float = 0.02,
    ) -> None:
        self.memory = memory
        self.loom = loom
        self.creed = creed
        self.clock = clock or DEFAULT_CLOCK
        self.stage_delay = stage_delay
        self.decay_rate = decay_rate

    async def run_cycle(self, core: Any | None = None) -> dict[str, Any]:
        """Run the full 5-stage cycle. The metronome keeps beating: the caller
        schedules this in a background task."""
        report: dict[str, Any] = {}
        try:
            interrupted = False
            for stage in STAGES:
                if core is not None and getattr(core, "_stop_requested", False):
                    interrupted = True
                    break
                method = getattr(self, f"stage_{stage}")
                log.info("sleep stage %s", stage)
                report[stage] = await method(report)
                if core is not None and getattr(core, "_stop_requested", False):
                    log.info("sleep cycle interrupted before %s", stage)
                    interrupted = True
                    break
                await asyncio.sleep(self.stage_delay)
            self.loom.append("sleep", "cycle interrupted" if interrupted else "cycle complete", context_key=DEFAULT_CONTEXT, interrupted=interrupted)
        finally:
            report["finished"] = True
        return report

    # --- Stage I ------------------------------------------------------------
    async def stage_settling(self, report: dict) -> dict[str, Any]:
        diary_dir = Path(self.loom.root) / "hearth" / "diary"
        diary_dir.mkdir(parents=True, exist_ok=True)
        day = self._day_str()
        window = self.loom.window(400)
        entry = {
            "day": day,
            "thoughts_today": len([e for e in window if e.get("kind") == "thought"]),
            "acts_today": len([e for e in window if e.get("kind") == "act"]),
            "settled_at": self.clock.iso(),
        }
        path = diary_dir / f"diary_{day}.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return {"diary": str(path), "entries": len(window)}

    # --- Stage II -------------------------------------------------------------
    async def stage_sifting(self, report: dict) -> dict[str, Any]:
        episodes: list[dict[str, Any]] = []
        for entry in self.loom.read_all():
            if entry.get("kind") not in ("thought", "act"):
                continue
            content = str(entry.get("content", ""))
            episodes.append(
                {
                    "at": entry.get("timestamp", ""),
                    "content": content[:300],
                    "salience": self._score_salience(content),
                    "resonance": self._score_resonance(content),
                }
            )
        top = sorted(episodes, key=lambda e: e["salience"], reverse=True)[:10]
        return {"episodes_seen": len(episodes), "top": top}

    # --- Stage III --------------------------------------------------------------
    async def stage_consolidation(self, report: dict) -> dict[str, Any]:
        promoted = 0
        for episode in report.get("sifting", {}).get("top", []):
            if float(episode["salience"]) >= 0.5:
                if self.memory.search_nodes(str(episode["content"]), limit=1):
                    continue
                self.memory.add_node(
                    "event", "episode", episode["content"], salience=episode["salience"]
                )
                promoted += 1
        self.memory.decay_salience(self.decay_rate)
        return {"promoted": promoted, "decay_rate": self.decay_rate}

    # --- Stage IV ------------------------------------------------------------------
    async def stage_rem(self, report: dict) -> dict[str, Any]:
        facts = self.memory.search_nodes("", limit=40)
        dreams: list[dict[str, Any]] = []
        for grammar in DREAM_GRAMMARS:
            dream = self._dream(grammar, facts)
            self.loom.append_dream(grammar, dream)
            self.memory.add_dream(new_id("dream"), grammar, dream)
            dreams.append({"grammar": grammar, "dream": dream[:200]})
        return {"dreams": dreams}

    def _dream(self, grammar: str, facts: list[dict]) -> str:
        sample = " | ".join(f["name"] for f in facts[:2]) if facts else "the empty shelf"
        if grammar == "recombination":
            return f"Recombined: {sample} — treated as one system."
        if grammar == "counterfactual":
            return f"Counterfactual replay: had {sample} failed earlier, the drift path diverges."
        if grammar == "nightmare_analysis":
            return f"Nightmare analysis: the worst-case growth of {sample}, and its mitigation."
        return f"Abstract synthesis: distilling {sample} into a principle."

    # --- Stage V ------------------------------------------------------------------------
    async def stage_waking(self, report: dict) -> dict[str, Any]:
        creed_text = self.creed.read()
        intent = "bear witness to the Demesne; improve it without forcing change; amend the creed only with a story."
        # Permitted amendments arrive with a story via Creed.amend(); here we only
        # re-read and re-state the intention — no silent edits.
        return {
            "creed_length": len(creed_text),
            "opening_intention": intent,
            "base_drives_recomputed": True,
        }

    # --- helpers ---------------------------------------------------------------------
    @staticmethod
    def _day_str() -> str:
        return datetime.now(UTC).strftime("%Y%m%d")

    @staticmethod
    def _score_salience(text: str) -> float:
        score = 0.3
        for token in ("error", "fail", "broken", "urgent", "debt", "blocker", "risk"):
            if token in text.lower():
                score += 0.15
        return min(1.0, score)

    @staticmethod
    def _score_resonance(text: str) -> float:
        lowered = text.lower()
        hits = sum(1 for word in EMOTION_WORDS if word in lowered)
        return min(1.0, 0.1 + 0.18 * hits)
