"""Tamper-evident local audit trail and serialized file replacement for VIGIL."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AuditConflictError(RuntimeError):
    """Raised when another writer changed a file during a VIGIL edit."""


def sha256(data: bytes) -> str:
    """Return a stable content fingerprint without storing file contents."""
    return hashlib.sha256(data).hexdigest()


class AuditTrail:
    """Append-only audit events and per-target locks for unrestricted VIGIL edits.

    The class does not restrict which paths VIGIL may edit. It only serializes
    edits made by VIGIL, detects an intervening external write, keeps a local
    backup, replaces files atomically, and records hashes instead of contents.
    """

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / "hearth" / "audit"
        self.events_path = self.root / "events.jsonl"
        self.backups_root = self.root / "backups"
        self.instance_id = os.environ.get("VIGIL_INSTANCE_ID") or f"pid-{os.getpid()}"

    def record(self, event: str, **fields: Any) -> dict[str, Any]:
        """Append one fsync'd JSONL event and return it."""
        self.root.mkdir(parents=True, exist_ok=True)
        row = {
            "at": datetime.now(UTC).isoformat(),
            "event": event,
            "instance_id": self.instance_id,
            "pid": os.getpid(),
            "workspace": str(self.workspace),
            **fields,
        }
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return row

    @contextmanager
    def target_lock(self, target: Path) -> Iterator[None]:
        """Serialize VIGIL processes that attempt to replace the same target."""
        lock_root = Path(tempfile.gettempdir()) / "vigil-target-locks"
        lock_root.mkdir(parents=True, exist_ok=True)
        token = hashlib.sha256(str(target.resolve()).encode("utf-8")).hexdigest()
        lock_path = lock_root / f"{token}.lock"
        with lock_path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def replace_if_unchanged(
        self,
        target: Path,
        before: bytes,
        after: bytes,
        *,
        operation: str,
    ) -> None:
        """Atomically replace target only if no writer changed it after reading."""
        target = Path(target).resolve()
        before_hash = sha256(before)
        after_hash = sha256(after)
        with self.target_lock(target):
            current = target.read_bytes() if target.exists() else b""
            current_hash = sha256(current)
            if current_hash != before_hash:
                self.record(
                    "file_edit_conflict",
                    operation=operation,
                    target=str(target),
                    expected_before_sha256=before_hash,
                    observed_sha256=current_hash,
                )
                raise AuditConflictError(
                    f"concurrent modification detected for {target}; VIGIL did not overwrite it"
                )

            self.backups_root.mkdir(parents=True, exist_ok=True)
            backup = None
            if target.exists():
                stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                backup = self.backups_root / f"{target.name}.{stamp}.{before_hash[:12]}.bak"
                backup.write_bytes(before)
                with backup.open("rb") as handle:
                    os.fsync(handle.fileno())

            self.record(
                "file_edit_started",
                operation=operation,
                target=str(target),
                before_sha256=before_hash,
                after_sha256=after_hash,
                backup=str(backup) if backup else None,
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, stage_name = tempfile.mkstemp(prefix=f".{target.name}.vigil-", dir=target.parent)
            stage = Path(stage_name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(after)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(stage, target)
                observed = target.read_bytes()
                observed_hash = sha256(observed)
                if observed_hash != after_hash:
                    self.record(
                        "file_edit_verification_failed",
                        operation=operation,
                        target=str(target),
                        expected_after_sha256=after_hash,
                        observed_sha256=observed_hash,
                    )
                    raise AuditConflictError(f"post-write verification failed for {target}")
                self.record(
                    "file_edit_completed",
                    operation=operation,
                    target=str(target),
                    before_sha256=before_hash,
                    after_sha256=after_hash,
                    backup=str(backup) if backup else None,
                )
            finally:
                stage.unlink(missing_ok=True)

    def restore_backup(self, backup: Path, target: Path) -> None:
        """Restore an audited backup while still detecting a concurrent change."""
        before = Path(target).read_bytes() if Path(target).exists() else b""
        self.replace_if_unchanged(target, before, Path(backup).read_bytes(), operation="restore_backup")
