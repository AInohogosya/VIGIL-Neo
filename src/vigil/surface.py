"""Unified operator surfaces for VIGIL.

The CUI and localhost dashboard are views over one core when the dashboard is
opened from the CUI. This module owns surface lifecycle, not cognition.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from vigil.common.config import Config
from vigil.common.log import get_logger

log = get_logger("surface")


class SurfaceController:
    """Start a dashboard backed by an already-running CUI core."""

    def __init__(
        self,
        cfg: Config,
        core_runtime: Any,
        bridge: Any,
        *,
        lang: str = "en",
        host: str = "127.0.0.1",
        port: int = 8787,
    ) -> None:
        self._cfg = cfg
        self._core_runtime = core_runtime
        self._bridge = bridge
        self._lang = lang
        self._host = host
        self._port = port
        self._server: Any = None
        self._dashboard: Any = None
        self._url: str | None = None
        self._lock = threading.Lock()

    def ensure_dashboard(self) -> str:
        """Start localhost without constructing a second core loop."""
        with self._lock:
            if self._server is not None:
                return self._url or self._default_url()
            from vigil.web.runtime import WebRuntime
            from vigil.web.server import serve_in_background

            dashboard = WebRuntime.from_existing(
                self._cfg,
                self._core_runtime,
                bridge=self._bridge,
                lang=self._lang,
            )
            try:
                server, url = serve_in_background(dashboard, host=self._host, port=self._port)
            except OSError as exc:
                existing = self._existing_dashboard_url()
                if existing is not None:
                    log.info("reusing existing dashboard at %s", existing)
                    return existing
                raise RuntimeError(
                    f"could not bind the localhost dashboard on {self._host}:{self._port}"
                ) from exc
            self._dashboard = dashboard
            self._server = server
            self._url = url
            log.info("CUI dashboard online (capability withheld from logs)")
            return url

    def open_dashboard(self) -> str:
        """Ensure the shared dashboard is available and open it in a browser."""
        url = self.ensure_dashboard()
        webbrowser.open(url)
        return url

    def close(self) -> None:
        """Stop only the HTTP surface; the CUI remains responsible for the core."""
        with self._lock:
            if self._server is not None:
                self._server.shutdown()
                self._server.server_close()
            self._server = None
            self._dashboard = None
            self._url = None

    def theater_report(self) -> str:
        """Return Theater state as compact terminal telemetry."""
        if self._dashboard is not None:
            snapshot = self._dashboard.hub.snapshot()
            phase = snapshot.get("phase") or {}
            lines = [
                "THEATER / shared live core",
                f"phase      {phase.get('name', 'idle')} {phase.get('detail', '')}".rstrip(),
                f"sleep      {'yes' if snapshot.get('sleeping') else 'no'} {snapshot.get('sleep_stage', '')}".rstrip(),
                f"active llm {len(snapshot.get('active_llms') or [])}",
            ]
            for call in snapshot.get("active_llms") or []:
                lines.append(
                    "  LLM {purpose} {provider}/{model} {elapsed_ms}ms :: {prompt_preview}".format(
                        **call
                    )
                )
            channels = snapshot.get("channels") or {}
            if channels:
                lines.append("channels")
                for channel, item in channels.items():
                    lines.append(f"  {channel:<10} {item.get('text', '')[:120]}")
            return "\n".join(lines)

        status = self._bridge.status()
        return chr(10).join(
            [
                "THEATER / CUI core (dashboard not open yet)",
                f"phase      {status.get('phase', 'idle')}",
                f"cortex     {status.get('provider', '-')}/{status.get('model', '-')}",
                f"ticks      {status.get('ticks', 0)}",
                "open localhost with /web to attach the live event stream",
            ]
        )

    def activity_report(self, limit: int = 16) -> str:
        """Render recent live events in a log-first terminal format."""
        if self._dashboard is not None:
            history = self._dashboard.hub.snapshot().get("history") or []
            lines = ["ACTIVITY / shared event stream"]
            for event in history[-limit:]:
                kind = str(event.get("type", "event"))
                payload = (
                    event.get("activity")
                    or event.get("act")
                    or event.get("call")
                    or event.get("phase")
                    or event
                )
                lines.append(f"[{kind:<10}] {str(payload)[:220]}")
            return "\n".join(lines) if len(lines) > 1 else "ACTIVITY / no events yet"

        try:
            entries = self._core_runtime.core.loom.window(limit)
        except Exception:  # noqa: BLE001
            entries = []
        lines = ["ACTIVITY / continuity log"]
        for entry in entries[-limit:]:
            kind = str(entry.get("kind", "entry"))
            content = str(entry.get("content", entry.get("act_type", ""))).replace("\n", " ")
            lines.append(f"[{kind:<10}] {content[:220]}")
        return "\n".join(lines) if len(lines) > 1 else "ACTIVITY / no recorded events"

    def settings_report(self) -> str:
        """Show the dashboard's shared operator controls safely in the CUI."""
        status = self._bridge.status()
        bindings = status.get("purposes") or {}
        lines = [
            "SETTINGS / shared Demesne",
            f"permission  {status.get('permission_mode', 'policy')}",
            f"thinking    {self._cfg.get('core', 'thinking_level', default='medium')}",
            f"metronome   {self._cfg.get('metronome', 'interval_min_seconds', default='-')}s .. "
            f"{self._cfg.get('metronome', 'interval_max_seconds', default='-')}s",
            f"ack timeout {self._cfg.get('gateway', 'ack', 'timeout_seconds', default='-')}s",
            "bindings",
        ]
        for purpose, binding in bindings.items():
            lines.append(f"  {purpose:<10} {binding}")
        lines.append("tool access")
        try:
            enabled = self._bridge.tools_enabled()
            summary = ", ".join(sorted(enabled)) or "none"
        except Exception:  # noqa: BLE001 - a broken tools reader must not hide settings
            summary = "unavailable"
        lines.append(f"  {'granted':<10} {summary}")
        lines.extend(
            [
                "controls     /models  /provider  /thinking  /mode  /tools",
                "dashboard    /web opens the same settings center in localhost",
            ]
        )
        return "\n".join(lines)

    def _default_url(self) -> str:
        return f"http://{self._host}:{self._port}/"

    def _existing_dashboard_url(self) -> str | None:
        url = self._default_url()
        try:
            with urllib.request.urlopen(f"{url}api/status", timeout=0.6) as response:
                if response.status == 200:
                    return url
        except OSError:
            return None
        return None


