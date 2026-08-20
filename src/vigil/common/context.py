"""VIGIL's running context: one JSON snapshot for restart continuity.

The context bundle lives at ``hearth/context.json``. It is written whenever
VIGIL persists (clean stop, sleep cycle, periodic tick checkpoint) and loaded
again on startup, so that context is never lost across restarts.

The Loom (``hearth/loom/loom.jsonl``) stays the authoritative, append-only
history; this file holds the *working* context: continuity state, vitals,
pending focus candidates, the active obsession and the conversation context
keys VIGIL was last engaged on.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vigil.common.demesne import atomic_write_text, load_json

CONTEXT_VERSION = "1"

CONTEXT_REL_PATH = "hearth/context.json"


def context_path(demesne_root: Path | str) -> Path:
    """Absolute path of the context bundle inside a demesne."""
    return Path(demesne_root) / CONTEXT_REL_PATH


def save_context(demesne_root: Path | str, payload: dict[str, Any]) -> Path:
    """Atomically write the context bundle to ``hearth/context.json``.

    ``payload`` must already carry a ``saved_at`` timestamp so the caller's
    clock governs ordering.
    """
    path = context_path(demesne_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    bundle = {"version": CONTEXT_VERSION, **payload}
    atomic_write_text(path, json.dumps(bundle, indent=2, sort_keys=True))
    return path


def load_context(demesne_root: Path | str) -> dict[str, Any]:
    """Read the context bundle; return ``{}`` when absent or corrupt."""
    return load_json(context_path(demesne_root), {})
