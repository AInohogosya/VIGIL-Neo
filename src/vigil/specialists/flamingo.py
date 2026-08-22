"""Adapter that runs Flamingo — the local browser agent — as a VIGIL specialist.

Flamingo keeps its own policy engine (domain rules, action approvals, secret
redaction) inside ``Flamingo/browser-agent``. This adapter invokes its CLI in
that project's virtual environment and returns the run receipt; it never
weakens Flamingo's safety controls. Sensitive actions are denied by Flamingo
itself because delegation is always non-interactive.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from vigil.specialists.models import SpecialistTask
from vigil.specialists.service import DomainExecutor

FLAMINGO_TIMEOUT_SECONDS = 600.0


class FlamingoAgentError(RuntimeError):
    """Raised when the Flamingo browser agent fails or returns an unusable receipt."""


def flamingo_home() -> Path:
    override = os.environ.get("VIGIL_FLAMINGO_HOME", "")
    if override.strip():
        return Path(override).expanduser().resolve()
    return (Path(__file__).resolve().parents[3] / "Flamingo" / "browser-agent").resolve()


def start_url_of(task: SpecialistTask) -> str:
    """Return the delegated start URL.

    The delegation contract historically said "a start url", so Cortex models
    send either ``start_url`` or ``url``; both are accepted.
    """
    value = task.input.get("url") or task.input.get("start_url") or ""
    return str(value).strip()


class FlamingoBrowserAgent:
    """Invoke the Flamingo CLI and normalize its receipt into a specialist output."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        timeout_seconds: float = FLAMINGO_TIMEOUT_SECONDS,
    ) -> None:
        self.home = (home or flamingo_home()).resolve()
        self.timeout_seconds = timeout_seconds

    def resolve_python(self) -> str:
        candidate = self.home / ".venv" / "bin" / "python"
        return str(candidate) if candidate.exists() else sys.executable

    def resolve_launch_options(self) -> list[str]:
        """Pick the planner and limits a delegated run needs.

        Delegated research tasks are natural-language briefs; Flamingo's
        default heuristic planner cannot execute them (it only follows URLs
        found in task text) and loops on scroll until the no-progress guard
        kills the run. Prefer an explicit config file that selects the remote
        LLM planner, then a standalone planner flag when an API key exists.
        """
        override = os.environ.get("VIGIL_FLAMINGO_CONFIG", "").strip()
        if override:
            candidate = Path(override).expanduser()
            if candidate.exists():
                return ["--config", str(candidate)]
        for name in ("vigil-delegate.yaml", "openrouter.yaml"):
            candidate = self.home / "config" / name
            if candidate.exists():
                return ["--config", str(candidate)]
        if os.environ.get("BROWSER_AGENT_API_KEY", "").strip():
            return ["--planner", "remote_llm"]
        return []

    def resolve_headless(self) -> bool:
        """Whether delegated runs hide the browser window.

        The window stays visible by default so the operator can watch the
        delegated browser work; set ``VIGIL_FLAMINGO_HEADLESS=1`` (true/yes/on)
        to run without a window.
        """
        raw = os.environ.get("VIGIL_FLAMINGO_HEADLESS", "").strip().lower()
        return raw in {"1", "true", "yes", "on"}

    def visibility_flag(self) -> str:
        return "--headless" if self.resolve_headless() else "--headed"

    async def __call__(self, task: SpecialistTask) -> dict[str, Any]:
        if task.task_type == "observe":
            return await self.observe(task)
        if task.task_type in ("extract", "run_task"):
            return await self.run_task(task)
        raise FlamingoAgentError(f"unsupported flamingo task type {task.task_type!r}")

    async def observe(self, task: SpecialistTask) -> dict[str, Any]:
        url = start_url_of(task)
        argv = [
            self.resolve_python(),
            "-m",
            "browser_agent",
            "observe",
            url,
            "--json",
            self.visibility_flag(),
            *self.resolve_launch_options(),
        ]
        stdout = await self._run_process(argv)
        observation = _parse_json_object(stdout)
        title = str(observation.get("title") or "")
        interactive = observation.get("interactive_elements")
        return {
            "agent": "flamingo",
            "status": "completed",
            "task_type": task.task_type,
            "url": url,
            "title": title,
            "interactive_element_count": len(interactive) if isinstance(interactive, list) else 0,
            "result": f"Observed {url}" + (f": {title}" if title else ""),
            "observation": observation,
        }

    async def run_task(self, task: SpecialistTask) -> dict[str, Any]:
        task_text = str(task.input.get("task", "")).strip()
        start_url = start_url_of(task)
        instruction = f'Go to {start_url} and then: {task_text}' if start_url else task_text
        argv = [
            self.resolve_python(),
            "-m",
            "browser_agent",
            "run",
            instruction,
            "--json",
            self.visibility_flag(),
            *self.resolve_launch_options(),
        ]
        for domain in task.input.get("allow_domains", []):
            argv.extend(["--allow", str(domain)])
        stdout = await self._run_process(argv)
        report = _parse_json_object(stdout)
        status = str(report.get("status") or "failed")
        facts = report.get("facts")
        questions = [
            str(question)
            for question in (report.get("human_questions") or [])
            if str(question).strip()
        ]
        result: dict[str, Any] = {
            "agent": "flamingo",
            "status": status,
            "task_type": task.task_type,
            "flamingo_task_id": report.get("task_id", ""),
            "steps": report.get("steps", 0),
            "duration_seconds": report.get("duration_seconds", 0.0),
            "url": start_url,
            "facts": facts if isinstance(facts, dict) else {},
        }
        if report.get("error"):
            result["error"] = str(report["error"])
        result["result"] = str(report.get("result") or report.get("error") or "")
        instructions = _user_action_instructions(result["result"], questions)
        if instructions:
            result["user_action_required"] = True
            result["user_action_instructions"] = instructions
        if status != "completed":
            result.setdefault("unknowns", [f"the browser run ended with status {status!r}"])
        return result

    async def _run_process(self, argv: list[str]) -> str:
        try:
            # stdin is detached: if the server was started from a terminal, an
            # inherited tty would let Flamingo's interactive approval /
            # ask_human / take-over prompts block forever on input nobody can
            # see. With no tty they resolve as non-interactive and are surfaced
            # in the receipt instead.
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(self.home),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise FlamingoAgentError(f"could not launch the Flamingo agent: {exc}") from exc
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), self.timeout_seconds)
        except TimeoutError as exc:
            process.kill()
            raise FlamingoAgentError(
                f"the Flamingo agent exceeded {self.timeout_seconds:.0f}s and was stopped"
            ) from exc
        if process.returncode not in (0, 1):
            detail = stderr.decode(errors="replace").strip()[-500:]
            raise FlamingoAgentError(f"the Flamingo agent exited with {process.returncode}: {detail}")
        return stdout.decode(errors="replace")


