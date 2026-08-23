"""Act execution: sandboxing, risk classes, approval gates, receipts (Section 11)."""

from __future__ import annotations

import asyncio
import contextlib
import re
import subprocess
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vigil.common.errors import ConsentRequiredError, RestraintError, ToolDisabledError
from vigil.common.log import get_logger
from vigil.common.memorydb import MemoryStore
from vigil.common.naming import new_id
from vigil.common.redact import redact
from vigil.common.schema import Act, PermissionMode, Receipt
from vigil.executor.audit import AuditTrail
from vigil.executor.sandbox import Sandbox, apply_edit
from vigil.executor.tools import normalize_tools

log = get_logger("executor")

_SANDBOX_DEFAULTS: dict[str, Any] = {
    "timeout_seconds": 30.0,
    "network_deny": True,
    "allow_destructive": False,
    "allow_chaining": False,
    "allow_workspace_escape": False,
}


def _build_sandbox(workspace: Path, overrides: dict[str, Any]) -> Sandbox:
    cfg = {**_SANDBOX_DEFAULTS, **overrides}
    sandbox = Sandbox(
        workspace,
        timeout=float(cfg.get("timeout_seconds", 30.0)),
        network_deny=bool(cfg.get("network_deny", True)),
    )
    sandbox.apply_overrides(cfg)
    return sandbox


RISK_OF_ACT: dict[str, str] = {
    "read": "LOW",
    "remember": "LOW",
    "schedule": "LOW",
    "sleep": "LOW",
    "speak": "MEDIUM",
    "withhold_reply": "LOW",
    "draft_letter": "MEDIUM",
    "spawn_savant": "MEDIUM",
    "delegate_specialist": "MEDIUM",
    "spawn_deed": "MEDIUM",
    "shell": "HIGH",
    "edit": "HIGH",
    "coding_edit": "HIGH",
    "coding_test": "HIGH",
    "git": "HIGH",
    "kill": "CRITICAL",
}

CRITICAL_PATTERNS = (
    "creed.md",
    "providers.json",
    "config.yaml",
    "keyring",
    "--force",
    "hard reset",
    "--hard",
)
# Process termination via a shell command is just as irreversible as the
# dedicated ``kill`` act.  Keep it out of the generic HIGH-risk bucket so a
# model cannot bypass the named-channel consent path by spelling it as shell.
_CRITICAL_SHELL_KILL = re.compile(r"(?:^|[;&|]\s*)kill(?:all)?\b", re.IGNORECASE)
AUTONOMY_ACTION_STATES = frozenset({"auto", "approval", "disabled"})

GIT_ALLOWED = frozenset(
    {"status", "log", "add", "commit", "branch", "worktree", "merge", "diff", "show"}
)


@dataclass(slots=True)
class Approval:
    approved: bool
    channel: str = ""
    by: str = ""


class ApprovalGate(ABC):
    """Approval authority for HIGH and CRITICAL acts.

    CRITICAL is a hard gate: no callable path exists without an explicit
    `critical_decide` that signals operator consent through a named channel.
    """

    @abstractmethod
    async def request(self, act: Act, risk: str) -> Approval: ...


class PolicyGate(ApprovalGate):
    """Default gate: HIGH via decide callback, CRITICAL via a separate channel."""

    def __init__(
        self,
        decide: Callable[[Act], Awaitable[Approval]] | None = None,
        critical_decide: Callable[[Act], Awaitable[Approval]] | None = None,
    ) -> None:
        self._decide = decide or (lambda act: _deny(act, "HIGH"))
        self._critical = critical_decide or (lambda act: _deny(act, "CRITICAL"))

    async def request(self, act: Act, risk: str) -> Approval:
        if risk == "CRITICAL":
            approval = await self._critical(act)
            if not approval.approved or not approval.channel:
                raise ConsentRequiredError(
                    f"CRITICAL act {act.type} refused: explicit operator confirmation via a named channel is mandatory"
                )
        else:
            approval = await self._decide(act)
            if not approval.approved:
                raise ConsentRequiredError(
                    f"act {act.type} (HIGH risk) refused: awaiting operator approval"
                )
        return approval


