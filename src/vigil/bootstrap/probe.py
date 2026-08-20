"""Environment probes (Section 4.2): read-only inspection of the machine."""

from __future__ import annotations

import contextlib
import os
import platform
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vigil.common.demesne import demesne_exists
from vigil.common.log import get_logger

log = get_logger("bootstrap.probe")


@dataclass
class ProbeResult:
    id: str
    title: str
    ok: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "ok": self.ok,
            "detail": self.detail,
            "data": self.data,
        }


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, "", ""


def probe_os() -> ProbeResult:
    system = platform.system()
    data = {
        "os": system,
        "distribution": _distro(),
        "arch": platform.machine(),
        "kernel": platform.release(),
        "init": detect_init_system(),
    }
    return ProbeResult(
        "os",
        "Operating system",
        True,
        f"{system} {platform.release()} ({platform.machine()})",
        data,
    )


def _distro() -> str:
    for rel in ("/etc/os-release", "/etc/lsb-release"):
        path = Path(rel)
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    return platform.platform()


def detect_init_system() -> str:
    """Detect the service manager: systemd, launchd, or other (none)."""
    if Path("/etc/systemd/system").is_dir():
        return "systemd"
    if platform.system() == "Darwin":
        return "launchd"
    return "other"


def probe_pkg_managers() -> ProbeResult:
    found = {}
    for name, cmd in (
        ("apt", "apt-get"),
        ("dnf", "dnf"),
        ("brew", "brew"),
        ("apk", "apk"),
        ("pip", "pip3"),
    ):
        found[name] = shutil.which(cmd) is not None
    return ProbeResult("pkg_managers", "Package managers", any(found.values()), data=found)


def probe_python() -> ProbeResult:
    version = platform.python_version()
    ok = version_tuple_ge(version, (3, 11))
    data = {
        "version": version,
        "satisfies_min": ok,
        "venv": module_exists("venv"),
        "pip": module_exists("pip"),
        "interpreter": sys.executable,
    }
    return ProbeResult("python", "Python toolchain", ok, f"Python {version}", data)


def module_exists(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None


def version_tuple_ge(version: str, minimum: tuple[int, int]) -> bool:
    parts = []
    for chunk in version.split(".")[:2]:
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    while len(parts) < 2:
        parts.append(0)
    return tuple(parts) >= minimum


def probe_git() -> ProbeResult:
    code, out, _ = _run(["git", "--version"])
    ver = out.split()[-1] if out else ""
    ok = code == 0 and ver >= "2.30"
    return ProbeResult("git", "git", ok, ver if ok else f"required >= 2.30, saw {ver or 'missing'}")


def probe_sqlite() -> ProbeResult:
    data: dict[str, Any] = {"module_ok": module_exists("sqlite3")}
    code, out, _ = _run(["sqlite3", "--version"])
    data["cli"] = out if code == 0 else ""
    ok = data["module_ok"]
    return ProbeResult(
        "sqlite",
        "SQLite library + CLI",
        ok,
        detail=f"module_ok={ok}",
        data=data,
    )


def probe_redis() -> ProbeResult:
    data: dict[str, Any] = {"redis_server": shutil.which("redis-server") is not None, "version": ""}
    if data["redis_server"]:
        code, out, _ = _run(["redis-server", "--version"])
        if code == 0:
            data["version"] = out.split()[-1] if out else ""
    return ProbeResult(
        "redis",
        "Redis",
        bool(data["redis_server"]),
        detail=f"redis-server: {'found' if data['redis_server'] else 'not found'}",
        data=data,
    )


def probe_ports(ports: list[int] | None = None) -> ProbeResult:
    candidates = ports or [8765]
    free: dict[str, bool] = {}
    for port in candidates:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))
            free[str(port)] = True
        except OSError:
            free[str(port)] = False
        finally:
            sock.close()
    return ProbeResult(
        "ports",
        "Port availability",
        all(free.values()),
        detail=f"{sum(free.values())}/{len(free)} ports free",
        data=free,
    )


def probe_disk_memory() -> ProbeResult:
    data: dict[str, Any] = {}
    try:
        stat = shutil.disk_usage(Path.home())
        data["free_gb"] = round(stat.free / 1024**3, 1)
    except OSError:
        data["free_gb"] = None
    vm = Path("/proc/meminfo")
    if vm.exists():
        for line in vm.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemAvailable"):
                data["available_mem_kb"] = int(line.split()[1])
    else:
        import ctypes

        with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort vmstat probe
            ctypes.cdll.LoadLibrary("/usr/lib/libc.dylib").vm_statistics64  # noqa: B018
    ok = (data.get("free_gb") or 0) >= 1.0
    return ProbeResult(
        "disk",
        "Free disk + memory",
        ok,
        detail=f"{data.get('free_gb')} GB free",
        data=data,
    )


