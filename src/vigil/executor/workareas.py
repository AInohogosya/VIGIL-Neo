"""Operator-managed sandbox work areas.

The host pins the executor's primary workspace (for example
``~/Desktop/VIGIL Coder``) through ``VIGIL_ACTION_WORKSPACE``.  This module lets
the operator manage *additional* work areas — and the mode of every area,
including the primary one — from the dashboard's permission settings:

* ``ro`` — the agent may read inside the area but every write is held.
* ``rw`` — the agent may create and modify files; a durable, scoped
  DelegationGrant is provisioned so PolicyEngine authorizes writes without a
  per-action operator approval.

Design rules:

* Every mutating call requires an explicit ``confirm=True`` from the caller;
  the HTTP layer maps that flag to the UI's confirmation dialog.
* Dangerous system locations (``/``, ``/System``, ``/etc``, the home directory
  itself, …) are refused before any state is touched, and re-validated when the
  JSON file is loaded so a hand-edited file cannot smuggle one in.
* Settings persist as JSON under ``<demesne>/hearth/work_areas.json`` and are
  applied to the live sandbox immediately, so the next tool run already sees
  the new boundaries.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vigil.common.demesne import atomic_write_text
from vigil.common.log import get_logger

log = get_logger("workareas")

VALID_MODES: tuple[str, ...] = ("ro", "rw")

GRANT_VALIDITY_DAYS = 365

# System locations that must never become work areas, together with everything
# beneath them.
DANGEROUS_TREES: tuple[Path, ...] = (
    Path("/System"),
    Path("/Library"),
    Path("/private"),
    Path("/usr"),
    Path("/bin"),
    Path("/sbin"),
    Path("/etc"),
    Path("/var"),
    Path("/opt"),
    Path("/boot"),
    Path("/dev"),
    Path("/proc"),
    Path("/sys"),
    Path("/Volumes"),
    Path("/net"),
    Path("/tmp"),
)

# Locations refused as an area themselves; dedicated subdirectories stay allowed
# (the primary workspace lives under the home directory, for example).
DANGEROUS_EXACT: tuple[Path, ...] = (
    Path("/"),
    Path.home(),
)

# Sensitive per-user locations even though their parent (home) is only refused
# exactly.
SENSITIVE_HOME_SUBDIRS: tuple[str, ...] = (
    ".ssh",
    ".gnupg",
    ".config",
    ".kube",
    ".aws",
)


class WorkAreaError(ValueError):
    """An invalid work-area request; the dashboard maps this to HTTP 400."""


class WorkAreaConfirmationError(WorkAreaError):
    """A mutation arrived without the operator's explicit confirmation."""


@dataclass(frozen=True, slots=True)
class WorkArea:
    """One registered work-area path with its permission level."""

    path: str
    mode: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "mode": self.mode}


def _resolved(raw: Any) -> Path:
    value = str(raw or "").strip()
    if not value:
        raise WorkAreaError("path is required")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise WorkAreaError(f"path must be absolute; got {value!r}")
    return candidate.resolve()


def _under_or_equal(target: Path, root: Path) -> bool:
    try:
        return target == root or target.is_relative_to(root)
    except OSError:  # pragma: no cover - unreadable parents stay forbidden
        return True


def validate_work_area(raw: Any) -> Path:
    """Return the resolved path, refusing dangerous system locations."""
    resolved = _resolved(raw)
    if any(resolved == exact for exact in DANGEROUS_EXACT):
        raise WorkAreaError(
            f"{resolved} is a protected system location and cannot be a work area"
        )
    for root in DANGEROUS_TREES:
        if _under_or_equal(resolved, root):
            raise WorkAreaError(
                f"{resolved} is a protected system location and cannot be a work area"
            )
    for name in SENSITIVE_HOME_SUBDIRS:
        sensitive = (Path.home() / name).resolve()
        if _under_or_equal(resolved, sensitive):
            raise WorkAreaError(
                f"{resolved} holds credentials and cannot be a work area"
            )
    return resolved