def launch_cui_terminal(demesne_root: str | Path) -> dict[str, str | bool]:
    """Open the CUI in a new local terminal for the supplied Demesne."""
    root = Path(demesne_root).expanduser().resolve()
    argv = [sys.executable, "-m", "vigil.cli", "cui", "--demesne", str(root)]
    system = platform.system() or "Unknown"

    if system == "Windows":
        return _launch_windows_terminal(argv, subprocess.list2cmdline(argv))

    command = shlex.join(argv)
    if system == "Darwin":
        return _launch_macos_terminal(command)
    if system in {"Linux", "FreeBSD", "OpenBSD", "NetBSD"}:
        return _launch_posix_terminal(command)
    return _manual_result(command, f"automatic terminal launch is not supported on {system}")


def _launch_macos_terminal(command: str) -> dict[str, str | bool]:
    """Open the built-in Terminal app through AppleScript on macOS."""
    osascript = shutil.which("osascript")
    if not osascript:
        return _manual_result(command, "macOS Terminal automation is unavailable")
    script = "\n".join(
        (
            'tell application "Terminal"',
            "  activate",
            f"  do script {apple_string(command)}",
            "end tell",
        )
    )
    return _spawn_terminal([osascript, "-e", script], command)


def _launch_windows_terminal(argv: list[str], command: str) -> dict[str, str | bool]:
    """Open cmd.exe in a separate Windows terminal window."""
    comspec = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
    child = subprocess.list2cmdline([comspec, "/k", *argv])
    start_command = f'start "VIGIL CUI" {child}'
    return _spawn_terminal([comspec, "/d", "/s", "/c", start_command], command)


def _launch_posix_terminal(command: str) -> dict[str, str | bool]:
    """Open common Linux/BSD terminal emulators with a manual fallback."""
    shell = shutil.which("bash") or shutil.which("sh")
    if not shell:
        return _manual_result(command, "no POSIX shell was found")
    wrapped = f'{command}; status=$?; printf "\\nVIGIL CUI exited (status %s). Press Enter to close. " "$status"; read _'

    for terminal in ("gnome-terminal", "kgx", "mate-terminal"):
        executable = shutil.which(terminal)
        if executable:
            return _spawn_terminal([executable, "--", shell, "-lc", wrapped], command)

    for terminal in (
        "x-terminal-emulator",
        "konsole",
        "qterminal",
        "alacritty",
        "kitty",
        "foot",
        "terminator",
        "tilix",
        "xterm",
        "rxvt",
    ):
        executable = shutil.which(terminal)
        if executable:
            return _spawn_terminal([executable, "-e", shell, "-lc", wrapped], command)

    executable = shutil.which("xfce4-terminal")
    if executable:
        terminal_command = f"{shlex.quote(shell)} -lc {shlex.quote(wrapped)}"
        return _spawn_terminal([executable, "--command", terminal_command], command)

    executable = shutil.which("wezterm")
    if executable:
        return _spawn_terminal([executable, "start", "--", shell, "-lc", wrapped], command)

    return _manual_result(command, "no supported graphical terminal was found")


def _spawn_terminal(args: list[str], command: str) -> dict[str, str | bool]:
    """Spawn a terminal without inheriting the dashboard server's stdio."""
    popen_kwargs: dict[str, Any] = {
        "cwd": str(Path.cwd()),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    try:
        subprocess.Popen(args, **popen_kwargs)
    except OSError as exc:
        log.warning("could not launch CUI terminal: %s", exc)
        return _manual_result(command, str(exc))
    return {"ok": True, "command": command}


def _manual_result(command: str, reason: str) -> dict[str, str | bool]:
    """Provide a copyable command when an OS cannot open a terminal window."""
    return {"ok": False, "error": f"{reason}; run the command shown below", "command": command}


def apple_string(value: str) -> str:
    """Return one escaped AppleScript string literal."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'