def default_flamingo_executors() -> dict[str, DomainExecutor]:
    """Domain executors keyed by domain; FlamingoBrowserAgent dispatches by task type."""
    return {"flamingo": FlamingoBrowserAgent()}


# Receipt text that means only a human can continue (sign-in walls, bot checks).
_HUMAN_GATE = re.compile(
    r"\b(log ?in|log ?on|sign ?in|sign ?on|password|credential|authenticate"
    r"|captcha|human verification|two[- ]factor|2fa|otp)\b",
    re.IGNORECASE,
)


def _user_action_instructions(result_text: str, questions: list[str]) -> list[str]:
    """Collect what only the user can do, from unanswered questions and gate words."""
    instructions = [f'The agent asked: "{question}"' for question in questions]
    if _HUMAN_GATE.search(result_text) and not any("asked" in item for item in instructions):
        instructions.append(f"The page requires human action: {result_text[:300]}")
    if not instructions:
        return []
    instructions.insert(0, "Only you can perform this step in your own browser or session.")
    return instructions


def _parse_json_object(text: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    stripped = text.strip()
    if not stripped:
        raise FlamingoAgentError("the Flamingo agent produced no output")
    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    # Tolerate progress noise before the final JSON object on stdout.
    for offset, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[offset:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise FlamingoAgentError("the Flamingo agent did not return a JSON object")
