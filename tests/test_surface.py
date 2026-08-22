"""Tests for opening VIGIL's CUI from another local operator surface."""

from __future__ import annotations

from pathlib import Path

import vigil.surface as surface


def _record_popen(monkeypatch):
    calls: list[tuple[list[str], dict]] = []

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return object()

    monkeypatch.setattr(surface.subprocess, "Popen", fake_popen)
    return calls


def test_launch_cui_terminal_macos_uses_applescript(monkeypatch, tmp_path: Path):
    calls = _record_popen(monkeypatch)
    monkeypatch.setattr(surface.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        surface.shutil,
        "which",
        lambda name: "/usr/bin/osascript" if name == "osascript" else None,
    )

    result = surface.launch_cui_terminal(tmp_path / "Demesne with spaces")

    assert result["ok"] is True
    assert calls[0][0][0] == "/usr/bin/osascript"
    assert 'tell application "Terminal"' in calls[0][0][2]
    assert "vigil.cli cui" in calls[0][0][2]


def test_launch_cui_terminal_windows_uses_new_cmd_window(monkeypatch, tmp_path: Path):
    calls = _record_popen(monkeypatch)
    monkeypatch.setattr(surface.platform, "system", lambda: "Windows")
    monkeypatch.setenv("COMSPEC", r"C:\Windows\System32\cmd.exe")

    result = surface.launch_cui_terminal(tmp_path / "Demesne with spaces")

    assert result["ok"] is True
    args = calls[0][0]
    assert args[:4] == [r"C:\Windows\System32\cmd.exe", "/d", "/s", "/c"]
    assert args[4].startswith('start "VIGIL CUI" ')
    assert "vigil.cli cui" in args[4]


def test_launch_cui_terminal_linux_uses_detected_terminal(monkeypatch, tmp_path: Path):
    calls = _record_popen(monkeypatch)
    monkeypatch.setattr(surface.platform, "system", lambda: "Linux")
    paths = {"bash": "/bin/bash", "xterm": "/usr/bin/xterm"}
    monkeypatch.setattr(surface.shutil, "which", lambda name: paths.get(name))

    result = surface.launch_cui_terminal(tmp_path / "Demesne with spaces")

    assert result["ok"] is True
    assert calls[0][0][:4] == ["/usr/bin/xterm", "-e", "/bin/bash", "-lc"]
    assert "vigil.cli cui" in calls[0][0][4]


def test_launch_cui_terminal_returns_copyable_command_without_terminal(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(surface.platform, "system", lambda: "Linux")
    monkeypatch.setattr(surface.shutil, "which", lambda _name: None)

    result = surface.launch_cui_terminal(tmp_path / "Demesne with spaces")

    assert result["ok"] is False
    assert "run the command shown below" in result["error"]
    assert "vigil.cli cui" in result["command"]
    assert "Demesne with spaces" in result["command"]


def test_settings_report_shows_thinking_level(tmp_path: Path):
    from types import SimpleNamespace

    from vigil.common.config import Config
    from vigil.surface import SurfaceController

    cfg = Config()
    cfg.data["core"]["thinking_level"] = "high"
    bridge = SimpleNamespace(
        status=lambda: {"permission_mode": "policy", "purposes": {}},
        tools_enabled=lambda: set(),
    )
    report = SurfaceController(cfg, object(), bridge).settings_report()
    assert "thinking    high" in report
    assert "/thinking" in report