def probe_keyring() -> ProbeResult:
    try:
        import keyring
        from keyring.backends import null

        backend = keyring.get_keyring()
        found = not isinstance(backend, null.Keyring)
    except Exception:  # noqa: BLE001
        found = False
    if found:
        return ProbeResult(
            "keyring", "OS keyring backend", True, data={"backend": str(keyring.get_keyring())}
        )
    return ProbeResult(
        "keyring",
        "OS keyring backend",
        False,
        detail="no backend; encrypted-file fallback will be proposed",
        data={},
    )


def probe_network(echo_host: str = "https://api.openai.com") -> ProbeResult:
    data: dict[str, Any] = {"reachable": None, "host": echo_host}
    try:
        import httpx

        r = httpx.get(f"{echo_host}/v1/models", timeout=6.0, follow_redirects=True)
        # non-authenticated probe only; 401 means reachable, keys never sent
        data["reachable"] = r.status_code in (200, 401, 403)
    except Exception as exc:  # noqa: BLE001
        data["reachable"] = False
        data["error"] = str(exc)
    return ProbeResult(
        "network_egress",
        "Network egress (LLM endpoints)",
        bool(data["reachable"]),
        detail=f"reachable: {data['reachable']}",
        data=data,
    )


def probe_demesne(demesne_root: str) -> ProbeResult:
    exists = demesne_exists(Path(demesne_root))
    return ProbeResult(
        "demesne",
        "Existing demesne",
        not exists,
        detail=(
            "demesne already present; will not re-initialize destructively"
            if exists
            else "no demesne yet"
        ),
        data={"exists": exists},
    )


def probe_ollama() -> ProbeResult:
    """Probe for a running Ollama server at localhost:11434."""
    data: dict[str, Any] = {"endpoint": "http://localhost:11434", "models": []}
    try:
        import httpx

        r = httpx.get("http://localhost:11434/api/tags", timeout=3.0)
        if r.status_code == 200:
            models = [m.get("name", "") for m in r.json().get("models", [])]
            data["models"] = models
            return ProbeResult(
                "ollama",
                "Ollama local server",
                True,
                detail=f"found {len(models)} model(s)",
                data=data,
            )
        data["error"] = f"status {r.status_code}"
    except Exception as exc:  # noqa: BLE001
        data["error"] = str(exc)
    return ProbeResult(
        "ollama",
        "Ollama local server",
        False,
        detail=f"not available: {data.get('error', 'unknown')}",
        data=data,
    )


def probe_nim() -> ProbeResult:
    """Probe for a running NIM (OpenAI-compatible) server at localhost:8000/v1."""
    base = os.environ.get("VIGIL_NIM_BASE_URL", "http://localhost:8000/v1")
    data: dict[str, Any] = {"endpoint": base, "models": []}
    try:
        import httpx

        r = httpx.get(f"{base}/models", timeout=3.0)
        if r.status_code == 200:
            models = [m.get("id", "") for m in r.json().get("data", [])]
            data["models"] = models
            return ProbeResult(
                "nim",
                "NIM local server",
                True,
                detail=f"found {len(models)} model(s)",
                data=data,
            )
        data["error"] = f"status {r.status_code}"
    except Exception as exc:  # noqa: BLE001
        data["error"] = str(exc)
    return ProbeResult(
        "nim",
        "NIM local server",
        False,
        detail=f"not available: {data.get('error', 'unknown')}",
        data=data,
    )


def probe_processes() -> ProbeResult:
    try:
        out = subprocess.run(
            ["pgrep", "-fl", "vigil"], capture_output=True, text=True, timeout=8
        ).stdout
        victims = [line for line in out.splitlines() if "pgrep" not in line]
    except OSError:
        victims = []
    return ProbeResult(
        "processes",
        "Running VIGIL processes",
        not victims,
        detail=f"{len(victims)} running" if victims else "none",
        data={"running": victims[:10]},
    )


def probe_timezone_locale() -> ProbeResult:
    import time as _time

    data = {
        "tz": _time.tzname,
        "locale": os.environ.get("LC_ALL") or os.environ.get("LANG", ""),
    }
    return ProbeResult(
        "timezone_locale",
        "Timezone + locale",
        True,
        detail="system locale probed",
        data=data,
    )


def probe_terminal() -> ProbeResult:
    cols = os.get_terminal_size().columns if sys.stdout.isatty() else 80
    data = {"color": os.environ.get("TERM", "") not in ("dumb", ""), "columns": cols}
    return ProbeResult(
        "terminal",
        "Terminal capabilities",
        True,
        detail=f"{cols} columns, color={data['color']}",
        data=data,
    )


def run_probes(demes_root: Path | None = None) -> list[ProbeResult]:
    probes = [
        probe_os(),
        probe_pkg_managers(),
        probe_python(),
        probe_git(),
        probe_sqlite(),
        probe_redis(),
        probe_ports(),
        probe_disk_memory(),
        probe_keyring(),
        probe_network(),
        probe_ollama(),
        probe_nim(),
        probe_processes(),
        probe_timezone_locale(),
        probe_terminal(),
    ]
    if demes_root is not None:
        probes.append(probe_demesne(str(demes_root)))
    return probes