async def _deny(act: Act, risk: str) -> Approval:  # pragma: no cover - default deny
    return Approval(approved=False)


class AutoGate(PolicyGate):
    """Test/integration gate: HIGH acts auto-approved, CRITICAL only via channel."""

    def __init__(self, critical_channel: str | None = None) -> None:
        async def _decide(act: Act) -> Approval:
            return Approval(approved=True, channel="auto-policy", by="core")

        async def _critical(act: Act) -> Approval:
            if critical_channel:
                return Approval(approved=True, channel=critical_channel, by="operator")
            return Approval(approved=False)

        super().__init__(decide=_decide, critical_decide=_critical)


class GodGate(ApprovalGate):
    """God mode: all acts are approved without operator consent.
    Receipts record approved_by=god_gate.
    """

    async def request(self, act: Act, risk: str) -> Approval:
        return Approval(approved=True, channel="god_gate", by="operator")


class DeedRegistry:
    """Registry of background deeds so `kill` can reach them."""

    def __init__(self) -> None:
        self._deeds: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def register(self, deed_id: str, coro: Awaitable[None]) -> None:
        async with self._lock:
            task: asyncio.Task = asyncio.create_task(coro, name=f"deed_{deed_id}")  # type: ignore[arg-type]
            self._deeds[deed_id] = task

    async def kill(self, deed_id: str) -> bool:
        async with self._lock:
            task = self._deeds.pop(deed_id, None)
        if task is None:
            return False
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return True

    def active(self) -> dict[str, bool]:
        return {k: not t.done() for k, t in self._deeds.items()}


