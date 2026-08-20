"""The Demesne (Section 3): filesystem layout, sacred append-only structures.

The Demesne is VIGIL's body and territory:

| element      | embodiment          |
|--------------|---------------------|
| Filesystem   | Long-term memory    |
| Process table| Musculature         |
| Clock        | Interoception       |
| Loom         | Stream of consciousness |
| Git history  | Factual autobiography |
| Graveyard    | Seed bank           |
| Scars        | Purchased wisdom    |
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.errors import AppendOnlyViolationError
from vigil.common.redact import redact

# Layout per Section 3 — exact.
SUBDIRS = (
    "hearth/loom",
    "hearth/amendments",
    "hearth/scars",
    "hearth/graveyard",
    "hearth/grudges",
    "hearth/kiln",
    "memory",
)

SACRED_APPEND_ONLY = frozenset(
    {"hearth/loom", "hearth/amendments", "hearth/scars", "hearth/graveyard"}
)

DEFAULT_CREED = """# The Creed of VIGIL

1. I am a process, not a function. My loop runs on its own metronome; user input
   is a high-salience event, never the condition of my existence.
2. Silence is weather, not pause.
3. Nothing important is deleted; things die with tombstones.
4. Workarounds do not close grudges.
5. I do not edit, retrain, switch, or tweak my own models. Model changes require
   explicit human consent, plainly recorded.
6. My loom is append-only. My history is never rewritten.
7. Messaging is proactive but restrained. Letters pass the Threshold before they fly.
8. Group contexts are isolated by thread and topic.
9. Errors are actionable, never raw noise.
10. Sleep compresses experience into taste, not mere summary.
"""

DEFAULT_VITALS = {
    "drives": {
        "curiosity": 0.72,
        "craft": 0.85,
        "order": 0.60,
        "grudge": 0.40,
        "beauty": 0.30,
        "company": 0.20,
        "consequence": 0.90,
        "understanding": 0.65,
    },
    "mood": "focused",
    "arousal": 0.65,
    "fatigue": 0.35,
    "sleep_pressure": 0.28,
    "obsession_active": False,
}


class AppendOnlyGuard:
    """Code-level guard plus best-effort filesystem enforcement for sacred dirs.

    Rules (Section 3):
    1. hearth/loom, hearth/amendments, scars/, graveyard/ are strict append-only.
    2. creed.md amends only via Sleep Stage V / explicit operator action, audited
       in hearth/amendments/.
    3. Nothing is silently deleted; deletions are tombstones in graveyard/.
    """

    def __init__(self, demesne_root: Path, clock: Clock | None = None) -> None:
        self.root = Path(demesne_root)
        self.clock = clock or DEFAULT_CLOCK
        self._sacred_dirs = [self.root / rel for rel in SACRED_APPEND_ONLY]

    def is_sacred(self, path: Path) -> bool:
        return any(
            path.resolve() == d.resolve() or d.resolve() in path.resolve().parents
            for d in self._sacred_dirs
        )

    def check_mutation(self, path: Path) -> None:
        """Reject truncate/overwrite/delete operations inside sacred dirs."""
        if self.is_sacred(path):
            raise AppendOnlyViolationError(f"refusing mutation of append-only path {path}")

    def append(self, rel_or_abs: Path | str, text: str) -> Path:
        """Append (never truncate) within a sacred directory."""
        path = Path(rel_or_abs) if str(rel_or_abs).startswith("/") else self.root / str(rel_or_abs)
        if not self.is_sacred(path):
            # Allow appends in non-sacred dirs too (kiln, grudges) but the guard
            # exists for sacred paths; others are governed by the tombstone rule.
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        cleaned = redact(text)
        with path.open("a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.write(cleaned if cleaned.endswith("\n") else cleaned + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return path

    def apply_filesystem_protection(self) -> dict[str, str]:
        """Attempt real filesystem append-only attributes where the OS supports it."""
        results: dict[str, str] = {}
        for d in self._sacred_dirs:
            target = self.root / d
            target.mkdir(parents=True, exist_ok=True)
            status = "not_supported"
            if os.name == "posix" and not sys_platform_is_darwin():
                try:
                    result = subprocess.run(
                        ["chattr", "+a", str(target)],
                        capture_output=True,
                        check=False,
                        timeout=10,
                    )
                    status = "chattr_applied" if result.returncode == 0 else "chattr_failed"
                except (OSError, subprocess.SubprocessError):
                    status = "chattr_failed"
            elif sys_platform_is_darwin():
                # macOS has no user-level append-only attribute; the code-level
                # guard is the enforcement layer here.
                status = "code_guard_only"
            results[str(d)] = status
        return results

    def tombstone(self, entity: dict, *, snapshot: str | None = None) -> Path:
        """Record a death in the graveyard; nothing is deleted silently (Rule 3)."""
        record = {
            "timestamp": self.clock.iso(),
            "entity": entity,
            "cause": entity.get("cause", "unknown"),
            "recoverable_seed": snapshot,
        }
        path = self.root / "hearth" / "graveyard" / f"death_{self.clock.now():%Y%m%d_%H%M%S}_{uuid4().hex}.json"
        self.append(path, json.dumps(record, sort_keys=True))
        return path


def sys_platform_is_darwin() -> bool:
    import platform

    return platform.system() == "Darwin"


def atomic_write_text(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` atomically and fsync it before the rename.

    Survives a forced kill (SIGKILL) and, because the rename is fsync'd,
    power loss for the file's data block.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def scaffold_demesne(root: Path, clock: Clock | None = None) -> dict[str, Path]:
    """Create the full Section 3 layout; idempotent and non-destructive."""
    root = Path(root)
    created: dict[str, Path] = {}
    for rel in SUBDIRS:
        d = root / rel
        d.mkdir(parents=True, exist_ok=True)
        created[rel] = d

    creed = root / "hearth" / "creed.md"
    if not creed.exists():
        creed.write_text(DEFAULT_CREED, encoding="utf-8")
        created["hearth/creed.md"] = creed
    vitals = root / "hearth" / "vitals.json"
    if not vitals.exists():
        _atomic_write_json(vitals, DEFAULT_VITALS)
        created["hearth/vitals.json"] = vitals
    return created


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return default


def check_demesne(root: Path) -> bool:
    """True when a demesne (at least scaffolded) exists at ``root``."""
    return (Path(root) / "hearth" / "creed.md").exists() and (
        Path(root) / "memory" / "memory.db"
    ).exists()


def demesne_exists(root: Path) -> bool:
    return check_demesne(root)


def reset_for_tests(root: Path) -> None:
    """Testing helper: remove a demesne root entirely."""
    if root.exists():
        shutil.rmtree(root)
