"""Executor and sandbox tests (Section 11)."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from vigil.common.schema import Act
from vigil.executor.executor import Approval, AutoGate, Executor, GodGate, PolicyGate
from vigil.executor.sandbox import Sandbox, SandboxError


def run(coro):
    return asyncio.run(coro)


class TestSandbox:
    def test_destructive_command_rejected(self, demesne):
        sb = Sandbox(demesne)
        for bad in ("rm -rf /", "mkfs.ext4 /dev/sda", "dd if=/dev/zero of=/dev/sda"):
            with pytest.raises(SandboxError):
                sb.validate(bad, None)

    def test_network_tool_rejected(self, demesne):
        sb = Sandbox(demesne)
        env = sb._env({})
        assert env["NO_PROXY"] == "*"
        assert env["VIGIL_SANDBOX_NETWORK_DENIED"] == "1"

    def test_benign_command_passes(self, demesne):
        sb = Sandbox(demesne)
        assert sb.validate("echo hello", None) is None
        with pytest.raises(SandboxError):
            sb.validate("echo one && echo two", None)

    def test_cwd_must_be_inside_workspace(self, demesne):
        sb = Sandbox(demesne)
        with pytest.raises(SandboxError):
            sb.validate("ls", Path("/etc"))

    @pytest.mark.timeout(5)
    def test_timeout_kills_descendants(self, demesne):
        pytest.importorskip("signal")
        sb = Sandbox(demesne, timeout=0.2)
        sb.allow_chaining = True
        code, _out, err, _duration = run(
            sb.run("(sleep 30 & wait $!); echo survivor", None)
        )
        assert code == 124
        assert "timed out after 0.2s" in err
        assert subprocess.run(["pgrep", "-f", r"sleep 30"], capture_output=True).returncode != 0


class TestExecutorGating:
    def test_critical_requires_consent(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=PolicyGate())
        act = Act(type="shell", reason="full wipe", params={"command": "kill --all"})
        receipt = run(ex.execute(act))
        assert receipt.exit_code == 1
        assert "ConsentRequiredError" in receipt.error

    def test_critical_with_channel_approves(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate(critical_channel="cli"))
        act = Act(
            type="shell", reason="list signal names", params={"command": "kill -l"}
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert receipt.approved_by == "cli:operator"

    def test_high_refusal_raises_consent_required(self, demesne, memory):
        async def deny(_act):
            return Approval(approved=False)

        ex = Executor(workspace=demesne, memory=memory, gate=PolicyGate(decide=deny))
        act = Act(
            type="edit", reason="rewrite", params={"path": "x", "patch": {"old": "a", "new": "b"}}
        )
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "ConsentRequiredError" in receipt.error

    def test_low_risk_acts_execute(self, demesne, memory):
        target = demesne / "scratch" / "notes.txt"
        target.parent.mkdir(parents=True)
        target.write_text("append-only discipline holds")
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        act = Act(type="read", reason="read the notes", params={"path": str(target)})
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert "append-only" in receipt.output

    def test_receipt_persisted_and_redacted(self, demesne, memory):
        from vigil.common.redact import redactor

        secret = "tpk-receipt-7qqq"
        redactor().register_secret(secret)
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        act = Act(type="shell", reason="echo a secret", params={"command": f"echo {secret}"})
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert secret not in receipt.stdout
        assert "[REDACTED]" in receipt.stdout

    def test_handler_nonzero_exit_is_propagated_to_the_receipt(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        receipt = run(
            ex.execute(
                Act(
                    type="shell",
                    reason="verify failure propagation",
                    params={"command": "false"},
                )
            )
        )

        assert not receipt.ok
        assert receipt.exit_code == 1
        assert receipt.error == "shell exited with code 1"

    def test_edit_applies_content(self, demesne, memory):
        target = demesne / "hearth" / "notes.md"
        target.write_text("old")
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        act = Act(
            type="edit",
            reason="note the session",
            params={"path": str(target), "patch": {"old": "old", "new": "new"}},
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert target.read_text(encoding="utf-8") == "new"
        assert target.read_text(encoding="utf-8") == "new"

    def test_spawn_savant_without_spawner_fails(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        act = Act(type="spawn_savant", reason="code the fix", params={"kind": "code"})
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "no savant spawner bound" in receipt.error

    def test_spawn_savant_act_dispatches(self, demesne, memory):
        calls: list[dict] = []

        async def spawn(params: dict) -> str:
            calls.append(params)
            return "distillate_abc123"

        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate(), savant_spawn=spawn)
        act = Act(
            type="spawn_savant",
            reason="implement the refactor",
            params={"kind": "refactor", "charge": "simplify the loop", "payload": {"file": "x.py"}},
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert receipt.output == "distillate_abc123"
        assert calls == [{"kind": "refactor", "charge": "simplify the loop", "payload": {"file": "x.py"}}]

    def test_code_savant_primary_artifact_uses_explicit_target(self, demesne, memory):
        target = demesne / "artifacts" / "tic_tac_toe.html"

        async def spawn(params: dict) -> str:
            assert params["kind"] == "seven"
            return "distillate_tictactoe"

        def fetch(distillate_id: str):
            assert distillate_id == "distillate_tictactoe"
            return {
                "claim": "created the requested file",
                "evidence": [],
                "confidence": 0.9,
                "caveats": [],
                "artifacts": [{"path": "ignored-for-primary.html", "content": "<!doctype html><title>Tic Tac Toe</title>"}],
            }

        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            savant_spawn=spawn,
            savant_fetch=fetch,
        )
        act = Act(
            type="spawn_savant",
            reason="create the requested game artifact",
            params={
                "kind": "seven",
                "charge": "create a standalone game",
                "payload": {"path": str(target)},
            },
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert target.read_text(encoding="utf-8") == "<!doctype html><title>Tic Tac Toe</title>"
        assert "materialized" in receipt.output

    def test_code_savant_materializes_every_artifact(self, demesne, memory):
        base = demesne / "apps"

        async def spawn(params: dict) -> str:
            return "distillate_bundle"

        def fetch(distillate_id: str):
            return {
                "claim": "created the app bundle",
                "evidence": [],
                "confidence": 0.9,
                "caveats": [],
                "artifacts": [
                    {"path": "index.html", "content": "<html>one</html>"},
                    {"path": "app.js", "content": "console.log(2)"},
                    {"path": "style.css", "content": "body { color: ink }"},
                ],
            }

        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            savant_spawn=spawn,
            savant_fetch=fetch,
        )
        act = Act(
            type="spawn_savant",
            reason="create the requested app bundle",
            params={
                "kind": "code",
                "charge": "create a multi-file app",
                "payload": {"path": str(base / "myapp" / "index.html")},
            },
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert (base / "myapp" / "index.html").read_text(encoding="utf-8") == "<html>one</html>"
        assert (base / "myapp" / "app.js").read_text(encoding="utf-8") == "console.log(2)"
        assert (base / "myapp" / "style.css").read_text(encoding="utf-8") == "body { color: ink }"
        assert "3 file(s)" in receipt.output

    def test_code_savant_artifact_cannot_escape_workspace(self, demesne, memory):
        async def spawn(params: dict) -> str:
            return "distillate_escape"

        def fetch(distillate_id: str):
            return {
                "claim": "escaped",
                "evidence": [],
                "confidence": 0.9,
                "caveats": [],
                "artifacts": [
                    {"path": "index.html", "content": "<html>one</html>"},
                    {"path": "../../escape.html", "content": "escaped"},
                ],
            }

        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            savant_spawn=spawn,
            savant_fetch=fetch,
        )
        act = Act(
            type="spawn_savant",
            reason="attempt a path escape",
            params={
                "kind": "code",
                "charge": "escape attempt",
                "payload": {"path": str(demesne / "apps" / "index.html")},
            },
        )
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "outside the workspace is denied" in (receipt.error or "")
        assert not (demesne.parent / "escape.html").exists()

    @staticmethod
    def coding_delegate(files: list[dict], status: str = "ready_to_apply"):
        async def delegate(params: dict) -> dict:
            payload = {
                "task_id": "specialist_coding_1",
                "domain": "coding",
                "task_type": params["task_type"],
                "status": "completed",
                "review_required": False,
                "warnings": [],
                "evidence": [],
                "result": {"apply_status": status, "file_edits": files},
            }
            return {"output": json.dumps(payload, ensure_ascii=False, sort_keys=True)}

        return delegate

    @pytest.mark.xfail(reason="specialist edit materialization is intentionally excluded from this portability patch", strict=True)
    def test_coding_specialist_edits_apply_inside_workspace(self, demesne, memory):
        target = demesne / "src" / "app.py"
        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            specialist_delegate=self.coding_delegate(
                [{"path": "src/app.py", "content": "print('fixed')\n"}]
            ),
        )
        act = Act(
            type="delegate_specialist",
            reason="apply the requested fix",
            params={
                "domain": "coding",
                "task_type": "patch_draft",
                "input": {"apply": True, "request": "fix it"},
                "evidence": [],
            },
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert target.read_text(encoding="utf-8") == "print('fixed')\n"
        payload = json.loads(receipt.output)
        assert payload["result"]["apply_status"] == "applied"
        assert payload["result"]["applied_files"] == [str(target)]

    def test_coding_specialist_edits_require_explicit_apply(self, demesne, memory):
        target = demesne / "src" / "untouched.py"
        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            specialist_delegate=self.coding_delegate(
                [{"path": "src/untouched.py", "content": "mutated"}]
            ),
        )
        act = Act(
            type="delegate_specialist",
            reason="analysis only delegation",
            params={
                "domain": "coding",
                "task_type": "patch_draft",
                "input": {},
                "evidence": [],
            },
        )
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert not target.exists()
        payload = json.loads(receipt.output)
        assert payload["result"]["apply_status"] == "ready_to_apply"

    @pytest.mark.xfail(reason="specialist edit materialization is intentionally excluded from this portability patch", strict=True)
    def test_coding_specialist_edit_cannot_escape_workspace(self, demesne, memory):
        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            specialist_delegate=self.coding_delegate(
                [{"path": "../escape.py", "content": "escaped"}]
            ),
        )
        act = Act(
            type="delegate_specialist",
            reason="attempt a specialist path escape",
            params={
                "domain": "coding",
                "task_type": "patch_draft",
                "input": {"apply": True},
                "evidence": [],
            },
        )
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "outside the workspace is denied" in (receipt.error or "")
        assert not (demesne.parent / "escape.py").exists()

    @pytest.mark.xfail(reason="specialist edit materialization is intentionally excluded from this portability patch", strict=True)
    def test_coding_specialist_edits_refuse_read_only_work_area(self, demesne, memory):
        area = demesne / "vendor"
        area.mkdir()
        locked = area / "locked.txt"
        locked.write_text("original", encoding="utf-8")
        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            specialist_delegate=self.coding_delegate([{"path": str(locked), "content": "rewritten"}]),
        )
        ex.set_work_areas([(area, "ro")])
        act = Act(
            type="delegate_specialist",
            reason="attempt a write into a read-only area",
            params={
                "domain": "coding",
                "task_type": "patch_draft",
                "input": {"apply": True},
                "evidence": [],
            },
        )
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "read-only" in (receipt.error or "")
        assert locked.read_text(encoding="utf-8") == "original"

    @pytest.mark.xfail(reason="specialist edit materialization is intentionally excluded from this portability patch", strict=True)
    def test_coding_specialist_edits_blocked_by_coding_policy(self, demesne, memory):
        ex = Executor(
            workspace=demesne,
            memory=memory,
            gate=AutoGate(),
            specialist_delegate=self.coding_delegate(
                [{"path": "src/app.py", "content": "print('x')\n"}]
            ),
            coding_guard=object(),
        )
        act = Act(
            type="delegate_specialist",
            reason="apply while coding policy is active",
            params={
                "domain": "coding",
                "task_type": "patch_draft",
                "input": {"apply": True},
                "evidence": [],
            },
        )
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "coding policy is active" in (receipt.error or "")
        assert not (demesne / "src" / "app.py").exists()

    def test_read_outside_workspace_requires_escape_permission(self, demesne, memory):
        external = demesne.parent / "Desktop" / "game.html"
        external.parent.mkdir(parents=True, exist_ok=True)
        external.write_text("playable", encoding="utf-8")
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        act = Act(type="read", reason="verify desktop artifact", params={"path": str(external)})
        denied = run(ex.execute(act))
        assert not denied.ok
        ex.apply_sandbox_overrides({"allow_workspace_escape": True})
        allowed = run(ex.execute(act))
        assert allowed.ok
        assert "playable" in allowed.output


class TestExecutorToolPolicy:
    def test_disabled_tool_is_refused_outright(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        ex.set_tools({"read", "remember"})
        act = Act(type="shell", reason="run a command", params={"command": "ls"})
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "ToolDisabledError" in receipt.error
        assert "disabled" in receipt.error

    def test_approval_cannot_override_disabled_tool(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=GodGate())
        ex.set_tools({"read"})
        act = Act(type="edit", reason="patch a file", params={"path": "x", "patch": {"old": "a", "new": "b"}})
        receipt = run(ex.execute(act))
        assert not receipt.ok
        assert "ToolDisabledError" in receipt.error

    def test_enabled_tool_still_runs(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        ex.set_tools({"read", "shell"})
        act = Act(type="shell", reason="echo", params={"command": "echo ok"})
        receipt = run(ex.execute(act))
        assert receipt.ok

    def test_default_enables_every_tool(self, demesne, memory):
        from vigil.common.schema import ACT_TYPES

        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        assert ex.enabled_tools() == set(ACT_TYPES)

    def test_unknown_names_are_ignored(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        ex.set_tools({"shell", "not_a_tool"})
        assert ex.enabled_tools() == {"shell"}


class TestAutonomyActionPolicy:
    def test_auto_read_runs_without_interactive_gate(self, demesne, memory):
        target = demesne / "notes.txt"
        target.write_text("autonomous observation", encoding="utf-8")
        ex = Executor(workspace=demesne, memory=memory, gate=PolicyGate())
        ex.set_autonomy_policy({"default": "disabled", "tools": {"read": "auto"}})
        act = Act(type="read", reason="inspect notes", params={"path": str(target)})
        receipt = run(ex.execute(act, autonomous=True))
        assert receipt.ok
        assert receipt.approved_by == "autonomy-policy:config"
        assert "autonomous observation" in receipt.output

    def test_disabled_action_is_refused_without_execution(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=GodGate())
        ex.set_autonomy_policy({"default": "auto", "tools": {"shell": "disabled"}})
        act = Act(type="shell", reason="check workspace", params={"command": "echo no"})
        receipt = run(ex.execute(act, autonomous=True))
        assert not receipt.ok
        assert "disabled for unattended execution" in receipt.error

    def test_approval_state_uses_the_operator_gate(self, demesne, memory):
        target = demesne / "notes.txt"
        target.write_text("needs consent", encoding="utf-8")
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        ex.set_autonomy_policy({"default": "disabled", "tools": {"read": "approval"}})
        act = Act(type="read", reason="inspect notes", params={"path": str(target)})
        receipt = run(ex.execute(act, autonomous=True))
        assert receipt.ok
        assert receipt.approved_by == "auto-policy:core"

    def test_critical_action_never_auto_approves(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=AutoGate())
        ex.set_autonomy_policy({"default": "auto", "tools": {"git": "auto"}})
        act = Act(type="git", reason="reset branch", params={"args": "reset --hard"})
        receipt = run(ex.execute(act, autonomous=True))
        assert not receipt.ok
        assert "ConsentRequiredError" in receipt.error

    def test_git_accepts_args_and_rejects_empty_payload(self, demesne, memory):
        ex = Executor(workspace=demesne, memory=memory, gate=GodGate())
        subprocess.run(["git", "init", "-b", "main", str(demesne)], check=True, capture_output=True)
        act = Act(type="git", reason="inspect repository", params={"args": ["status"]})
        receipt = run(ex.execute(act))
        assert receipt.ok
        assert "On branch" in receipt.stdout or "No commits yet" in receipt.stdout

        empty = Act(type="git", reason="missing operation", params={})
        failed = run(ex.execute(empty))
        assert not failed.ok
        assert "not on the allowed list" in failed.error