class Executor:
    """Dispatch acts under the sandbox and persist receipts.

    A providing effects are injected (savant spawner, speak sink, letter sink,
    git repo path) so the executor is fully testable offline.
    """

    def __init__(
        self,
        *,
        workspace: Path,
        memory: MemoryStore,
        gate: ApprovalGate | None = None,
        sandbox: Sandbox | None = None,
        repo: Path | None = None,
        savant_spawn: Callable[[dict], Awaitable[str]] | None = None,
        savant_fetch: Callable[[str], dict[str, Any] | None] | None = None,
        specialist_delegate: Callable[[dict], Awaitable[dict]] | None = None,
        speak_sink: Callable[[dict], Awaitable[str]] | None = None,
        letter_sink: Callable[[dict], Awaitable[str]] | None = None,
        sleep_request: Callable[[str], bool] | None = None,
        coding_guard: Any | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.memory = memory
        self.gate = gate or PolicyGate()
        self.sandbox = sandbox or Sandbox(self.workspace)
        self.audit = AuditTrail(self.workspace)
        self.repo = Path(repo).resolve() if repo else self.workspace
        self.deeds = DeedRegistry()
        self._savant_spawn = savant_spawn
        self._savant_fetch = savant_fetch
        self._specialist_delegate = specialist_delegate
        self._speak_sink = speak_sink
        self._letter_sink = letter_sink
        self._sleep_request = sleep_request
        self._coding_guard = coding_guard
        self._current_mode: str = "policy"
        self._sandbox_overrides: dict[str, Any] = {}
        self._work_areas: tuple[tuple[Path, str], ...] = ()
        self._enabled_tools: set[str] = normalize_tools(None)
        self._autonomy_policy: dict[str, Any] = {"default": "approval", "tools": {}}

    def set_tools(self, enabled: set[str] | list[str] | None) -> None:
        """Restrict which act types the executor may dispatch.

        ``None`` keeps every tool enabled. Unknown names are ignored, so a
        config written for an older build cannot silently disable a tool.
        """
        self._enabled_tools = normalize_tools(enabled)

    def enabled_tools(self) -> set[str]:
        return set(self._enabled_tools)

    def set_autonomy_policy(self, policy: dict[str, Any] | None) -> None:
        """Set per-tool behaviour for actions created without a user prompt."""
        policy = policy or {}
        default = str(policy.get("default", "approval"))
        tools = policy.get("tools", {})
        if default not in AUTONOMY_ACTION_STATES or not isinstance(tools, dict):
            raise ValueError("invalid autonomy action policy")
        normalized = {str(name): str(state) for name, state in tools.items()}
        if any(state not in AUTONOMY_ACTION_STATES for state in normalized.values()):
            raise ValueError("invalid autonomy action policy state")
        self._autonomy_policy = {"default": default, "tools": normalized}

    def autonomy_policy(self) -> dict[str, Any]:
        return {
            "default": str(self._autonomy_policy["default"]),
            "tools": dict(self._autonomy_policy["tools"]),
        }

    def autonomy_action_state(self, act: Act) -> str:
        state = str(
            self._autonomy_policy["tools"].get(
                act.type, self._autonomy_policy["default"]
            )
        )
        # Critical operations always retain explicit human approval, even when
        # the configuration accidentally or intentionally requests auto mode.
        if self.risk_of(act) == "CRITICAL" and state == "auto":
            return "approval"
        return state

    def set_mode(self, mode: str) -> None:
        if mode not in PermissionMode._value2member_map_:
            raise ValueError(
                f"permission_mode must be one of {sorted(PermissionMode._value2member_map_)}; "
                f"got {mode!r}"
            )
        self._current_mode = mode
        if mode == "god":
            self.gate = GodGate()
        elif mode == "auto":
            self.gate = AutoGate()
        else:
            self.gate = PolicyGate()

    def current_mode(self) -> str:
        return self._current_mode

    def bind_sleep_request(self, callback: Callable[[str], bool]) -> None:
        """Bind the Core callback used by the cortex's ``sleep`` act."""
        self._sleep_request = callback

    def bind_coding_guard(self, guard: Any) -> None:
        """Bind the manifest validator for first-class coding actions."""
        self._coding_guard = guard

    def apply_sandbox_overrides(self, overrides: dict[str, Any]) -> None:
        self._sandbox_overrides = overrides
        self.sandbox = _build_sandbox(self.workspace, overrides)
        self.sandbox.set_work_areas(self._work_areas)

    def set_work_areas(self, areas: Any) -> None:
        """Adopt operator-managed work areas: (path, "ro"|"rw") pairs.

        Registered areas extend sandbox confinement beyond the primary
        workspace; ``ro`` areas additionally refuse writes.
        """
        clean: list[tuple[Path, str]] = []
        for entry in areas or ():
            path, mode = entry
            clean.append((Path(path).resolve(), str(mode)))
        self._work_areas = tuple(clean)
        self.sandbox.set_work_areas(self._work_areas)

    def work_areas(self) -> tuple[tuple[Path, str], ...]:
        return tuple(self._work_areas)

    def area_mode_for(self, target: Path) -> str | None:
        """The registered area mode governing ``target`` ("ro"/"rw"), if any."""
        try:
            resolved = Path(target).resolve()
        except OSError:
            return None
        best: tuple[int, str] | None = None
        for path, mode in self._work_areas:
            if resolved == path or resolved.is_relative_to(path):
                length = len(path.parts)
                if best is None or length > best[0]:
                    best = (length, mode)
        return best[1] if best else None

    def risk_of(self, act: Act) -> str:
        risk = RISK_OF_ACT.get(act.type, "HIGH")
        if risk != "CRITICAL":
            blob = f"{act.type} {act.params}".lower()
            command = str(act.params.get("command", "")) if act.type == "shell" else ""
            if any(pat.lower() in blob for pat in CRITICAL_PATTERNS) or _CRITICAL_SHELL_KILL.search(command):
                return "CRITICAL"
        return risk

    def _enforce_coding_channel(self, act: Act) -> None:
        """Keep code-affecting work inside the manifest-bound coding actions."""
        if self._coding_guard is None:
            return
        if act.type in {"edit", "shell"}:
            raise PermissionError(
                "coding policy is active; use coding_edit for changes and coding_test for declared verification commands"
            )
        if act.type == "git":
            operation = str(act.params.get("op") or act.params.get("command") or "").strip().split(maxsplit=1)[0]
            if operation not in {"status", "log", "diff", "show"}:
                raise PermissionError("coding policy is active; generic Git writes are not permitted")
        if act.type == "spawn_savant" and str(act.params.get("kind", "")).strip().lower() in {"code", "seven"}:
            raise PermissionError("coding policy is active; code artifacts must be applied through coding_edit")

    async def execute(
        self,
        act: Act,
        *,
        autonomous: bool = False,
        delegated_by: str | None = None,
    ) -> Receipt:
        """Run one act, gate it, and persist a receipt."""
        risk = self.risk_of(act)
        receipt = Receipt(receipt_id=new_id("rct"), act=act, exit_code=0, risk_class=risk)
        start = time.monotonic()
        self.audit.record(
            "act_started",
            receipt_id=receipt.receipt_id,
            act_type=act.type,
            risk_class=risk,
            reason=redact(act.reason)[:500],
            autonomous=autonomous,
        )
        try:
            if act.type not in self._enabled_tools and act.type != "withhold_reply":
                raise ToolDisabledError(
                    f"act type {act.type!r} is disabled by the operator tool policy"
                )
            self._enforce_coding_channel(act)
            autonomy_state = self.autonomy_action_state(act) if autonomous else "interactive"
            if autonomy_state == "disabled":
                raise ToolDisabledError(
                    f"act type {act.type!r} is disabled for unattended execution"
                )
            if act.type == "shell":
                self.sandbox.validate(
                    str(act.params.get("command", "")),
                    Path(act.params["cwd"]) if act.params.get("cwd") else None,
                )
            # A verified automatic DelegationGrant is passed only by the
            # governed orchestrator after PolicyEngine has matched capability,
            # effect, target, time window, and budget. It can satisfy the HIGH
            # risk confirmation for its narrow scope, but CRITICAL operations
            # always retain the named-channel gate.
            if delegated_by is not None and not delegated_by.startswith("governed-grant:"):
                raise PermissionError("invalid delegated execution provenance")
            requires_approval = risk == "CRITICAL" or (
                delegated_by is None and (risk == "HIGH" or (autonomous and autonomy_state == "approval"))
            )
            if requires_approval:
                approval = await self.gate.request(act, risk)
                receipt.approved_by = f"{approval.channel}:{approval.by}"
            elif delegated_by is not None:
                receipt.approved_by = delegated_by
            elif autonomous:
                receipt.approved_by = "autonomy-policy:config"
            handler = getattr(self, f"_do_{act.type}", None)
            if handler is None:
                raise ValueError(f"unsupported act type {act.type!r}")
            result = await handler(act.params)
            receipt.stdout = redact(str(result.get("stdout", "")))[:4000]
            receipt.output = redact(str(result.get("output", "")))[:4000]
            receipt.diff_hashes = result.get("diff_hashes", {})
            handler_exit_code = result.get("exit_code", 0)
            if isinstance(handler_exit_code, bool) or not isinstance(handler_exit_code, int):
                raise ValueError("act handler exit_code must be an integer")
            receipt.exit_code = handler_exit_code
            handler_error = str(result.get("error", "")).strip()
            if handler_error:
                receipt.error = redact(handler_error)[:500]
                if receipt.exit_code == 0:
                    receipt.exit_code = 1
            elif receipt.exit_code != 0:
                stderr = str(result.get("stderr", "")).strip()
                receipt.error = redact(stderr or f"{act.type} exited with code {receipt.exit_code}")[:500]
            # Sending an act must never stage or commit unrelated operator changes.
        except Exception as exc:  # noqa: BLE001 - receipts capture all failures
            receipt.exit_code = 1
            receipt.error = f"{type(exc).__name__}: {redact(str(exc))[:500]}"
        receipt.duration_ms = int((time.monotonic() - start) * 1000)
        try:
            self.memory.add_receipt(receipt.to_dict())
        except Exception:  # noqa: BLE001 - durable telemetry must not replay an external act
            log.exception("receipt persistence failed for %s", receipt.receipt_id)
        try:
            self.audit.record(
                "act_completed",
                receipt_id=receipt.receipt_id,
                act_type=act.type,
                risk_class=risk,
                exit_code=receipt.exit_code,
                duration_ms=receipt.duration_ms,
                error=receipt.error or None,
            )
        except Exception:  # noqa: BLE001 - audit failure must not change delivery outcome
            log.exception("audit persistence failed for %s", receipt.receipt_id)
        return receipt

    # --- handlers -----------------------------------------------------------
    async def _do_shell(self, params: dict) -> dict:
        cwd_value = str(params.get("cwd") or "").strip()
        if cwd_value.strip("/").lower() in {"", ".", "workspace", "current workspace", "path/to/current/workspace", "src"}:
            cwd = self.workspace
        else:
            requested = Path(cwd_value).expanduser()
            cwd = requested if requested.is_absolute() else self.workspace / requested
        command = str(params["command"])
        # Providers sometimes emit cwd="/" for read-only absolute-path queries.
        # Keep execution confined to the workspace while allowing the command's
        # explicit absolute path to be inspected; never broaden this for writes
        # or arbitrary working-directory changes.
        read_only_prefixes = ("find ", "ls ", "stat ", "wc ", "cat ", "pwd")
        if cwd == Path("/") and command.lstrip().startswith(read_only_prefixes):
            cwd = self.workspace
        if command.strip() == "build-vigil-forge.sh" or command.strip().endswith("/build-vigil-forge.sh"):
            recipe = Path("/Users/sasakikousei/Desktop/VIGIL-FORGE/build-vigil-forge.sh")
            if recipe.is_file():
                command = f"bash {recipe} {self.workspace}"

        exit_code, out, err, dur = await self.sandbox.run(
            command,
            cwd=cwd,
            timeout=float(params.get("timeout", 30)),
        )
        return {"stdout": out[:4000], "stderr": err[:4000], "exit_code": exit_code}

    async def _do_read(self, params: dict) -> dict:
        path = Path(params["path"]).expanduser()
        if not path.is_absolute():
            path = self.workspace / path
        path = path.resolve()
        inside_area = self.area_mode_for(path) is not None
        if (
            not path.is_relative_to(self.workspace.resolve())
            and not inside_area
            and not self.sandbox.allow_workspace_escape
        ):
            raise PermissionError("read outside the workspace is denied")
        return {"output": redact(path.read_text(encoding="utf-8"))[:8000]}

    async def _do_edit(self, params: dict) -> dict:
        requested = Path(params["path"]).expanduser()
        target = requested.resolve() if requested.is_absolute() else (self.workspace / requested).resolve()
        workspace = self.workspace
        area_mode = self.area_mode_for(target)
        if area_mode is not None:
            if area_mode != "rw":
                raise PermissionError(
                    f"work area {target} is read-only; the operator has not permitted writes"
                )
            # Registered areas confine edits to their own root so audit records
            # stay with the project they describe.
            for root, mode in self._work_areas:
                if mode == "rw" and (target == root or target.is_relative_to(root)):
                    workspace = root
                    break
        elif self.sandbox.allow_workspace_escape and target.is_absolute():
            # Full-control workspace escape remains scoped to the target parent.
            workspace = target.parent
        patch = params.get("patch") or ""
        if isinstance(patch, dict) and isinstance(patch.get("new"), dict) and isinstance(patch["new"].get("content"), str):
            patch = {**patch, "new": patch["new"]["content"]}
        if isinstance(patch, dict) and isinstance(patch.get("value"), str) and "new" not in patch:
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            patch = {"old": current, "new": current + ("\n" if current and not current.endswith("\n") else "") + patch["value"]}
        if isinstance(patch, str) and not patch.lstrip().startswith(("---", "@@")):
            old = target.read_text(encoding="utf-8") if target.exists() else ""
            patch = {"old": old, "new": patch}
        if isinstance(patch, dict) and not isinstance(patch.get("old", ""), str):
            patch = {**patch, "old": ""}

        if isinstance(patch, dict) and target.suffix in {".js", ".mjs", ".cjs"} and isinstance(patch.get("old"), str) and isinstance(patch.get("new"), str):
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            if patch["old"] and patch["old"] not in current:
                patch = {"old": current, "new": patch["new"]}

        if isinstance(patch, dict) and target.suffix in {".css", ".html"} and isinstance(patch.get("old"), str) and isinstance(patch.get("new"), str):
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            if patch["old"] and patch["old"] not in current:
                patch = {"old": current, "new": current + "\n" + patch["new"]}
        if isinstance(patch, dict) and target.suffix in {".js", ".mjs", ".cjs"} and not str(patch.get("old", "")):
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            patch = {"old": current, "new": str(patch.get("new", ""))}
        note = apply_edit(target, patch, workspace=workspace)
        return {"output": note or "patched OK"}
    async def _do_coding_edit(self, params: dict) -> dict:
        if self._coding_guard is None:
            raise PermissionError("coding capability is not configured")
        target = self._coding_guard.validate_edit(params)
        if not target.is_relative_to(self.workspace.resolve()):
            raise PermissionError("coding manifest workspace does not match executor workspace")
        return await self._do_edit({**params, "path": str(target)})

    async def _do_coding_test(self, params: dict) -> dict:
        if self._coding_guard is None:
            raise PermissionError("coding capability is not configured")
        workspace, argv, timeout = self._coding_guard.command_argv(params)
        if workspace != self.workspace.resolve():
            raise PermissionError("coding manifest workspace does not match executor workspace")
        exit_code, out, err, _duration = await self.sandbox.run_argv(argv, cwd=workspace, timeout=timeout)
        return {"stdout": out[:4000], "stderr": err[:4000], "exit_code": exit_code}

    async def _do_remember(self, params: dict) -> dict:
        node_id = self.memory.add_node(
            kind=params.get("kind", "fact"),
            name=params.get("name", params.get("title", "memory")),
            content=params.get("content", ""),
            salience=float(params.get("salience", 0.5)),
        )
        if params.get("link_to"):
            self.memory.add_edge(
                node_id, params["link_to"], params.get("link_kind", "improves"), 1.0
            )
        return {"output": f"node {node_id} remembered"}

    async def _do_schedule(self, params: dict) -> dict:
        due = str(params.get("due_at") or params.get("due") or "")
        self.memory.create_vow(new_id("vow"), params.get("context_key", ""), params["title"], due)
        return {"output": f"vow {params['title']} scheduled for {due}"}

    async def _do_speak(self, params: dict) -> dict:
        if self._speak_sink is None:
            return {"output": "no speak sink bound; message dropped to receipt only"}
        message_id = await self._speak_sink(params)
        return {"output": message_id}

    async def _do_withhold_reply(self, _params: dict) -> dict:
        """Record a deliberate per-message decision not to send a reply."""
        return {"output": "reply intentionally withheld"}

    async def _do_draft_letter(self, params: dict) -> dict:
        if self._letter_sink is None:
            return {"output": "no Threshold sink bound; letter held"}
        try:
            letter_id = await self._letter_sink(params)
            return {"output": letter_id}
        except RestraintError as exc:
            return {"error": f"Threshold refused: {exc}", "exit_code": 1}

    async def _do_git(self, params: dict) -> dict:
        raw = params.get("op") or params.get("args") or params.get("command")
        if isinstance(raw, list):
            args = [str(item) for item in raw]
        elif isinstance(raw, str):
            args = raw.split()
        else:
            args = []
        if not args or args[0] not in GIT_ALLOWED:
            raise ValueError(f"git op {args[0] if args else ''!r} is not on the allowed list")
        try:
            result = subprocess.run(
                ["git", "-C", str(self.repo), *args],
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.SubprocessError as exc:
            raise RuntimeError(redact(str(exc))[:300]) from exc
        if result.returncode not in (0, 1):
            raise RuntimeError(redact(result.stderr)[:300])
        return {
            "stdout": redact(result.stdout),
            "stderr": redact(result.stderr),
            "exit_code": result.returncode,
        }

    async def _do_spawn_deed(self, params: dict) -> dict:
        if not callable(params.get("run")):
            raise ValueError("spawn_deed requires a callable param 'run'")
        deed_id = new_id("deed")
        await self.deeds.register(deed_id, params["run"]())
        return {"deed_id": deed_id}

    async def _do_kill(self, params: dict) -> dict:
        killed = await self.deeds.kill(str(params.get("deed_id", "")))
        if not killed:
            return {"output": f"no active deed {params.get('deed_id')}"}
        return {"output": f"deed {params['deed_id']} terminated"}

    async def _do_delegate_specialist(self, params: dict) -> dict:
        if self._specialist_delegate is None:
            raise ValueError("no specialist delegation router bound")
        return await self._specialist_delegate(params)

    async def _do_spawn_savant(self, params: dict) -> dict:
        if self._savant_spawn is None:
            raise ValueError("no savant spawner bound")
        distillate_id = await self._savant_spawn(params)
        applied = self._materialize_savant_artifact(str(distillate_id), params)
        if applied is None:
            return {"output": distillate_id}
        return {"output": f"{distillate_id}; materialized {applied}"}

    def _materialize_savant_artifact(self, distillate_id: str, params: dict) -> str | None:
        """Apply every code artifact within the explicit action target's scope.

        The first artifact takes the explicitly requested target path; every
        further artifact is placed beside it using its declared relative name.
        All destinations must stay inside the workspace unless workspace escape
        is explicitly allowed.
        """
        kind = str(params.get("kind", "")).strip().lower()
        if kind == "seven":
            kind = "code"
        payload = params.get("payload")
        if kind != "code" or not isinstance(payload, dict) or self._savant_fetch is None:
            return None
        target_value = payload.get("path") or payload.get("target_path")
        if not isinstance(target_value, str) or not target_value.strip():
            return None
        distillate = self._savant_fetch(distillate_id) or {}
        artifacts = distillate.get("artifacts", [])
        if not isinstance(artifacts, list) or not artifacts:
            return None
        requested = Path(target_value).expanduser()
        target = requested.resolve() if requested.is_absolute() else (self.workspace / requested).resolve()
        if not target.is_relative_to(self.workspace.resolve()) and not self.sandbox.allow_workspace_escape:
            raise PermissionError("savant artifact target outside the workspace is denied")
        scope = target if target.is_dir() else target.parent
        applied: list[str] = []
        for index, artifact in enumerate(artifacts):
            if not isinstance(artifact, dict):
                continue
            content = artifact.get("content")
            if not isinstance(content, str) or not content:
                continue
            declared = str(artifact.get("path", "")).strip()
            if index == 0 and not target.is_dir():
                destination = target
            elif declared:
                candidate = Path(declared).expanduser()
                destination = (
                    candidate.resolve() if candidate.is_absolute() else (scope / candidate).resolve()
                )
            else:
                continue
            if not destination.is_relative_to(self.workspace.resolve()) and not self.sandbox.allow_workspace_escape:
                raise PermissionError("savant artifact target outside the workspace is denied")
            artifact_workspace = (
                destination.parent if self.sandbox.allow_workspace_escape else self.workspace
            )
            current = destination.read_text(encoding="utf-8") if destination.exists() else ""
            apply_edit(destination, {"old": current, "new": content}, workspace=artifact_workspace)
            applied.append(str(destination))
        if not applied:
            return None
        return f"{len(applied)} file(s): " + ", ".join(applied)

    async def _do_sleep(self, params: dict) -> dict:
        """Request a sleep cycle without blocking the current thought."""
        if self._sleep_request is None:
            raise ValueError("no sleep runner bound")
        reason = str(params.get("reason") or "cortex requested sleep")
        accepted = self._sleep_request(reason)
        if not accepted:
            return {"output": "sleep request ignored: no runner or cycle already active"}
        return {"output": "sleep cycle requested"}

    # --- glue ----------------------------------------------------------------
    async def _auto_commit(self, act: Act) -> None:
        try:
            subprocess.run(
                ["git", "-C", str(self.repo), "add", "-A"], capture_output=True, timeout=30
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.repo),
                    "commit",
                    "-m",
                    f"vigil: {act.type} — {redact(act.reason)[:120]}",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.SubprocessError as exc:
            log.warning("auto-commit failed: %s", exc)
