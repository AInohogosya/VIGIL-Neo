"""The Gardener (Section 15.3): filesystem hygiene with tombstones.

- kiln/ staging expires after 48h unless promoted
- deletions become tombstone records in graveyard/
- apology cleaning of stray files in the workspace
"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from vigil.common.demesne import AppendOnlyGuard
from vigil.common.log import get_logger

log = get_logger("gardener")

KILN_TTL = timedelta(hours=48)


class Gardener:
    def __init__(
        self,
        *,
        demesne_root: Path,
        guard: AppendOnlyGuard | None = None,
        kiln_ttl: timedelta = KILN_TTL,
    ) -> None:
        self.root = Path(demesne_root)
        self.guard = guard or AppendOnlyGuard(self.root)
        self.kiln_ttl = kiln_ttl

    async def run_cycle(self) -> dict[str, Any]:
        """One gardening pass: prune the kiln into graveyard tombstones."""
        report: dict[str, Any] = {"weeded": 0, "promoted_candidates": []}
        kiln = self.root / "hearth" / "kiln"
        if not kiln.exists():
            return report
        cutoff = datetime.now().astimezone() - self.kiln_ttl
        for child in kiln.iterdir():
            if child.is_file():
                modified = datetime.fromtimestamp(child.stat().st_mtime).astimezone()
                if modified < cutoff:
                    self._tombstone_file(child)
                    child.unlink()
                    report["weeded"] += 1
            elif child.is_dir():
                modified = datetime.fromtimestamp(child.stat().st_mtime).astimezone()
                if modified < cutoff:
                    for nested in sorted(child.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                        if nested.is_file() and not nested.is_symlink():
                            self._tombstone_file(nested)
                            nested.unlink(missing_ok=True)
                        elif nested.is_dir() and not nested.is_symlink():
                            nested.rmdir()
                            report["weeded"] += 1
                    child.rmdir()
                    report["weeded"] += 1
                elif self._dir_empty(child):
                    child.rmdir()
        return report

    def promote(self, kiln_path: Path, target: Path) -> bool:
        """Promote a kiln entity out of staging (48h TTL reset by relocation)."""
        kiln = (self.root / "hearth" / "kiln").resolve()
        src = (kiln / kiln_path).resolve() if not kiln_path.is_absolute() else kiln_path.resolve()
        if not src.is_relative_to(kiln):
            log.warning("refusing promotion outside kiln: %s", kiln_path)
            return False
        if not src.exists():
            return False
        dst_root = self.root.resolve()
        dst = (dst_root / target).resolve() if not target.is_absolute() else target.resolve()
        if not dst.is_relative_to(dst_root):
            log.warning("refusing promotion outside demesne: %s", target)
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return True

    def _tombstone_file(self, path: Path) -> None:
        self.guard.tombstone(
            {
                "identity": path.name,
                "path": str(path.relative_to(self.root)),
                "cause": "kiln TTL expired without promotion",
                "size_bytes": path.stat().st_size,
            },
            snapshot=None,
        )

    @staticmethod
    def _dir_empty(path: Path) -> bool:
        return not any(path.iterdir())
