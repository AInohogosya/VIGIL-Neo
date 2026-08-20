"""Grudges (Section 15.2): unresolved architectural flaws requiring closure.

A grudge closes only when its record contains all four artifacts:
  1. root cause analysis
  2. verification evidence
  3. a regression test
  4. lessons learned
Temporary workarounds never close a grudge.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from vigil.common.demesne import atomic_write_text
from vigil.common.errors import GrudgeCloseError
from vigil.common.log import get_logger
from vigil.common.naming import new_id

log = get_logger("gardener.grudges")

ARTIFACTS = ("root_cause", "verification", "regression_test", "lessons")

REQ_HINTS = {
    ARTIFACTS[0]: ("cause", "root"),
    ARTIFACTS[1]: ("run", "verified", "proof"),
    ARTIFACTS[2]: ("test", "reproduce"),
    ARTIFACTS[3]: ("lesson", "learned", "prune"),
}


class GrudgeRegistry:
    """Persist grudges under ``hearth/grudges/<grudge_id>/``."""

    def __init__(self, grudges_root: Path) -> None:
        self.root = Path(grudges_root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_grudge_dir(self, grudge_id: str) -> Path:
        """Resolve a grudge ID without allowing filesystem traversal."""
        if not grudge_id or Path(grudge_id).name != grudge_id or grudge_id in {".", ".."}:
            raise GrudgeCloseError(f"invalid grudge id {grudge_id!r}")
        root = self.root.resolve()
        candidate = (root / grudge_id).resolve()
        if not candidate.is_relative_to(root):
            raise GrudgeCloseError(f"grudge id escapes registry: {grudge_id!r}")
        return candidate

    def create(self, title: str, body: str = "", *, source_file: str = "") -> dict[str, Any]:
        grudge_id = new_id("grudge")
        d = self._safe_grudge_dir(grudge_id)
        d.mkdir(parents=True, exist_ok=True)
        record = {
            "grudge_id": grudge_id,
            "title": title,
            "body": body,
            "source_file": source_file,
            "opened": date.today().isoformat(),
            "age_days": 0,
            "closed": None,
            "artifacts": {},
        }
        atomic_write_text(d / "grudge.json", json.dumps(record, indent=2, sort_keys=True))
        return record

    def list_all(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sub in sorted(self.root.iterdir()):
            if not sub.is_dir():
                continue
            try:
                record = self._read(sub)
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                log.warning("skipping corrupt grudge record %s: %s", sub, exc)
                continue
            if record:
                out.append(record)
        return out

    def open_grudges(self) -> list[dict[str, Any]]:
        result = []
        for g in self.list_all():
            if not g.get("closed"):
                g["age_days"] = (date.today() - date.fromisoformat(g["opened"])).days
                result.append(g)
        return result

    def get(self, grudge_id: str) -> dict[str, Any] | None:
        return self._read(self._safe_grudge_dir(grudge_id))

    def _read(self, d: Path) -> dict[str, Any] | None:
        path = d / "grudge.json"
        if not path.exists():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or not isinstance(record.get("opened"), str):
            raise ValueError("grudge record has invalid schema")
        record["age_days"] = (
            0
            if record.get("closed")
            else (date.today() - date.fromisoformat(record["opened"])).days
        )
        return record

    def attach_artifact(self, grudge_id: str, artifact: str, content: str) -> None:
        if artifact not in ARTIFACTS:
            raise GrudgeCloseError(f"unknown artifact {artifact!r}")
        d = self._safe_grudge_dir(grudge_id)
        if not d.exists():
            raise GrudgeCloseError(f"no such grudge {grudge_id}")
        atomic_write_text(d / f"{artifact}.md", content)
        record = self._read(d)
        if record is not None:
            record["artifacts"][artifact] = content[:200]
            atomic_write_text(d / "grudge.json", json.dumps(record, indent=2, sort_keys=True))

    def close(self, grudge_id: str, by: str = "vigil-core") -> dict[str, Any]:
        """Refuse closures missing any of the four artifacts (Section 15.2)."""
        d = self._safe_grudge_dir(grudge_id)
        if not d.exists():
            raise GrudgeCloseError(f"no such grudge {grudge_id}")
        record = self._read(d)
        if record is None:
            raise GrudgeCloseError(f"grudge {grudge_id} record corrupt")
        missing = [a for a in ARTIFACTS if not (d / f"{a}.md").exists()]
        if missing:
            raise GrudgeCloseError(
                f"grudge {grudge_id} cannot close: missing artifacts {', '.join(missing)}; "
                "temporary workarounds never close a grudge"
            )
        record["closed"] = date.today().isoformat()
        record["closed_by"] = by
        (d / "grudge.json").write_text(
            json.dumps(record, indent=2, sort_keys=True), encoding="utf-8"
        )
        return record
