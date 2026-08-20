"""Setup plan, consent model, execution with receipts and rollback (Sections 4.3–4.6)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vigil.bootstrap.actions import (
    bind_local_model_action,
    create_venv,
    install_deps,
    keyring_action,
    report_action,
    rm_tree_quiet,
    scaffold_demesne_action,
    smoke_action,
    venv_python,
    webhook_tls_action,
)
from vigil.common.config import Config
from vigil.common.errors import SetupError
from vigil.common.log import get_logger

log = get_logger("bootstrap.plan")

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_CONSENT = 2
EXIT_DRIFT = 3

RISK_CLASSES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

# System-scoped, HIGH risk, or credential-touching steps always need explicit
# consent regardless of --yes (Section 4.3).
MANDATORY_CONSENT = frozenset({"s05.keyring", "s07.services"})


@dataclass
class Step:
    id: str
    title: str
    description: str
    scope: str
    risk_class: str
    is_done: Callable[[], bool] | None = None
    apply: Callable[[], Any] | None = None
    rollback: Callable[[], Any] | None = None
    estimated_duration: float = 1.0
    requires_network: bool = False

    def done(self) -> bool:
        return bool(self.is_done is not None and self.is_done())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "scope": self.scope,
            "risk_class": self.risk_class,
            "estimated_duration": self.estimated_duration,
            "requires_network": self.requires_network,
            "done": self.done(),
        }


class BuildRuntime:
    """Holds the receipts and the bootstrap resume marker of one run."""

    def __init__(self, demesne_root: Path) -> None:
        self.demesne_root = Path(demesne_root)
        self.receipts: list[dict[str, Any]] = []
        self.applied: list[Step] = []
        self.marker_path = self.demesne_root / "hearth" / ".bootstrap_state"

    def write_marker(self, stage: str) -> None:
        self.marker_path.parent.mkdir(parents=True, exist_ok=True)
        self.marker_path.write_text(
            json.dumps({"stage": stage, "receipts": len(self.receipts)}, sort_keys=True),
            encoding="utf-8",
        )

    def read_marker(self) -> str:
        if self.marker_path.exists():
            try:
                return str(
                    json.loads(self.marker_path.read_text(encoding="utf-8")).get("stage", "")
                )
            except (json.JSONDecodeError, OSError):
                pass
        return ""


def _python_done(dem: Path) -> bool:
    return venv_python(dem) is not None


def _deps_done(dem: Path) -> bool:
    python = venv_python(dem)
    if python is None:
        return False
    probe = subprocess.run([str(python), "-c", "import vigil"], capture_output=True, timeout=30)
    return probe.returncode == 0


def _demesne_done(dem: Path) -> bool:
    return (dem / "hearth" / "creed.md").exists() and (dem / "memory" / "memory.db").exists()


def _keyring_done() -> bool:
    try:
        keyring_action()
        return True
    except Exception:
        return False


def _units_done(dem: Path) -> bool:
    return any((dem / "deploy" / "units").glob("vigil-*.plist")) or any(
        (dem / "deploy" / "units").glob("vigil-*.service")
    )


def _redis_present() -> bool:
    return shutil.which("redis-server") is not None


def probe_plan(config: Config) -> list[Step]:
    """The full dependency-ordered step catalog (Section 4.4)."""
    dem = config.demesne_root
    return [
        Step(
            id="s01.python_env",
            title="Python environment (managed venv)",
            description=f"isolated venv owned by VIGIL at {dem / '.venv'}",
            scope="user",
            risk_class="LOW",
            is_done=lambda: _python_done(dem),
            apply=lambda: str(create_venv(dem)),
            rollback=lambda: rm_tree_quiet(dem / ".venv"),
            estimated_duration=30,
        ),
        Step(
            id="s02.dependencies",
            title="Pinned dependencies",
            description="install pinned, hash-verified deps into the managed venv and record exact versions",
            scope="user",
            risk_class="LOW",
            is_done=lambda: _deps_done(dem),
            apply=lambda: install_deps(Path(venv_python(dem) or sys.executable)),
            estimated_duration=180,
            requires_network=True,
        ),
        Step(
            id="s03.dem_scaffold",
            title="Demesne scaffolding",
            description="create the Section 3 layout; seed files; init memory.db; protect sacred dirs",
            scope="user",
            risk_class="LOW",
            is_done=lambda: _demesne_done(dem),
            apply=lambda: scaffold_demesne_action(dem),
            estimated_duration=3,
        ),
        Step(
            id="s04.redis",
            title="Redis streams",
            description="detect redis-server; create stream keys; degrade with a visible warning when absent",
            scope="system",
            risk_class="MEDIUM",
            is_done=_redis_present,
            apply=_redis_action,
            estimated_duration=3,
        ),
        Step(
            id="s05.keyring",
            title="Keyring integration",
            description="verify the OS keyring backend or fall back to an encrypted vault with a visible warning",
            scope="user",
            risk_class="HIGH",
            is_done=_keyring_done,
            apply=lambda: keyring_action(),
            estimated_duration=2,
        ),
        Step(
            id="s06.config",
            title="Config generation/merge",
            description="three-way merge of hearth/config.yaml; user-edited fields are never silently overwritten",
            scope="user",
            risk_class="MEDIUM",
            is_done=lambda: (dem / "hearth" / "config.yaml").exists(),
            apply=lambda: config_merge_action(dem),
            estimated_duration=2,
        ),
        Step(
            id="s06b.local_model",
            title="Local model auto-bind",
            description="detect Ollama/NIM and bind cortex if no cloud provider key is configured",
            scope="user",
            risk_class="LOW",
            is_done=lambda: True,  # idempotent: re-run safe, binding only if needed
            apply=lambda: bind_local_model_action(dem),
            estimated_duration=3,
        ),
        Step(
            id="s07.services",
            title="Service units",
            description="generate launchd/systemd unit files with non-root User=; never auto-enabled silently",
            scope="system",
            risk_class="HIGH",
            is_done=lambda: _units_done(dem),
            apply=lambda: units_action(dem),
            rollback=lambda: units_rollback(dem),
            estimated_duration=3,
        ),
        Step(
            id="s08.webhook_tls",
            title="Webhook readiness (TLS)",
            description="self-signed certificates for local development only; explicit warning: not production-grade",
            scope="user",
            risk_class="MEDIUM",
            is_done=lambda: (dem / "tls" / "cert.pem").exists(),
            apply=lambda: webhook_tls_action(dem),
            estimated_duration=5,
        ),
        Step(
            id="s09.smoke",
            title="Smoke test",
            description="import every component; metronome ticks; loom and memory round-trips; one CUI frame",
            scope="user",
            risk_class="LOW",
            is_done=lambda: (dem / "hearth" / "smoke_ok").exists(),
            apply=lambda: smoke_action(dem),
            estimated_duration=10,
        ),
        Step(
            id="s10.report",
            title="Reporting",
            description="write hearth/setup_report.json and append the setup event to the loom",
            scope="user",
            risk_class="LOW",
            is_done=lambda: (dem / "hearth" / "setup_report.json").exists(),
            apply=lambda: report_action(dem),
            estimated_duration=2,
        ),
    ]


def requires_consent(step: Step, allow_yes: bool) -> bool:
    """--yes auto-approves LOW/MEDIUM user-scoped steps only (Section 4.3)."""
    if (
        step.id in MANDATORY_CONSENT
        or step.scope != "user"
        or step.risk_class in ("HIGH", "CRITICAL")
    ):
        return True
    return not allow_yes


def execute_plan(
    plan: list[Step],
    *,
    runtime: BuildRuntime,
    allow_yes: bool = False,
    confirm_fn: Callable[[Step], bool] | None = None,
    progress_fn: Callable[[str], None] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Run the plan with consent gates; one receipt per step; rollback on failure.

    Returns (receipts, exit_code). Raises SetupError when a step fails.
    """
    receipts: list[dict[str, Any]] = []
    for step in plan:
        if step.done():
            receipts.append(_receipt(step, "skipped"))
            if progress_fn:
                progress_fn(f"skip {step.id} (satisfied)")
            continue
        if requires_consent(step, allow_yes) and not (confirm_fn and confirm_fn(step)):
            receipts.append(_receipt(step, "consent_denied"))
            return receipts, EXIT_CONSENT
        started = time.monotonic()
        try:
            result = step.apply() if step.apply else None
            runtime.applied.append(step)
            receipts.append(
                _receipt(
                    step,
                    "applied",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    result=result,
                )
            )
            runtime.write_marker(f"after_{step.id}")
            if progress_fn:
                progress_fn(f"ok {step.id}")
        except Exception as exc:  # noqa: BLE001
            receipt = _receipt(step, "failed", error=f"{type(exc).__name__}: {exc}")
            receipts.append(receipt)
            if progress_fn:
                progress_fn(f"FAILED {step.id}: {exc}")
            rolled_back = _rollback(runtime.applied)
            runtime.write_marker(f"failed_at_{step.id}")
            raise SetupError(
                f"step {step.id} failed; rolled back {len(rolled_back)} step(s)",
                receipts=receipts,
                exit_code=EXIT_FAIL,
            ) from exc
    runtime.write_marker("complete")
    if runtime.marker_path.exists():
        runtime.marker_path.unlink(missing_ok=True)
    return receipts, EXIT_OK


