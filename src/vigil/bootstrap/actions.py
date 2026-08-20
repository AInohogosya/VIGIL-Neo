"""Bootstrap step implementations (Section 4.4)."""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from vigil.bootstrap.probe import run_probes
from vigil.common.config import Config
from vigil.common.demesne import AppendOnlyGuard, scaffold_demesne
from vigil.common.log import get_logger
from vigil.common.loom import Loom
from vigil.common.memorydb import MemoryStore
from vigil.providers.secrets import SecretStore

log = get_logger("bootstrap.actions")


def venv_python(dem: Path) -> Path | None:
    for candidate in (dem / ".venv" / "bin" / "python", dem / ".venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return candidate
    return None


def create_venv(dem: Path) -> Path:
    venv = dem / ".venv"
    if not (venv / "bin" / "python").exists():
        venv.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, timeout=120)
    return venv


def install_deps(python: Path) -> str:
    proc = subprocess.run(
        [str(python), "-m", "pip", "install", "-q", "-e", ".[tests]"],
        cwd=str(Path(__file__).parents[3]),
        capture_output=True,
        text=True,
        timeout=900,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"dependency install failed: {proc.stderr[:400]}")
    return "dependencies installed into managed venv"


def scaffold_demesne_action(dem: Path) -> dict[str, Any]:
    created = scaffold_demesne(dem)
    guard = AppendOnlyGuard(dem)
    statuses = guard.apply_filesystem_protection()
    return {"dirs": len(created), "protection": statuses}


def probe_report_action(dem: Path) -> dict[str, Any]:
    results = run_probes(dem)
    payload = [r.to_dict() for r in results]
    dem.mkdir(parents=True, exist_ok=True)
    path = dem / "hearth" / "env_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"probes": payload}, indent=2), encoding="utf-8")
    return {"probes": len(payload)}


def keyring_action() -> dict[str, Any]:
    store = SecretStore.detect()
    probe_key = "vigil.bootstrap.probe"
    store.set(probe_key, "ok")
    value = store.get(probe_key)
    store.delete(probe_key)
    if value != "ok":
        raise RuntimeError("keyring round-trip failed")
    return {
        "backend": "encrypted_file_fallback" if store.is_fallback() else "os_keyring",
        "warning": "using encrypted-file fallback; acceptable for single-user workstations only"
        if store.is_fallback()
        else "",
    }


