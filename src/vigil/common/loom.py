"""The Loom — VIGIL's stream of consciousness (Sections 3, 12).

`hearth/loom/loom.jsonl` and `hearth/loom/dreams.jsonl` are strict append-only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.demesne import AppendOnlyGuard
from vigil.common.redact import redact
from vigil.common.schema import LOOM_KINDS


class Loom:
    def __init__(
        self, demesne_root: Path, guard: AppendOnlyGuard | None = None, clock: Clock | None = None
    ) -> None:
        self.root = Path(demesne_root)
        self.guard = guard or AppendOnlyGuard(self.root, clock)
        self.clock = clock or DEFAULT_CLOCK
        self.path = self.root / "hearth" / "loom" / "loom.jsonl"
        self.dreams_path = self.root / "hearth" / "loom" / "dreams.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(
        self,
        kind: str,
        content: str,
        context_key: str = "cli:local:session_default",
        **extra: Any,
    ) -> dict[str, Any]:
        if kind not in LOOM_KINDS:
            raise ValueError(f"unknown loom kind {kind!r}")
        entry = {
            "timestamp": self.clock.iso(),
            "context_key": context_key,
            "kind": kind,
            "content": redact(str(content)),
        }
        entry.update({key: redact(str(value)) if isinstance(value, str) else value for key, value in extra.items()})
        self.guard.append(self.path, json.dumps(entry, sort_keys=True, ensure_ascii=False))
        return entry

    def append_dream(self, grammar: str, content: str) -> dict[str, Any]:
        entry = {"timestamp": self.clock.iso(), "grammar": grammar, "content": redact(str(content))}
        self.guard.append(self.dreams_path, json.dumps(entry, sort_keys=True, ensure_ascii=False))
        return entry

    def read_all(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.path.exists():
            return out
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return out

    def read_dreams(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.dreams_path.exists():
            return out
        with open(self.dreams_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return out

    def window(self, n: int = 20) -> list[dict[str, Any]]:
        return self.read_all()[-n:]

    def size(self) -> int:
        return len(self.read_all())


class Creed:
    """Creed governance (Rule 2 of Section 3): amend only via Sleep Stage V or
    explicit operator action; every amendment is audited in ``hearth/amendments/``.
    """

    def __init__(
        self, demesne_root: Path, guard: AppendOnlyGuard | None = None, clock: Clock | None = None
    ) -> None:
        self.root = Path(demesne_root)
        self.guard = guard or AppendOnlyGuard(self.root, clock)
        self.clock = clock or DEFAULT_CLOCK
        self.path = self.root / "hearth" / "creed.md"
        self.amendments_dir = self.root / "hearth" / "amendments"

    def read(self) -> str:
        if not self.path.exists():
            return ""
        return self.path.read_text(encoding="utf-8")

    def amend(self, new_text: str, *, story: str, actor: str) -> str:
        """Amend the creed. ``actor`` must be a permitted channel:
        ``sleep:stage_v`` or an explicit operator action (``operator:...``)."""
        allowed_actors = ("sleep:stage_v",)
        if not (actor.startswith(("operator:", "sleep:"))):
            raise PermissionError(f"creed amendment requires an explicit channel, got {actor!r}")
        if actor not in allowed_actors and not actor.startswith("operator:"):
            raise ValueError(f"creed amendment denied for actor {actor!r}")
        record: dict[str, Any] = {
            "timestamp": self.clock.iso(),
            "actor": actor,
            "story": redact(story),
            "length_before": len(self.read()),
            "length_after": len(new_text),
        }
        self.guard.append(
            self.amendments_dir / f"amendment_{self.clock.now():%Y%m%d_%H%M%S}_{uuid4().hex}.json",
            json.dumps(record, sort_keys=True),
        )
        self.path.write_text(new_text, encoding="utf-8")
        return record["timestamp"]