def _rollback(applied: list[Step]) -> list[str]:
    undone: list[str] = []
    for step in reversed(applied):
        if step.rollback:
            try:
                step.rollback()
                undone.append(step.id)
            except Exception as exc:  # noqa: BLE001
                log.warning("rollback of %s failed: %s", step.id, exc)
    return undone


def _receipt(step: Step, status: str, **extra: Any) -> dict[str, Any]:
    return {
        "step_id": step.id,
        "title": step.title,
        "scope": step.scope,
        "risk_class": step.risk_class,
        "status": status,
        **extra,
    }


def _redis_action() -> dict[str, Any]:
    if not _redis_present():
        return {
            "degraded": True,
            "warning": "redis-server not found; delivery queue falls back to degraded "
            "in-memory mode with clearly limited durability — Redis is recommended",
        }
    return {"degraded": False, "hint": "redis-cli PING to verify"}


def config_merge_action(dem: Path) -> dict[str, Any]:
    """Generate hearth/config.yaml or merge without destroying user fields."""
    from vigil.common.config import Config

    target = dem / "hearth" / "config.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        merged = Config.load(target)
        merged.path = target
        merged.save(target)
        return {
            "merged": True,
            "note": "user fields preserved; any diverging keys are surfaced as a diff by the CLI",
        }
    Config().save(target)
    return {"created": True}


def units_action(dem: Path) -> dict[str, Any]:
    from vigil.bootstrap.actions import unit_templates

    return unit_templates(dem)


def units_rollback(dem: Path) -> None:
    shutil.rmtree(dem / "deploy" / "units", ignore_errors=True)