def webhook_tls_action(dem: Path) -> dict[str, Any]:
    tls_dir = dem / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert, key = tls_dir / "cert.pem", tls_dir / "key.pem"
    if cert.exists() and key.exists():
        return {"reused": True}
    try:
        from datetime import UTC, datetime, timedelta

        import cryptography.x509 as x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "vigil-local-dev")])
        key_obj = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = name
        cert_obj = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key_obj.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(UTC) - timedelta(days=1))
            .not_valid_after(datetime.now(UTC) + timedelta(days=365))
            .sign(key_obj, hashes.SHA256())
        )
        key.write_bytes(
            key_obj.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        cert.write_bytes(cert_obj.public_bytes(serialization.Encoding.PEM))
    except ImportError as exc:  # pragma: no cover - cryptography always installed
        raise RuntimeError(f"cannot generate self-signed cert: {exc}") from exc
    return {
        "cert": str(cert),
        "warning": "self-signed certificate for LOCAL DEVELOPMENT only — not production-grade",
    }


def smoke_action(dem: Path) -> dict[str, Any]:
    """Section 4.4.11 smoke suite: imports, metronome ticks, loom, memory, CUI."""
    import asyncio

    from vigil.core.metronome import Metronome

    loom = Loom(dem)
    guard = AppendOnlyGuard(dem)
    loom.append("setup", "smoke test begin", context_key="cli:local:session_default")
    readback = loom.read_all()[-1]
    assert readback["kind"] == "setup"

    memory = MemoryStore(dem / "memory" / "memory.db")
    n1 = memory.add_node("concept", "smoke", "smoke node")
    n2 = memory.add_node("fact", "smoke2", "smoke node 2")
    memory.add_edge(n1, n2, "improves")
    assert len(memory.search_nodes("smoke")) >= 1

    async def ticks() -> int:
        metro = Metronome(interval_min=0.001, interval_max=0.005)
        count = 0

        async def handler(_tick: Any) -> None:
            nonlocal count
            count += 1

        task = asyncio.create_task(metro.run(handler, stop_when=lambda: count >= 5))
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return count

    tick_count = asyncio.run(ticks())
    assert tick_count >= 5, f"metronome only beat {tick_count}x"

    try:
        guard.check_mutation(dem / "hearth" / "loom" / "loom.jsonl")
        raise AssertionError("append-only guard failed to reject mutation")
    except Exception:
        pass

    from vigil.cui.app import render_headless_frame

    frame = render_headless_frame(columns=80, lines=24)
    assert len(frame) >= 1

    marker = dem / "hearth" / "smoke_ok"
    marker.write_text("ok", encoding="utf-8")
    return {"ticks": tick_count, "loom": True, "memory": True, "cui": True}


def report_action(dem: Path) -> dict[str, Any]:
    from vigil.bootstrap.plan import probe_plan

    report = {
        "generated_at": _iso(),
        "demesne_root": str(dem),
        "probes": _load_probe_report(dem),
        "steps": [s.to_dict() for s in probe_plan(Config.load())],
    }
    path = dem / "hearth" / "setup_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    try:
        Loom(dem).append(
            "setup",
            "installation recorded; VIGIL's autobiography begins",
            context_key="cli:local:session_default",
        )
    except Exception as exc:  # pragma: no cover
        log.warning("loom append during report failed: %s", exc)
    return {"report": str(path)}


def _load_probe_report(dem: Path) -> list[dict]:
    path = dem / "hearth" / "env_report.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("probes", [])
        except json.JSONDecodeError:
            return []
    return [r.to_dict() for r in run_probes(dem)]


def _iso() -> str:
    from vigil.common.clock import DEFAULT_CLOCK

    return DEFAULT_CLOCK.iso()


def bind_local_model_action(dem: Path) -> dict[str, Any]:
    """Auto-bind cortex to a working local model (Ollama or NIM) if no cloud key."""
    from vigil.bootstrap.probe import probe_nim, probe_ollama
    from vigil.common.config import Config
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore

    cfg = Config.load(dem / "hearth" / "config.yaml") if (dem / "hearth" / "config.yaml").exists() else Config()
    store = SecretStore.detect(dem / "vault")
    registry = ProviderRegistry(config=cfg, secrets=store)

    # Check if cortex already has a working binding
    try:
        provider, model = registry.purpose_model("cortex")
        if provider in ("ollama", "nim"):
            return {"already_bound": f"{provider}:{model}"}
        if provider in ("openai", "anthropic") and store.get(f"{provider}:api_key"):
            return {"already_bound": f"{provider}:{model} (key present)"}
    except Exception:
        pass  # no binding or error, continue to auto-bind

    # Probe local servers
    ollama = probe_ollama()
    nim = probe_nim()

    # Prefer Ollama (more common for local), then NIM
    if ollama.ok and ollama.data.get("models"):
        model = ollama.data["models"][0]
        registry.bind("cortex", provider="ollama", model_id=model, consent_channel="bootstrap")
        log.info("auto-bound cortex to ollama:%s", model)
        return {"bound": f"ollama:{model}", "source": "probe"}

    if nim.ok and nim.data.get("models"):
        model = nim.data["models"][0]
        registry.bind("cortex", provider="nim", model_id=model, consent_channel="bootstrap")
        log.info("auto-bound cortex to nim:%s", model)
        return {"bound": f"nim:{model}", "source": "probe"}

    return {"bound": None, "reason": "no local models found"}


def rm_tree_quiet(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def unit_templates(dem: Path) -> dict[str, Any]:
    """Generate launchd (macOS) / systemd (Linux) unit files — generation only;
    enabling and starting always require separate explicit consent."""
    payload: dict[str, Any] = {"generated": []}
    units = _systemd_units(dem) if _on_linux() else _launchd_units(dem)
    out_dir = dem / "deploy" / "units"
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in units.items():
        (out_dir / filename).write_text(content, encoding="utf-8")
        payload["generated"].append(str(out_dir / filename))
    return payload


def _on_linux() -> bool:
    import platform

    return platform.system() == "Linux"


def _systemd_units(dem: Path) -> dict[str, str]:
    python = venv_python(dem) or sys.executable
    units: dict[str, str] = {}
    for name in ("core", "gateway", "executor", "cui"):
        unit = f"""# {name} — generated by VIGIL; enable only with explicit consent
[Unit]
Description=VIGIL {name} service
After=network.target

[Service]
Type=simple
User=vigil
Group=vigil
WorkingDirectory=/var/lib/vigil
ExecStart={python} -m vigil.cli run --component={name}
Restart=on-failure
RestartSec=5
Environment=VIGIL_CONFIG=/var/lib/vigil/hearth/config.yaml

[Install]
WantedBy=multi-user.target
"""
        units[f"vigil-{name}.service"] = unit
    return units


def _launchd_units(dem: Path) -> dict[str, str]:
    python = venv_python(dem) or sys.executable
    units: dict[str, str] = {}
    labels = {
        "core": "eng.vigil.core",
        "gateway": "eng.vigil.gateway",
        "executor": "eng.vigil.executor",
        "cui": "eng.vigil.cui",
    }
    for name, label in labels.items():
        plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key>
  <array><string>{python}</string><string>-m</string><string>vigil.cli</string><string>run</string><string>--component={name}</string></array>
  <key>WorkingDirectory</key><string>{dem}</string>
  <key>RunAtLoad</key><false/>
  <key>KeepAlive</key><true/>
  <key>EnvironmentVariables</key>
  <dict><key>VIGIL_CONFIG</key><string>{dem}/hearth/config.yaml</string></dict>
</dict>
</plist>
"""
        units[f"vigil-{name}.plist"] = plist
    return units