def normalize_mode(raw: Any) -> str:
    mode = str(raw or "").strip().lower()
    if mode not in VALID_MODES:
        raise WorkAreaError(f"mode must be one of {list(VALID_MODES)}; got {mode!r}")
    return mode


class WorkAreaManager:
    """Persistent registry of work areas; syncs the sandbox and grants."""

    def __init__(
        self,
        *,
        demesne_root: Path,
        executor: Any | None = None,
        store: Any | None = None,
        primary_workspace: Path | None = None,
        owner_id: str = "local-owner",
    ) -> None:
        self.path = Path(demesne_root) / "hearth" / "work_areas.json"
        self.executor = executor
        self.store = store
        self.primary = Path(primary_workspace).resolve() if primary_workspace else None
        self.owner_id = owner_id
        self._areas: dict[str, str] = {}
        self.load()

    # --- persistence ----------------------------------------------------------
    def load(self) -> None:
        self._areas = {}
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            log.exception("work area file %s is unreadable; starting empty", self.path)
            return
        entries = data.get("areas", []) if isinstance(data, dict) else []
        if not isinstance(entries, list):
            return
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                resolved = validate_work_area(entry.get("path"))
                mode = normalize_mode(entry.get("mode"))
            except WorkAreaError:
                log.warning("dropping invalid work area entry: %r", entry)
                continue
            self._areas[str(resolved)] = mode

    def save(self) -> None:
        payload = {
            "version": 1,
            "areas": [
                {"path": path, "mode": self._areas[path]}
                for path in sorted(self._areas)
            ],
        }
        atomic_write_text(self.path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

    # --- queries --------------------------------------------------------------
    def areas(self) -> list[dict[str, Any]]:
        result = [
            {"path": path, "mode": mode, "primary": self._is_primary(path)}
            for path, mode in sorted(self._areas.items())
        ]
        if self.primary is not None and str(self.primary) not in self._areas:
            result.append({"path": str(self.primary), "mode": "rw", "primary": True})
        return result

    def area_modes(self) -> tuple[tuple[str, str], ...]:
        """(path, mode) pairs for policy checks; includes the primary workspace."""
        modes = {str(self.primary): "rw"} if self.primary is not None else {}
        modes.update(self._areas)
        return tuple(sorted(modes.items()))

    def mode_for(self, target: Path) -> str | None:
        """The permission level governing ``target``, or ``None`` when outside."""
        target = Path(target).resolve()
        best: tuple[int, str] | None = None
        for path, mode in self.area_modes():
            candidate = Path(path)
            if target == candidate or target.is_relative_to(candidate):
                length = len(candidate.parts)
                if best is None or length > best[0]:
                    best = (length, mode)
        return best[1] if best else None

    def _is_primary(self, path: str) -> bool:
        return self.primary is not None and path == str(self.primary)

    # --- mutations (all require explicit operator confirmation) ---------------
    def add(self, raw_path: Any, mode: Any, *, confirm: bool) -> WorkArea:
        if not confirm:
            raise WorkAreaConfirmationError(
                "adding a work area requires explicit operator confirmation"
            )
        resolved = validate_work_area(raw_path)
        clean_mode = normalize_mode(mode)
        if self._is_primary(str(resolved)):
            raise WorkAreaError("the primary workspace is already registered")
        for existing in {**self._areas, **self._primary_map()}:
            candidate = Path(existing)
            if resolved == candidate or resolved.is_relative_to(candidate) or candidate.is_relative_to(resolved):
                raise WorkAreaError(
                    f"{resolved} overlaps the existing work area {existing}"
                )
        if str(resolved) in self._areas:
            raise WorkAreaError(f"{resolved} is already a registered work area")
        resolved.mkdir(parents=True, exist_ok=True)
        self._areas[str(resolved)] = clean_mode
        self.save()
        self.sync()
        return WorkArea(str(resolved), clean_mode)

    def set_mode(self, raw_path: Any, mode: Any, *, confirm: bool) -> WorkArea:
        if not confirm:
            raise WorkAreaConfirmationError(
                "changing a work area requires explicit operator confirmation"
            )
        resolved = _resolved(raw_path)
        key = str(resolved)
        current = self._areas.get(key) or self._primary_map().get(key)
        if current is None:
            raise WorkAreaError(f"{key} is not a registered work area")
        clean_mode = normalize_mode(mode)
        if clean_mode == current:
            return WorkArea(key, clean_mode)
        self._areas[key] = clean_mode
        self.save()
        self.sync()
        return WorkArea(key, clean_mode)

    def remove(self, raw_path: Any, *, confirm: bool) -> WorkArea:
        if not confirm:
            raise WorkAreaConfirmationError(
                "removing a work area requires explicit operator confirmation"
            )
        resolved = _resolved(raw_path)
        key = str(resolved)
        if self._is_primary(key):
            raise WorkAreaError(
                "the primary workspace is pinned by the host configuration "
                "(VIGIL_ACTION_WORKSPACE); launch VIGIL with a different workspace instead"
            )
        mode = self._areas.pop(key, None)
        if mode is None:
            raise WorkAreaError(f"{key} is not a registered work area")
        self.save()
        self.sync()
        return WorkArea(key, mode)

    # --- application ----------------------------------------------------------
    def apply_to_executor(self) -> None:
        if self.executor is None:
            return
        self.executor.set_work_areas(self.area_modes())

    def sync(self) -> list[str]:
        """Apply areas to the sandbox and reconcile delegation grants."""
        self.apply_to_executor()
        if self.store is None:
            return []
        from vigil.agent.models import ApprovalMode, DelegationGrant, Effect

        now = datetime.now(UTC)
        touched: list[str] = []
        wanted: dict[str, tuple[str, str]] = {}
        for path, mode in self.area_modes():
            if mode == "rw":
                wanted[_grant_id(path, "edit")] = ("builtin.edit", path)
                wanted[_grant_id(path, "shell")] = ("builtin.shell", path)
        live_ids: set[str] = set()
        for grant_id, (capability, path) in wanted.items():
            existing = self.store.grant(grant_id)
            if existing is not None and existing.revoked_at is None:
                live_ids.add(grant_id)
                continue
            # A revoked row keeps its id, so a re-registered area needs a fresh
            # generation under a derived id.
            candidate, generation = grant_id, 1
            while self.store.grant(candidate) is not None:
                candidate = f"{grant_id}~{generation}"
                generation += 1
            self.store.create_grant(
                DelegationGrant(
                    id=candidate,
                    owner_id=self.owner_id,
                    capability_patterns=(capability,),
                    effects=(Effect.WRITE,),
                    target_scope=self._grant_scope(path),
                    visibility="private",
                    max_cost=100_000.0,
                    max_executions=1_000_000,
                    valid_from=now.isoformat(),
                    valid_until=(now + timedelta(days=GRANT_VALIDITY_DAYS)).isoformat(),
                    approval_mode=ApprovalMode.AUTOMATIC,
                )
            )
            live_ids.add(candidate)
            touched.append(candidate)
        for grant in self.store.grants_for_owner(self.owner_id):
            if not grant.id.startswith("workarea_") or grant.revoked_at is not None:
                continue
            if grant.id not in live_ids:
                self.store.revoke_grant(grant.id)
                touched.append(grant.id)
        return touched

    @staticmethod
    def _grant_scope(path: str) -> tuple[str, ...]:
        return (path, f"{path}/*", f"workspace:{path}")

    def _primary_map(self) -> dict[str, str]:
        return {str(self.primary): "rw"} if self.primary is not None else {}

    def ensure_primary(self) -> bool:
        """Register the host-pinned workspace so it stays visible and granted."""
        if self.primary is None or str(self.primary) in self._areas:
            return False
        self._areas[str(self.primary)] = "rw"
        self.save()
        self.sync()
        return True


def _grant_id(path: str, kind: str) -> str:
    digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]
    return f"workarea_{digest}_{kind}"


def build_snapshot(manager: WorkAreaManager) -> dict[str, Any]:
    """The GET/POST response payload describing the work-area settings."""
    return {
        "areas": manager.areas(),
        "valid_modes": list(VALID_MODES),
        "file": str(manager.path),
        "confirmation_required": True,
    }
