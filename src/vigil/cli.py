"""VIGIL CLI — operator shell (Sections 2, 4, 6, 23).

The release surface is intentionally small. The whole product starts with
one command:

  vigil               # alias for `vigil up`
  vigil up            # bootstrap if needed, then launch the CUI
  vigil setup         # provider/model onboarding wizard
  vigil run           # headless core loop
  vigil cui           # launch the terminal interface only
  vigil web           # run the loop behind the localhost web dashboard
  vigil doctor        # environment health check with fix hints
  vigil status        # demesne summary
  vigil version       # print the version and exit
  vigil telegram      # run the loop behind a Telegram long-poll bot
  vigil env …         # fine-grained bootstrap control (power users)
"""

from __future__ import annotations

import asyncio
import contextlib
import getpass
import inspect
import json
import locale
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import typer

from vigil import __version__
from vigil.bootstrap.plan import (
    EXIT_OK,
    BuildRuntime,
    Step,
    execute_plan,
    probe_plan,
)
from vigil.bootstrap.probe import run_probes
from vigil.bootstrap.verify import run_acceptance_probes
from vigil.common.config import Config
from vigil.common.demesne import demesne_exists
from vigil.common.log import configure_logging, get_logger
from vigil.common.naming import display_name
from vigil.executor.workareas import WorkAreaManager

log = get_logger("cli")

# Steps that `vigil up` may apply automatically on first run: LOW risk,
# user-scoped, no credentials, no system services (Sections 4.3, 4.4).
AUTO_SETUP_STEP_IDS = frozenset(
    {
        "s01.python_env",
        "s02.dependencies",
        "s03.dem_scaffold",
        "s06.config",
        "s06b.local_model",
        "s09.smoke",
        "s10.report",
    }
)

OPTIONAL_STEP_HINTS = {
    "s04.redis": "run `vigil env setup` to wire Redis delivery queues",
    "s05.keyring": "run `vigil env setup` to enable the OS keyring backend",
    "s06b.local_model": "run `vigil env setup` to auto-detect and bind a local model (Ollama/NIM)",
    "s07.services": "run `vigil env setup` to generate service units",
    "s08.webhook_tls": "run `vigil env setup` for local webhook TLS certificates",
}

app = typer.Typer(
    name=display_name(),
    help=f"{display_name()} — persistent cognitive architecture",
    no_args_is_help=False,
    add_completion=False,
)
env_app = typer.Typer(help="environment bootstrap and verification", no_args_is_help=True)
engagement_app = typer.Typer(help="inspect and control durable governed engagements", no_args_is_help=True)
autonomy_app = typer.Typer(help="inspect and control autonomous engagement activation", no_args_is_help=True)
app.add_typer(env_app, name="env")
app.add_typer(engagement_app, name="engagement")
app.add_typer(autonomy_app, name="autonomy")


# --------------------------------------------------------------------------- #
# config + small helpers
# --------------------------------------------------------------------------- #
def _config(demesne: str | None = None) -> Config:
    explicit = str(Path(demesne).expanduser().resolve()) if demesne else None
    cfg = Config()
    cfg.data["demesne_root"] = explicit or str(Path.home() / ".local" / "share" / "vigil")
    config_path = Path(cfg.data["demesne_root"]) / "hearth" / "config.yaml"
    if config_path.exists():
        loaded_cfg = Config.load(config_path)
        cfg.data = loaded_cfg.data
        cfg.path = loaded_cfg.path
        if explicit:
            # an explicit --demesne always wins over whatever the config says
            cfg.data["demesne_root"] = explicit
    return cfg


def _die(message: str, *, hint: str | None = None, code: int = 1) -> typer.Exit:
    typer.secho(message, fg="red", bold=True)
    if hint:
        typer.secho(f"  hint: {hint}", fg="yellow")
    return typer.Exit(code=code)


def _ok(message: str) -> None:
    typer.secho(f" ✓ {message}", fg="green")


def _warn(message: str) -> None:
    typer.secho(f" ⚠ {message}", fg="yellow")


def _bootstrap_stage(cfg: Config) -> str:
    marker = cfg.demesne_root / "hearth" / ".bootstrap_state"
    if marker.exists():
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
            return str(data.get("stage", "in_progress"))
        except (json.JSONDecodeError, OSError):
            return "in_progress"
    return "complete" if demesne_exists(cfg.demesne_root) else "none"


def _confirm_step(step: Step) -> bool:
    typer.secho(f"\n[{step.id}] {step.title}", fg="cyan")
    typer.echo(f"    scope={step.scope} risk={step.risk_class} est={step.estimated_duration:g}s")
    typer.echo(f"    {step.description}")
    return typer.confirm("apply?", default=False)


def _print_probes(results: list[Any], json_mode: bool) -> None:
    if json_mode:
        print(json.dumps([r.to_dict() for r in results], indent=2, sort_keys=True))
        return
    for r in results:
        mark = "[ ok]" if r.ok else "[FAIL]"
        print(f"{mark} {r.title:<32} {r.detail}")
    failed = sum(0 if r.ok else 1 for r in results)
    print(f"\n{failed} failed of {len(results)}")
    if failed:
        raise typer.Exit(code=3)


# --------------------------------------------------------------------------- #
# durable engagement and autonomy controls
# --------------------------------------------------------------------------- #
def _agency_runtime_for_cli(demesne: str | None) -> _CoreRuntime:
    return _build_core_runtime(_config(demesne), dry=True)


@engagement_app.command("list", help="list durable engagements and their next state")
def engagement_list(
    demesne: str | None = typer.Option(None, "--demesne", "-d"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    runtime = _agency_runtime_for_cli(demesne)
    store = runtime.agency["store"]
    rows = [
        {
            "id": item.id, "status": item.status.value, "title": item.title,
            "goal_session_id": item.goal_session_id, "active_step_id": item.active_step_id,
            "updated_at": item.updated_at, "next_wake": [wake.type for wake in store.active_wake_conditions() if wake.engagement_id == item.id],
        }
        for item in store.engagements()
    ]
    if json_out:
        typer.echo(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not rows:
        typer.echo("no durable engagements")
        return
    for row in rows:
        typer.echo(f"{row['id']}  [{row['status']}]  {row['title']}  step={row['active_step_id'] or '-'}")


@engagement_app.command("show", help="show traceable state, budgets, verification, and planned communication")
def engagement_show(
    engagement_id: str = typer.Argument(...),
    demesne: str | None = typer.Option(None, "--demesne", "-d"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    trace = _agency_runtime_for_cli(demesne).agency["store"].trace(engagement_id)
    if json_out:
        typer.echo(json.dumps(trace, ensure_ascii=False, indent=2))
        return
    engagement = trace["engagement"]
    typer.echo(f"{engagement['id']}  [{engagement['status']}]  {engagement['title']}")
    typer.echo(f"goal={engagement['goal_session_id']} revision={engagement['revision']} active_step={engagement['active_step_id'] or '-'}")
    typer.echo(f"budget={json.dumps(trace['budget'], ensure_ascii=False)}")
    if trace["verification"]:
        typer.echo(f"verification={trace['verification']['status']}")


@engagement_app.command("pause", help="prevent a durable engagement from receiving new autonomous activation")
def engagement_pause(engagement_id: str = typer.Argument(...), demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    lifecycle = _agency_runtime_for_cli(demesne).agency["lifecycle"]
    result = lifecycle.pause(engagement_id)
    typer.echo(f"paused {result.id}")


@engagement_app.command("resume", help="make a paused or blocked engagement eligible for a future wakeup")
def engagement_resume(engagement_id: str = typer.Argument(...), demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    lifecycle = _agency_runtime_for_cli(demesne).agency["lifecycle"]
    result = lifecycle.resume(engagement_id)
    typer.echo(f"resumed {result.id}")


@engagement_app.command("cancel", help="abandon an engagement and cancel all future wake conditions")
def engagement_cancel(
    engagement_id: str = typer.Argument(...),
    reason: str = typer.Option("cancelled by operator", "--reason"),
    demesne: str | None = typer.Option(None, "--demesne", "-d"),
) -> None:
    lifecycle = _agency_runtime_for_cli(demesne).agency["lifecycle"]
    result = lifecycle.abandon(engagement_id, reason)
    typer.echo(f"abandoned {result.id}")


@engagement_app.command("approve", help="record operator resolution and resume the related engagement planning state")
def engagement_approve(
    decision_id: str = typer.Argument(...),
    engagement_id: str = typer.Option(..., "--engagement"),
    demesne: str | None = typer.Option(None, "--demesne", "-d"),
) -> None:
    runtime = _agency_runtime_for_cli(demesne)
    runtime.memory.audit("operator", "engagement_approval", engagement_id, decision_id)
    result = runtime.agency["lifecycle"].resume(engagement_id)
    typer.echo(f"approval {decision_id} recorded; engagement {result.id} resumed for replanning")


@engagement_app.command("budget", help="show durable engagement resource budgets")
def engagement_budget(engagement_id: str = typer.Argument(...), demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    budget = _agency_runtime_for_cli(demesne).agency["store"].budget_status(engagement_id)
    typer.echo(json.dumps(budget, ensure_ascii=False, indent=2))


@autonomy_app.command("status", help="show global autonomous engagement activation status")
def autonomy_status(demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    runtime = _agency_runtime_for_cli(demesne)
    paused = bool(runtime.agency["store"].governance.preference("local-owner", "agency_paused", False))
    configured = bool(runtime.cfg.get("agency", "enabled", default=False))
    typer.echo(json.dumps({"configured": configured, "paused": paused, "active_engagements": len(runtime.agency["store"].recoverable_engagements())}, ensure_ascii=False))


@autonomy_app.command("pause", help="globally stop new autonomous engagement work and proactive message initiation")
def autonomy_pause(demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    runtime = _agency_runtime_for_cli(demesne)
    runtime.agency["store"].governance.set_preference("local-owner", "agency_paused", True, source="user")
    typer.echo("autonomous engagement activation paused")


@autonomy_app.command("resume", help="allow explicitly enabled autonomous engagement activation again")
def autonomy_resume(demesne: str | None = typer.Option(None, "--demesne", "-d")) -> None:
    runtime = _agency_runtime_for_cli(demesne)
    runtime.agency["store"].governance.set_preference("local-owner", "agency_paused", False, source="user")
    typer.echo("autonomous engagement activation resumed")


# --------------------------------------------------------------------------- #
# entrypoint
# --------------------------------------------------------------------------- #
@app.callback(invoke_without_command=True)
def _entrypoint(
    ctx: typer.Context,
    version: bool = typer.Option(
        False, "--version", is_eager=True, help="print the VIGIL version and exit"
    ),
) -> None:
    if version:
        print(f"{display_name()} {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        up()


@app.command("version", help="print the VIGIL version and exit")
def version() -> None:
    print(f"{display_name()} {__version__}")


# --------------------------------------------------------------------------- #
# one-command startup
# --------------------------------------------------------------------------- #
@app.command("up", help="bootstrap if needed, then launch the CUI (the one-command start)")
def up(
    demesne: str | None = typer.Option(None, "--demesne", "-d", help="explicit demesne root"),
    no_prompt: bool = typer.Option(
        False, "--no-prompt", help="never prompt for provider keys"
    ),
    skip_setup: bool = typer.Option(
        False, "--skip-setup", help="launch the CUI without bootstrap or key checks", hidden=True
    ),
) -> None:
    cfg = _config(demesne)
    if not demesne_exists(cfg.demesne_root):
        if skip_setup:
            raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` without --skip-setup")
        typer.secho("… first run detected: building the VIGIL demesne", fg="cyan", bold=True)
        _auto_bootstrap(cfg)
    if not skip_setup:
        _ensure_provider_ready(cfg, no_prompt=no_prompt)
    _launch_cui(cfg)


def _auto_bootstrap(cfg: Config) -> None:
    """Apply the LOW-risk, user-scoped setup steps with zero prompts."""
    plan = [
        step
        for step in probe_plan(cfg)
        if step.id in AUTO_SETUP_STEP_IDS and not step.done()
    ]
    if not plan:
        return
    runtime = BuildRuntime(cfg.demesne_root)
    receipts, code = execute_plan(
        plan,
        runtime=runtime,
        allow_yes=True,
        progress_fn=lambda msg: typer.echo(f"  … {msg}"),
    )
    if code != EXIT_OK:
        raise _die(
            "automatic setup did not complete",
            hint="run `vigil env setup --yes` for a guided retry",
        )
    typer.secho(f"demesne ready at {cfg.demesne_root}", fg="green", bold=True)
    pending_optional = [step for step in probe_plan(cfg) if step.id in OPTIONAL_STEP_HINTS]
    for step in pending_optional:
        if not step.done():
            _warn(f"optional — {OPTIONAL_STEP_HINTS[step.id]}")
    for receipt in receipts:
        if receipt["status"] == "applied":
            log.info("bootstrap step applied: %s", receipt["step_id"])


def _ensure_provider_ready(cfg: Config, *, no_prompt: bool = False) -> None:
    """Prompt once for a missing cloud-provider key before the CUI starts."""
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore

    store = SecretStore.detect(cfg.demesne_root / "vault")
    registry = ProviderRegistry(config=cfg, secrets=store)
    try:
        provider, model = registry.purpose_model("cortex")
    except Exception as exc:  # noqa: BLE001
        _warn(f"no cortex model binding ({exc}) — run `vigil setup` inside the CUI or shell")
        return
    typer.echo(f"cortex → {provider}:{model}")
    if provider in ("openai", "anthropic", "mistral") and not store.get(f"{provider}:api_key"):
        if no_prompt:
            _warn(f"no {provider} API key stored — run `vigil setup` to add one")
            return
        typer.secho(f"VIGIL needs an API key for {provider} to think.", fg="cyan")
        key = getpass.getpass(f"{provider} API key (blank to skip): ").strip()
        if key:
            store.set(f"{provider}:api_key", key)
            backend = "encrypted vault" if store.is_fallback() else "OS keyring"
            _ok(f"{provider} key stored ({backend}; never written to config files)")
        else:
            _warn("no key stored — you can add one later with `vigil setup`")
    elif provider == "nim":
        base = registry._endpoint("nim")  # noqa: SLF001 - read-only endpoint lookup
        if not base or "localhost" in base:
            _warn(f"NIM endpoint {base or 'unset'} looks local; set VIGIL_NIM_BASE_URL if hosted")
    elif provider == "ollama":
        _warn("cortex bound to local ollama — ensure `ollama serve` is running")


# --------------------------------------------------------------------------- #
# env (fine-grained bootstrap)
# --------------------------------------------------------------------------- #
@env_app.command("probe", help="read-only environment survey")
def env_probe(json_out: bool = typer.Option(False, "--json")) -> None:
    _print_probes(run_probes(_config().demesne_root), json_out)


@env_app.command("plan", help="show the setup step plan")
def env_plan(json_mode: bool = typer.Option(False, "--json")) -> None:
    steps = [s.to_dict() for s in probe_plan(_config())]
    if json_mode:
        print(json.dumps(steps, indent=2, sort_keys=True))
        return
    for s in steps:
        print(f"{s['id']:>18} [{s['risk_class']:<8}] {s['title']} — {s['description']}")


@env_app.command("setup", help="bootstrap the demesne with consent gates")
def env_setup(
    yes: bool = typer.Option(False, "--yes", help="auto-approve LOW/MEDIUM user-scoped steps only"),
    demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
    json_mode: bool = typer.Option(False, "--json"),
) -> None:
    cfg = _config(demesne)
    runtime = BuildRuntime(cfg.demesne_root)
    receipts, code = execute_plan(
        probe_plan(cfg),
        runtime=runtime,
        allow_yes=yes,
        confirm_fn=_confirm_step,
        progress_fn=lambda msg: print(f"  … {msg}"),
    )
    if json_mode:
        print(json.dumps(receipts, indent=2, sort_keys=True))
    else:
        for r in receipts:
            print(f"  {r['step_id']:<20} {r['status']}")
    if code != EXIT_OK:
        raise typer.Exit(code=code)
    typer.secho("bootstrap complete — run `vigil` to start", fg="green")


@env_app.command("verify", help="run the acceptance probe suite")
def env_verify(
    json_mode: bool = typer.Option(False, "--json"),
    demesne: str | None = typer.Option(None, "--demesne"),
) -> None:
    results = run_acceptance_probes(Path(demesne or _config().demesne_root))
    _print_probes(results, json_mode)


@env_app.command("repair", help="re-apply any incomplete setup steps")
def env_repair(
    yes: bool = typer.Option(False, "--yes"),
    demesne: str | None = typer.Option(None, "--demesne"),
) -> None:
    cfg = _config(demesne)
    runtime = BuildRuntime(cfg.demesne_root)
    receipts, code = execute_plan(
        [s for s in probe_plan(cfg) if not s.done()],
        runtime=runtime,
        allow_yes=yes,
        confirm_fn=_confirm_step,
        progress_fn=lambda msg: print(f"  … {msg}"),
    )
    for r in receipts:
        if r["status"] != "skipped":
            print(f"  {r['step_id']:<20} {r['status']}")
    if code != EXIT_OK:
        raise typer.Exit(code=code)


@env_app.command("report", help="print hearth/setup_report.json")
def env_report(json_mode: bool = typer.Option(False, "--json")) -> None:
    report_path = _config().demesne_root / "hearth" / "setup_report.json"
    if not report_path.exists():
        typer.secho("no setup report yet; run `vigil env setup`", fg="yellow")
        raise typer.Exit(code=1)
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        typer.secho(f"setup report is unreadable ({exc})", fg="red")
        typer.secho("  hint: rerun `vigil env setup --yes` to regenerate it", fg="yellow")
        raise typer.Exit(code=1) from exc
    print(json.dumps(data, indent=2, sort_keys=True))


@env_app.command("status", help="demesne presence and bootstrap stage")
def env_status(
    json_mode: bool = typer.Option(False, "--json"),
    demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
) -> None:
    cfg = _config(demesne)
    root = cfg.demesne_root
    report = {
        "demesne": str(root),
        "present": demesne_exists(root),
        "bootstrap_stage": _bootstrap_stage(cfg),
    }
    if json_mode:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"demesne: {report['demesne']}")
        print(f"present: {report['present']}")
        print(f"bootstrap stage: {report['bootstrap_stage']}")


@env_app.command("teardown", help="DESTRUCTIVE: remove a demesne (always asks)")
def env_teardown(demesne: str | None = typer.Option(None, "--demesne")) -> None:
    root = _config(demesne).demesne_root
    if not demesne_exists(root):
        typer.secho(f"no demesne at {root}", fg="yellow")
        raise typer.Exit(code=EXIT_OK)
    typer.secho(f"DESTRUCTIVE: this removes {root} irreversibly.", fg="red", bold=True)
    if not typer.confirm("type the directory name to continue"):
        raise typer.Abort()
    typer.secho(f"removing {root} …", fg="yellow")
    shutil.rmtree(root, ignore_errors=True)
    typer.echo("teardown complete")


# --------------------------------------------------------------------------- #
# provider/model wizard
# --------------------------------------------------------------------------- #
PROVIDER_CHOICES = ("openai", "anthropic", "mistral", "ollama", "nim")


@app.command("setup", help="interactive provider/model wizard")
def setup(
    provider: str | None = typer.Option(None, "--provider", help="openai|anthropic|mistral|ollama|nim"),
    model: str | None = typer.Option(None, "--model", help="model id to bind to the cortex purpose"),
) -> None:
    cfg = _config()
    if not demesne_exists(cfg.demesne_root):
        raise _die("demesne not present", hint="run `vigil up` to create and start one")
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore

    if provider and provider not in PROVIDER_CHOICES:
        raise _die(
            f"provider {provider!r} unsupported",
            hint=f"choose from {', '.join(PROVIDER_CHOICES)}",
        )
    store = SecretStore.detect(cfg.demesne_root / "vault")
    registry = ProviderRegistry(config=cfg, secrets=store)
    try:
        current_provider, current_model = registry.purpose_model("cortex")
    except Exception:  # noqa: BLE001
        current_provider, current_model = "-", "-"
    typer.secho(f"cortex is currently bound to {current_provider}:{current_model}", fg="cyan")

    chosen = provider
    while chosen is None:
        answer = typer.prompt(f"provider ({', '.join(PROVIDER_CHOICES)})").strip()
        if answer in PROVIDER_CHOICES:
            chosen = answer
        else:
            typer.secho(
                f"provider {answer!r} unsupported (choose from {', '.join(PROVIDER_CHOICES)})",
                fg="yellow",
            )
    if chosen == "nim":
        _configure_nim(cfg, store)
    elif chosen != "ollama":
        key = getpass.getpass(f"API key for {chosen} (blank to keep current): ").strip()
        if key:
            store.set(f"{chosen}:api_key", key)
            backend = "encrypted vault" if store.is_fallback() else "OS keyring"
            _ok(f"{chosen} key stored ({backend})")
    picked = model or _pick_model(cfg, registry, chosen)
    if not picked:
        typer.secho("no model selected; keeping current binding", fg="yellow")
        raise typer.Exit(code=1)
    registry.bind(purpose="cortex", provider=chosen, model_id=picked, consent_channel="cli")
    typer.secho(f"bound cortex -> {chosen}:{picked}  (consent channel: cli)", fg="green")
    typer.echo("run `vigil` to start")


def _configure_nim(cfg: Config, store: Any) -> None:
    """Configure NVIDIA NIM (OpenAI-compatible endpoint).

    Local NIM containers typically need no key; NGC-hosted NIM needs an
    ``nvapi-`` key. The base URL is persisted to ``providers.nim.base_url``
    in the demesne config and overridable via ``VIGIL_NIM_BASE_URL``.
    """
    from vigil.providers.registry import ENDPOINTS

    default_url = os.environ.get("VIGIL_NIM_BASE_URL") or cfg.get(
        "providers", "nim", "base_url", default=ENDPOINTS["nim"]
    )
    base_url = typer.prompt(
        "NIM base URL (e.g. http://localhost:8000/v1 or https://integrate.api.nvidia.com/v1)",
        default=default_url,
    ).strip()
    cfg.data.setdefault("providers", {})["nim"] = {"base_url": base_url}
    config_path = cfg.path or (cfg.demesne_root / "hearth" / "config.yaml")
    cfg.save(config_path)
    nim_key = getpass.getpass("NIM API key (empty if none required): ")
    if nim_key:
        store.set("nim:api_key", nim_key)
    _ok(
        f"NIM endpoint {base_url} saved (key: {'stored' if nim_key else 'none — keyless NIM assumed'})"
    )


def _pick_model(cfg: Config, registry: Any, provider: str) -> str | None:
    """Fetch the model list with a brief progress note; None keeps current."""
    typer.echo(f"fetching models from {provider} …")
    models = _fetch_models_sync(registry, provider, timeout=25.0)
    if not models:
        typer.secho(
            f"no models returned by {provider} — check the key and endpoint, then retry",
            fg="yellow",
        )
        return None
    for i, m in enumerate(models[:8]):
        ctx = m.context_window or "?"
        print(f"  [{i}] {m.model_id:<28} tier={m.tier:<8} ctx={ctx}")
    choice = typer.prompt("pick an index or model id (blank = keep current)", default="").strip()
    if not choice:
        return None
    try:
        idx = int(choice)
        return models[idx].model_id
    except (ValueError, IndexError):
        return choice


# --------------------------------------------------------------------------- #
# doctor + status
# --------------------------------------------------------------------------- #
@app.command("doctor", help="environment health check with fix hints")
def doctor(
    json_mode: bool = typer.Option(False, "--json"),
    demesne: str | None = typer.Option(None, "--demesne"),
) -> None:
    cfg = _config(demesne)
    checks = _doctor_checks(cfg)
    if json_mode:
        print(json.dumps(checks, indent=2, sort_keys=True))
        failed = sum(1 for c in checks if not c["ok"])
        raise typer.Exit(code=1 if failed else 0)
    typer.secho(f"{display_name()} {__version__} — environment doctor", bold=True)
    typer.echo("─" * 48)
    for check in checks:
        mark = "✓" if check["ok"] else "✗"
        color = "green" if check["ok"] else "red"
        typer.secho(f" {mark} {check['title']:<28} {check['detail']}", fg=color)
        if not check["ok"] and check.get("hint"):
            typer.secho(f"     fix: {check['hint']}", fg="yellow")
    failed = sum(1 for c in checks if not c["ok"])
    typer.echo("─" * 48)
    if failed:
        typer.secho(f"{failed} of {len(checks)} checks need attention", fg="red", bold=True)
        raise typer.Exit(code=1)
    _ok(f"all {len(checks)} checks passed — run `vigil` to start")


def _doctor_checks(cfg: Config) -> list[dict[str, Any]]:
    """Ordered health checks; every failure carries a fix hint."""
    checks: list[dict[str, Any]] = [
        {
            "id": "version",
            "title": "VIGIL version",
            "ok": True,
            "detail": f"{__version__}",
        },
        {
            "id": "demesne",
            "title": "demesne present",
            "ok": demesne_exists(cfg.demesne_root),
            "detail": str(cfg.demesne_root),
            "hint": None if demesne_exists(cfg.demesne_root) else "run `vigil up` to create it",
        },
    ]
    stage = _bootstrap_stage(cfg)
    checks.append(
        {
            "id": "bootstrap",
            "title": "bootstrap stage",
            "ok": stage in ("complete", "none"),
            "detail": stage,
            "hint": "run `vigil env repair --yes` to finish interrupted setup"
            if stage not in ("complete", "none")
            else None,
        }
    )
    if not demesne_exists(cfg.demesne_root):
        return checks
    try:
        probe_results = list(run_acceptance_probes(cfg.demesne_root))
    except Exception as exc:  # noqa: BLE001 - doctor must report, never crash
        probe_results = []
        checks.append(
            {
                "id": "acceptance_probes",
                "title": "acceptance probes",
                "ok": False,
                "detail": f"{type(exc).__name__}: {str(exc)[:200]}",
                "hint": "run `vigil env verify` for the full probe output",
            }
        )
    for result in probe_results:
        checks.append(
            {
                "id": result.id,
                "title": result.title,
                "ok": result.ok,
                "detail": result.detail,
                "hint": "run `vigil env setup --yes` to repair"
                if not result.ok
                else None,
            }
        )
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore

    store = SecretStore.detect(cfg.demesne_root / "vault")
    registry = ProviderRegistry(config=cfg, secrets=store)
    try:
        provider, model = registry.purpose_model("cortex")
        binding = f"{provider}:{model}"
        checks.append(
            {
                "id": "cortex_binding",
                "title": "cortex model binding",
                "ok": True,
                "detail": binding,
            }
        )
        key_ok = provider in ("ollama", "nim") or bool(store.get(f"{provider}:api_key"))
        checks.append(
            {
                "id": "provider_key",
                "title": f"{provider} API key",
                "ok": key_ok,
                "detail": "stored" if key_ok else "missing",
                "hint": "run `vigil setup` to store one" if not key_ok else None,
            }
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(
            {
                "id": "cortex_binding",
                "title": "cortex model binding",
                "ok": False,
                "detail": str(exc)[:200],
                "hint": "run `vigil setup` to bind a model",
            }
        )
    from vigil.gateway.readiness import channel_readiness

    for channel, status in channel_readiness(cfg, store).items():
        if not status["configured"]:
            continue
        missing = ", ".join(status["missing"])
        checks.append(
            {
                "id": f"{channel}_readiness",
                "title": f"{channel} full-duplex readiness",
                "ok": status["active"],
                "detail": "ready" if status["active"] else f"missing: {missing}",
                "hint": None if status["active"] else f"configure the missing {channel} secret(s) and an allowlist",
            }
        )
    return checks


@app.command("status", help="demesne summary at a glance")
def status(
    json_mode: bool = typer.Option(False, "--json"),
    demesne: str | None = typer.Option(None, "--demesne"),
) -> None:
    cfg = _config(demesne)
    root = cfg.demesne_root
    report: dict[str, Any] = {
        "demesne": str(root),
        "present": demesne_exists(root),
        "bootstrap_stage": _bootstrap_stage(cfg),
    }
    if demesne_exists(root):
        from vigil.core.vitals import Vitals

        vitals = Vitals.load(root)
        report["vitals"] = vitals.snapshot()
        try:
            from vigil.providers.registry import ProviderRegistry
            from vigil.providers.secrets import SecretStore

            registry = ProviderRegistry(
                config=cfg, secrets=SecretStore.detect(root / "vault")
            )
            report["cortex"] = ":".join(registry.purpose_model("cortex"))
        except Exception as exc:  # noqa: BLE001
            report["cortex"] = f"unbound ({exc})"
        report["loom_entries"] = _loom_size(root)
    if json_mode:
        print(json.dumps(report, indent=2, sort_keys=True))
        return
    typer.secho(f"{display_name()} {__version__}", bold=True)
    typer.echo("─" * 48)
    print(f"  demesne:   {report['demesne']}")
    print(f"  present:   {'yes' if report['present'] else 'no'}")
    print(f"  stage:     {report['bootstrap_stage']}")
    if report.get("cortex"):
        print(f"  cortex:    {report['cortex']}")
    if report.get("vitals"):
        v = report["vitals"]
        print(
            f"  vitals:    mood={v['mood']} arousal={v['arousal']:.0%} "
            f"fatigue={v['fatigue']:.0%} sleep={v['sleep_pressure']:.0%}"
        )
    if report.get("loom_entries") is not None:
        print(f"  loom:      {report['loom_entries']} entries")
    typer.echo("─" * 48)
    if not report["present"]:
        typer.secho("hint: run `vigil` to create and start", fg="yellow")


def _loom_size(root: Path) -> int:
    from vigil.common.loom import Loom

    try:
        return Loom(root).size()
    except Exception:  # noqa: BLE001 - best-effort summary
        return -1


# --------------------------------------------------------------------------- #
# run / cui / telegram
# --------------------------------------------------------------------------- #
@app.command("run", help="drive the core loop (until interrupted, or for N ticks)")
def run(
    ticks: int = typer.Option(
        -1, "--ticks", help="run exactly N ticks then exit (default: unlimited)"
    ),
    dry: bool = typer.Option(False, "--dry", help="run with the cortex unbound; no provider calls"),
    demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
) -> None:
    if ticks < -1:
        raise typer.BadParameter("must be -1 (unlimited) or a non-negative integer", param_hint="--ticks")
    cfg = _config(demesne)
    if not demesne_exists(cfg.demesne_root):
        raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` to create and start one")
    _run_loop(ticks=ticks if ticks != -1 else None, dry=dry, cfg=cfg)


@app.command("cui", help="launch the terminal interface")
def cui(
    demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
) -> None:
    if not sys.stdin.isatty():
        raise _die("CUI requires an interactive terminal", hint="run it from a real terminal instead of a pipe or redirected stdin")
    cfg = _config(demesne)
    if not demesne_exists(cfg.demesne_root):
        raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` to create and start one")
    _launch_cui(cfg)


@app.command("web", help="launch the localhost web dashboard (neural theater)")
def web(
  host: str = typer.Option("127.0.0.1", "--host", help="bind address (localhost only by default)"),
  port: int = typer.Option(8787, "--port", "-p", help="dashboard port"),
  no_browser: bool = typer.Option(False, "--no-browser", help="do not open a browser tab"),
  lang: str = typer.Option(None, "--lang", help="dashboard language (en|zh|ja; auto-detected from system if omitted)"),
  demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
) -> None:
  from vigil.web.runtime import WebRuntime
  from vigil.web.server import serve
  if host not in ("127.0.0.1", "localhost", "::1"):
    raise _die("refusing non-localhost dashboard binding", hint="use an authenticated reverse proxy for remote access")
  cfg = _config(demesne)
  configure_logging(log_file=cfg.demesne_root / "hearth" / "logs" / "web.log")
  if not demesne_exists(cfg.demesne_root):
    raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` to create and start one")
  _ensure_provider_ready(cfg, no_prompt=True)
  detected = lang or _detect_lang()
  runtime = WebRuntime(cfg, lang=detected)
  runtime.start()
  typer.secho(f"{display_name()} {__version__} — dashboard starting on {host}:{port} [{detected}]", fg="cyan")
  on_ready = None
  if not no_browser:
    import webbrowser

    def on_ready(url: str) -> None:
      webbrowser.open(url)

  try:
    serve(runtime, host=host, port=port, lang=detected, on_ready=on_ready)
  except KeyboardInterrupt:
    pass
  finally:
    runtime.stop()
  typer.echo("dashboard stopped; continuity state persisted")

@app.command("webhooks", help="run the isolated WhatsApp/WeChat webhook receiver behind TLS")
def webhooks(
  host: str = typer.Option("127.0.0.1", "--host", help="listener address; keep localhost behind a TLS proxy"),
  port: int = typer.Option(8788, "--port", "-p", help="webhook receiver port"),
  tls_proxy: bool = typer.Option(False, "--tls-proxy", help="confirm that a TLS-terminating reverse proxy protects a non-local bind"),
  demesne: str | None = typer.Option(None, "--demesne", help="explicit demesne root"),
) -> None:
  from vigil.web.runtime import WebRuntime
  from vigil.web.server import serve_webhooks

  if host not in ("127.0.0.1", "localhost", "::1") and not tls_proxy:
    raise _die("refusing public plaintext webhook binding", hint="place a TLS reverse proxy in front and pass --tls-proxy")
  cfg = _config(demesne)
  configure_logging(log_file=cfg.demesne_root / "hearth" / "logs" / "webhooks.log")
  if not demesne_exists(cfg.demesne_root):
    raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` to create and start one")
  _ensure_provider_ready(cfg, no_prompt=True)
  runtime = WebRuntime(cfg)
  runtime.start()
  typer.secho("VIGIL isolated webhook receiver starting", fg="cyan")
  try:
    serve_webhooks(runtime, host=host, port=port)
  except KeyboardInterrupt:
    pass
  finally:
    runtime.stop()
  typer.echo("webhook receiver stopped; continuity state persisted")


def _language_from_locale(raw: str) -> str:
  """Map an OS locale to a language supported by the localhost dashboard."""
  normalized = raw.strip().lower().replace("_", "-")
  if normalized == "zh" or normalized.startswith("zh-"):
    return "zh"
  if normalized == "ja" or normalized.startswith("ja-"):
    return "ja"
  return "en"


def _macos_display_language() -> str | None:
  """Return macOS's preferred display language, when it can be read."""
  if sys.platform != "darwin":
    return None
  try:
    result = subprocess.run(
      ["defaults", "read", "-g", "AppleLanguages"],
      check=True,
      capture_output=True,
      text=True,
      timeout=1,
    )
  except (OSError, subprocess.SubprocessError):
    return None
  match = re.search(r'"([^\"]+)"', result.stdout)
  return match.group(1) if match else None


def _detect_lang() -> str:
  """Use the OS display language; unsupported languages intentionally use English."""
  raw = _macos_display_language()
  if raw:
    return _language_from_locale(raw)
  for key in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
    raw = os.environ.get(key, "")
    if raw:
      return _language_from_locale(raw.split(":", 1)[0])
  try:
    system_locale = locale.getlocale()[0]
  except (ValueError, locale.Error):
    system_locale = None
  return _language_from_locale(system_locale or "en")



@app.command("deliberate", help="create and manage long-horizon deliberation sessions")
def deliberate(
    action: str = typer.Argument(..., help="start, list, pause, resume, stop, or updates"),
    topic: str = typer.Option("", "--topic", help="topic to revisit over time (required for start)"),
    title: str = typer.Option("", "--title", help="short session title"),
    context: str = typer.Option("cui:local:session_default", "--context", help="delivery context, e.g. telegram:dm:<chat-id>"),
    every_minutes: int = typer.Option(30, "--every-minutes", min=1, help="minimum time between reviews"),
    min_update_minutes: int = typer.Option(15, "--min-update-minutes", min=0, help="minimum time between sent reports"),
    session_id: str = typer.Option("", "--session-id", help="existing session ID for management actions"),
    demesne: str | None = typer.Option(None, "--demesne", help="override the Demesne path"),
) -> None:
    """Manage user-owned deliberation sessions; a running VIGIL loop performs reviews."""
    from vigil.common.contextkey import parse as parse_context_key
    from vigil.common.memorydb import MemoryStore
    from vigil.deliberation.service import DeliberationSession, DeliberationStore

    cfg = _config(demesne)
    if not demesne_exists(cfg.demesne_root):
        raise _die("no demesne available", hint="run `vigil up` once before creating a deliberation")
    store = DeliberationStore(MemoryStore(cfg.demesne_root / "memory" / "memory.db").db)
    normalized = action.strip().lower()
    if normalized == "start":
        if not topic.strip():
            raise _die("--topic is required for `vigil deliberate start`")
        try:
            parse_context_key(context)
        except Exception as exc:  # noqa: BLE001 - CLI turns validation into an actionable hint
            raise _die(f"invalid --context: {exc}") from exc
        now = datetime.now(UTC).isoformat()
        session = DeliberationSession(
            id=f"delib_{uuid4().hex}",
            owner_id="local-owner",
            title=title.strip() or topic.strip()[:120],
            topic=topic.strip(),
            context_key=context,
            cadence_seconds=every_minutes * 60,
            min_update_interval_seconds=min_update_minutes * 60,
            next_run_at=now,
            created_at=now,
            updated_at=now,
        )
        store.create(session)
        _ok(f"deliberation {session.id} created; start a VIGIL loop to review it")
        typer.echo(f"  topic: {session.title}")
        typer.echo(f"  context: {session.context_key}; review cadence: {every_minutes} min")
        return
    if normalized == "list":
        sessions = store.sessions()
        if not sessions:
            typer.echo("no deliberation sessions")
            return
        for session in sessions:
            typer.echo(f"{session.id}  [{session.status}]  {session.title}  next={session.next_run_at}")
        return
    if not session_id.strip():
        raise _die("--session-id is required for this action")
    if normalized in {"pause", "resume", "stop"}:
        status = {"pause": "paused", "resume": "active", "stop": "cancelled"}[normalized]
        updated = store.set_status(session_id, status)
        _ok(f"deliberation {updated.id} is now {updated.status}")
        return
    if normalized == "updates":
        updates = store.updates(session_id)
        if not updates:
            typer.echo("no user-visible updates yet")
            return
        for item in reversed(updates):
            typer.echo(f"[{item.created_at}]\n{item.text}\n")
        return
    raise _die("unknown action", hint="use start, list, pause, resume, stop, or updates")


@app.command("telegram", help="run the loop with a Telegram long-poll bot (VIGIL_TELEGRAM_TOKEN)")
def telegram() -> None:
    cfg = _config()
    if not demesne_exists(cfg.demesne_root):
        raise _die(f"no demesne at {cfg.demesne_root}", hint="run `vigil up` to create and start one")
    from vigil.gateway.adapters.telegram import TelegramAdapter
    from vigil.gateway.router import DeliveryRouter
    from vigil.gateway.telegram_bot import TelegramBot
    from vigil.providers.secrets import SecretStore

    store = SecretStore.detect(cfg.demesne_root / "vault")
    token = os.environ.get("VIGIL_TELEGRAM_TOKEN") or store.get("telegram:api_key") or ""
    token = token.strip()
    if not token:
        token = getpass.getpass("Telegram bot token (BotFather's /newbot token): ")
        if not token:
            typer.secho("no token given — aborting", fg="red")
            raise typer.Exit(code=1)
        store.set("telegram:api_key", token)
        typer.secho("token stored (never written to config files)", fg="green")

    adapter = TelegramAdapter(token=token)
    router = DeliveryRouter()
    allowed = _telegram_allowlist(cfg)

    async def speak_sink(params: dict) -> str:
        ctx = params.get("context_key", "")
        text = params.get("text", "")
        if not ctx.startswith("telegram:") or not text:
            return "ok"
        plan = router.plan("telegram", text)
        for chunk in plan["chunks"]:
            await adapter.send_chunk(
                chunk, context_key=ctx, silent=plan["silent"], group=plan
            )
        router.mark_sent(plan["group_id"])
        return "ok"

    ack_adapters = {"telegram": adapter}
    runtime = _build_core_runtime(cfg, interactive=True, speak_sink=speak_sink, ack_adapters=ack_adapters)
    bot = TelegramBot(adapter, runtime.core.sensorium, allowed_chats=allowed, offset_path=cfg.demesne_root / "hearth" / "telegram_offset.json")

    typer.echo("telegram intake online; VIGIL is listening on the channel.")

    async def main() -> None:
        await asyncio.gather(_run_core_runtime(runtime), bot.daemon())

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("telegram run interrupted; continuity state persisted")
        asyncio.run(runtime.core.stop())
    except Exception as exc:  # noqa: BLE001 - end with a readable message, not a raw traceback
        log.exception("telegram run failed")
        with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort final checkpoint
            asyncio.run(runtime.core.stop())
        raise _die(
            f"the telegram session ended after an error ({type(exc).__name__})",
            hint="continuity was persisted — run `vigil telegram` to resume",
        ) from exc


def _launch_cui(cfg: Config) -> None:
    """Assemble the chat runtime and start the Textual interface."""
    from vigil.cui.app import ApprovalCenter, CuiApp
    from vigil.executor.executor import Approval

    center = ApprovalCenter()
    bridge = _ChatBridge(cfg, approvals=center)

    async def approve(act: Any, risk: str) -> Approval:
        ok = await asyncio.to_thread(center.await_decision, act, risk)
        return Approval(approved=ok, channel="cui", by="operator")

    try:
        runtime = _build_core_runtime(
            cfg,
            interactive=True,
            approve_high=lambda act: approve(act, "HIGH"),
            approve_critical=lambda act: approve(act, "CRITICAL"),
            speak_sink=bridge.deliver_speak,
            ack_adapters={"cui": bridge.ack_adapter()},
        )
    except Exception as exc:  # noqa: BLE001
        raise _die(f"cannot start the core: {exc}", hint="run `vigil doctor` for details") from exc
    bridge.attach(runtime)
    from vigil.surface import SurfaceController
    bridge.attach_surface(SurfaceController(cfg, runtime, bridge, lang=_detect_lang()))

    typer.secho(f"{display_name()} {__version__} — say hello, or press ctrl+k for commands", fg="cyan")
    CuiApp(
        runtime=bridge,
        state_loader=bridge.status,
        message_loader=bridge.pending_lines,
        transcript_loader=bridge.transcript,
        approval_loader=bridge.pending_approvals,
        approval_decider=bridge.decide_approval,
    ).run()


# --------------------------------------------------------------------------- #
# runtime assembly
# --------------------------------------------------------------------------- #
@dataclass
class _CoreRuntime:
    """One assembled core runtime, shared by ``run``, ``cui`` and ``telegram``."""

    cfg: Config
    root: Path
    store: Any
    registry: Any
    memory: Any
    core: Any
    specialists: Any
    undercurrent: Any
    deliberation: Any
    agency: Any


def _build_core_runtime(
    cfg: Config,
    *,
    dry: bool = False,
    interactive: bool = False,
    approve_high: Callable[[Any], Awaitable[Any]] | None = None,
    approve_critical: Callable[[Any], Awaitable[Any]] | None = None,
    speak_sink: Callable[[dict], Awaitable[str]] | None = None,
    ack_adapters: dict[str, Any] | None = None,
) -> _CoreRuntime:
    """Assemble a complete runtime: sensorium, loom, creed, core, executor.

    ``interactive`` tightens the metronome so chat replies arrive promptly.
    HIGH/CRITICAL acts are refused by default unless ``approve_*`` callbacks
    are given (``vigil run`` overrides them with the operator console).
    ``speak_sink`` receives `speak` acts for user-facing responses.
    ``ack_adapters`` are channel adapters for pre-task acknowledgments.
    """
    from vigil.agency.coding import CodingGuard
    from vigil.agency.communication import CommunicationSteward
    from vigil.agency.executive import ExecutiveController
    from vigil.agency.initiative import InitiativeEngine
    from vigil.agency.lifecycle import EngagementLifecycle
    from vigil.agency.store import AgencyStore
    from vigil.agency.verification import VerificationEngine
    from vigil.agent.orchestrator import GoalOrchestrator
    from vigil.agent.store import GovernanceStore
    from vigil.common.loom import Creed, Loom
    from vigil.common.memorydb import MemoryStore
    from vigil.core.bazaar import Bazaar
    from vigil.core.core import VigilCore
    from vigil.core.cortex import Cortex
    from vigil.core.metronome import Metronome
    from vigil.core.vitals import Vitals
    from vigil.deliberation.service import DeliberationScheduler, DeliberationStore
    from vigil.executor.executor import Approval, Executor, PolicyGate
    from vigil.gateway.ack import AckConfig, ResponseCoordinator, build_ack_responder
    from vigil.providers.registry import ProviderRegistry
    from vigil.providers.secrets import SecretStore
    from vigil.savant.savant import SavantSupervisor
    from vigil.sensorium.sensorium import Sensorium
    from vigil.sleep.sleep import SleepPipeline
    from vigil.specialists.flamingo import default_flamingo_executors
    from vigil.specialists.orchestrator import SpecialistDelegateRouter
    from vigil.specialists.service import SpecialistService
    from vigil.undercurrent.undercurrent import Undercurrent

    root = cfg.demesne_root
    store = SecretStore.detect(root / "vault")
    registry = ProviderRegistry(config=cfg, secrets=store)
    memory = MemoryStore(root / "memory" / "memory.db")
    sensorium = Sensorium()
    loom = Loom(root)
    undercurrent = Undercurrent(
        memory=memory,
        sensorium=sensorium,
        loom=loom,
        interval_seconds=cfg.autonomy_interval_seconds(),
    )
    creed = Creed(root)
    interval_max = float(cfg.get("metronome", "interval_max_seconds", default=60.0))
    if interactive:
        interval_max = min(interval_max, 5.0)
    metronome = Metronome(
        interval_min=float(cfg.get("metronome", "interval_min_seconds", default=2.0)),
        interval_max=interval_max,
    )
    vitals = Vitals.load(root)
    bazaar = Bazaar()

    async def llm(prompt: str, purpose: str, images: list[dict[str, str]] | None = None) -> str:
        return await registry.complete(purpose, prompt, images=images)

    async def deny(_act: Any) -> Approval:
        return Approval(approved=False)

    gate = PolicyGate(
        decide=approve_high or deny,
        critical_decide=approve_critical or deny,
    )
    parse_retries = int(cfg.get("core", "parse_retries_cortex", default=10))
    cortex = Cortex(llm=None if dry else llm, parse_retries=parse_retries)
    if ack_adapters is not None:
        coordinator = ResponseCoordinator(
            timeout=float(cfg.get("gateway", "ack", "timeout_seconds", default=3.5))
        )
    else:
        coordinator = None
    if speak_sink is not None and coordinator is not None:
        user_sink = speak_sink

        async def coordinated_speak(params: dict) -> str:
            context_key = str(params.get("context_key", ""))
            reply_key = str(params.get("reply_key", "")).strip() or context_key
            try:
                return await user_sink(params)
            finally:
                # Retire only the acknowledgement for this inbound event. Two
                # messages in one thread must retain independent pending replies.
                if reply_key:
                    coordinator.announce(reply_key)

        speak_sink = coordinated_speak
    savant_supervisor = SavantSupervisor(demesne_root=root)
    action_workspace = Path(os.environ.get("VIGIL_ACTION_WORKSPACE", str(root))).expanduser().resolve()
    action_workspace.mkdir(parents=True, exist_ok=True)
    specialist_service = SpecialistService(
        memory=memory, complete=None if dry else llm, executors=default_flamingo_executors()
    )
    specialist_router = SpecialistDelegateRouter(specialist_service)
    governance_store = GovernanceStore(memory)
    agency_store = AgencyStore(governance_store)
    agency_enabled = bool(cfg.get("agency", "enabled", default=False))
    coding_enabled = agency_enabled and bool(cfg.get("agency", "coding", "enabled", default=False))
    coding_guard = CodingGuard(store=agency_store) if coding_enabled else None
    executor = Executor(
        workspace=action_workspace,
        memory=memory,
        gate=gate,
        specialist_delegate=specialist_router.delegate,
        speak_sink=speak_sink,
        savant_fetch=savant_supervisor.fetch,
        savant_spawn=lambda params: savant_supervisor.spawn(
            kind=str(params.get("kind", "")),
            charge=str(params.get("charge", "")),
            payload=params.get("payload"),
        ),
        coding_guard=coding_guard,
    )
    executor.sandbox.apply_overrides(cfg.sandbox_overrides())
    executor.set_mode(cfg.permission_mode)
    executor.set_tools(cfg.tools_enabled())
    executor.set_autonomy_policy(cfg.autonomy_action_policy())
    work_area_manager = WorkAreaManager(
        demesne_root=root,
        executor=executor,
        store=governance_store,
        primary_workspace=action_workspace,
    )
    work_area_manager.ensure_primary()
    governed_orchestrator = GoalOrchestrator(
        store=governance_store,
        executor=executor,
        owner_id="local-owner",
        work_areas=work_area_manager.area_modes,
    )
    lifecycle = EngagementLifecycle(store=agency_store, orchestrator=governed_orchestrator)
    initiative = InitiativeEngine(store=agency_store, enabled=agency_enabled)
    communication = CommunicationSteward(
        store=agency_store,
        enabled=agency_enabled and bool(cfg.get("agency", "communication", "enabled", default=False)),
    )
    executive = ExecutiveController(
        store=agency_store, lifecycle=lifecycle, orchestrator=governed_orchestrator, cortex=cortex,
        verification=VerificationEngine(store=agency_store), communication=communication,
        max_actions=int(cfg.get("agency", "max_actions_per_activation", default=6)),
        max_model_rounds=int(cfg.get("agency", "max_model_rounds_per_activation", default=4)),
        max_seconds=int(cfg.get("agency", "max_activation_seconds", default=300)),
    ) if agency_enabled else None
    deliberation_store = DeliberationStore(memory.db)
    deliberation = DeliberationScheduler(store=deliberation_store, sensorium=sensorium)
    sleep_runner = SleepPipeline(memory=memory, loom=loom, creed=creed)
    core = VigilCore(
        demesne_root=root,
        memory=memory,
        sensorium=sensorium,
        loom=loom,
        creed=creed,
        metronome=metronome,
        vitals=vitals,
        bazaar=bazaar,
        cortex=cortex,
        executor=executor,
        governed_orchestrator=governed_orchestrator,
        sleep_runner=sleep_runner,
        deliberation_store=deliberation_store,
        initiative_engine=initiative if agency_enabled else None,
        executive_controller=executive,
        idle_chat_enabled=(
            cfg.autonomy_enabled
            and bool(cfg.get("agency", "idle_chat_enabled", default=False))
        ),
        idle_chat_context_key=str(
            cfg.get("agency", "idle_chat_context_key", default="cli:local:session_default")
        ),
        max_acts_per_thought=int(cfg.get("core", "max_acts_per_thought", default=0)),
    )
    executor.bind_sleep_request(core.request_sleep)

    # Set up pre-task acknowledgment responder
    if ack_adapters is not None:
        ack_cfg = AckConfig(
            enabled=cfg.get("gateway", "ack", "enabled", default=AckConfig().enabled),
            model_override=cfg.get("gateway", "ack", "model_override", default=None),
        )
        sensorium.on_user_event = build_ack_responder(
            llm=llm,
            vitals_provider=lambda: vitals.snapshot(),
            adapters=ack_adapters,
            config=ack_cfg,
            coordinator=coordinator,
        )

    return _CoreRuntime(
        cfg=cfg,
        root=root,
        store=store,
        registry=registry,
        memory=memory,
        core=core,
        specialists=specialist_service,
        undercurrent=undercurrent,
        deliberation=deliberation,
        agency={"store": agency_store, "lifecycle": lifecycle, "initiative": initiative, "communication": communication, "executive": executive},
    )

async def _run_core_runtime(
    runtime: _CoreRuntime,
    *,
    ticks: int | None = None,
    stop_when: Callable[[], bool] | None = None,
) -> None:
    """Run one core with its autonomous trigger in every long-lived surface."""
    undercurrent = runtime.undercurrent if runtime.cfg.autonomy_enabled else None
    deliberation = runtime.deliberation if runtime.cfg.autonomy_enabled else None
    tasks = [
        asyncio.create_task(undercurrent.run(), name="vigil_undercurrent")
        for undercurrent in (undercurrent,)
        if undercurrent is not None
    ]
    if deliberation is not None:
        tasks.append(
            asyncio.create_task(
                deliberation.run(pause_when=runtime.core.is_paused),
                name="vigil_deliberation",
            )
        )
    try:
        await runtime.core.run(ticks=ticks, stop_when=stop_when)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


# --------------------------------------------------------------------------- #
# CUI bridge
# --------------------------------------------------------------------------- #
class _CuiAckAdapter:
    """Minimal adapter for CUI acknowledgments - prints to pending lines."""

    channel = "cui"

    def __init__(self, speak_sink: Callable[[dict], Awaitable[str]]) -> None:
        self._speak_sink = speak_sink

    async def send(self, payload: Any) -> dict[str, Any]:
        await self._speak_sink({"context_key": payload.context_key, "text": payload.text})
        return {"status": "ok"}

    async def send_chunk(
        self, chunk: str, *, context_key: str, silent: bool = False, group: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return await self.send(
            type("Payload", (), {"text": chunk, "context_key": context_key, "options": {}})()
        )

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        return {}

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        return {}


class _ChatBridge:
    """Runtime behind the CUI: live bindings, the loop, chat replies and approvals.

    Reads bindings read-only; any change made from the interface (ctrl+p,
    ctrl+m) is recorded through the explicit ``cui`` consent channel and
    persisted to ``hearth/providers.json`` (Section 0.1). User messages are
    high-salience sensorium events; replies arrive via the executor's speak
    sink. HIGH/CRITICAL act approvals are routed through the approval center
    and answered from the UI.
    """

    CUI_CONTEXT = "cui:local:session_default"
    display_providers = ("openai", "anthropic", "mistral", "ollama", "nim")
    thinking_levels = ("low", "medium", "high")

    def __init__(self, cfg: Config, *, approvals: Any | None = None) -> None:
        from vigil.cui.app import ApprovalCenter
        from vigil.providers.registry import ENDPOINTS

        self._cfg = cfg
        self._runtime: _CoreRuntime | None = None
        self._endpoints = ENDPOINTS
        self._provider = self._bound_provider()
        self._running = False
        self._pending_msgs: list[dict[str, str]] = []
        self._busy = False
        self._busy_mark = 0
        self._approvals: Any = approvals if approvals is not None else ApprovalCenter()
        self._speak_listeners: list[Callable[[dict], Any]] = []
        self._loom_cache: tuple[float, int] = (0.0, 0)
        self._surface: Any = None

    def attach(self, runtime: _CoreRuntime) -> None:
        self._runtime = runtime
        self._provider = self._bound_provider()

    def attach_surface(self, surface: Any) -> None:
        self._surface = surface

    def open_dashboard(self) -> str:
        if self._surface is None:
            raise RuntimeError("localhost surface is unavailable")
        return str(self._surface.open_dashboard())

    def theater_report(self) -> str:
        if self._surface is None:
            return "THEATER / surface not attached"
        return str(self._surface.theater_report())

    def activity_report(self) -> str:
        if self._surface is None:
            return "ACTIVITY / surface not attached"
        return str(self._surface.activity_report())

    def settings_report(self) -> str:
        if self._surface is None:
            return "SETTINGS / surface not attached"
        return str(self._surface.settings_report())

    def close_surface(self) -> None:
        if self._surface is not None:
            self._surface.close()
    @property
    def approval_center(self) -> Any:
        return self._approvals

    def add_speak_listener(self, listener: Callable[[dict], Any]) -> None:
        """Mirror replies to an attached operator surface without duplicating the core."""
        if listener not in self._speak_listeners:
            self._speak_listeners.append(listener)
    def _bound_provider(self) -> str:
        runtime = self._runtime
        if runtime is None:
            return self._cfg.get("providers", "default_provider", default="openai")
        try:
            provider, _ = runtime.registry.purpose_model("cortex")
            return provider
        except Exception:  # noqa: BLE001 - fall back to config default
            return self._cfg.get("providers", "default_provider", default="openai")

    # --- message emission -----------------------------------------------------
    def emit_message(self, kind: str, text: str) -> None:
        self._pending_msgs.append({"kind": kind, "text": text})

    async def deliver_speak(self, params: dict) -> str:
        """Deliver replies to the CUI and any attached localhost surface."""
        try:
            ctx = str(params.get("context_key", ""))
            text = str(params.get("text", ""))
            if ctx.startswith("cui:") or not ctx:
                self.emit_message("vigil", text)
            for listener in tuple(self._speak_listeners):
                try:
                    outcome = listener(params)
                    if inspect.isawaitable(outcome):
                        await outcome
                except Exception:  # noqa: BLE001 - a secondary view cannot stop delivery
                    log.exception("secondary surface speak delivery failed")
            return "ok"
        finally:
            # a failed delivery must never leave either surface stuck in thinking
            self._busy = False
    def ack_adapter(self) -> _CuiAckAdapter:
        return _CuiAckAdapter(self.deliver_speak)

    def set_paused(self, paused: bool) -> dict[str, bool]:
        """Pause or resume the shared core from the terminal surface."""
        runtime = self._runtime
        if runtime is None:
            raise RuntimeError("VIGIL core is not running")
        core = runtime.core
        changed = bool(core.pause() if paused else core.resume())
        return {"paused": bool(core.is_paused()), "changed": changed}

    # --- durable engagements --------------------------------------------------
    def _agency(self) -> dict[str, Any]:
        runtime = self._runtime
        agency = getattr(runtime, "agency", None) if runtime is not None else None
        if not isinstance(agency, dict):
            raise RuntimeError("engagement runtime is not available")
        return agency

    def engagement_report(self) -> str:
        store = self._agency()["store"]
        rows = store.engagements()
        if not rows:
            return "ENGAGEMENTS / none"
        return "ENGAGEMENTS / " + " · ".join(
            f"{item.id}[{item.status.value}] {item.title}" for item in rows[:12]
        )

    def engagement_control(self, engagement_id: str, action: str) -> dict[str, str]:
        lifecycle = self._agency()["lifecycle"]
        if action == "pause":
            result = lifecycle.pause(engagement_id)
        elif action == "resume":
            result = lifecycle.resume(engagement_id)
        elif action == "cancel":
            result = lifecycle.abandon(engagement_id, "cancelled by CUI operator")
        else:
            raise ValueError("engagement action must be pause, resume, or cancel")
        return {"id": result.id, "status": result.status.value}

    def autonomy_report(self) -> str:
        agency = self._agency()
        store = agency["store"]
        return (
            "AUTONOMY / "
            f"configured={bool(self._cfg.get('agency', 'enabled', default=False))} "
            f"paused={store.autonomy_paused('local-owner')} "
            f"active={len(store.recoverable_engagements())}"
        )

    def set_autonomy_paused(self, paused: bool) -> dict[str, bool]:
        agency = self._agency()
        agency["store"].governance.set_preference("local-owner", "agency_paused", paused, source="user")
        return {"paused": agency["store"].autonomy_paused("local-owner")}

    # --- status bar -----------------------------------------------------------
    def status(self) -> dict[str, Any]:
        warnings: list[str] = []
        provider = model = "-"
        runtime = self._runtime
        if runtime is not None:
            try:
                provider, model = runtime.registry.purpose_model("cortex")
            except Exception as exc:  # noqa: BLE001 - the status bar must never crash
                warnings.append(str(exc))
            if provider in ("openai", "anthropic", "mistral") and not runtime.store.get(
                f"{provider}:api_key"
            ):
                warnings.append(f"no {provider} API key — run `vigil setup`")
            if self._busy and self._busy_mark and runtime.core.loom.size() > self._busy_mark:
                self._busy = False
        pause_reader = getattr(getattr(runtime, "core", None), "is_paused", None)
        paused = bool(pause_reader()) if callable(pause_reader) else False
        return {
            "phase": "paused" if paused else ("thinking" if self._busy else ("running" if self._running else "idle")),
            "provider": provider,
            "model": model,
            "vitals": self._vitals_snapshot(),
            "purposes": self._purposes(),
            "ticks": self._tick_count(),
            "loom": self._loom_count(),
            "demesne": str(self._cfg.demesne_root),
            "warnings": warnings,
            "busy": self._busy,
            "paused": paused,
            "permission_mode": self.permission_mode(),
        }

    def _vitals_snapshot(self) -> dict[str, Any]:
        runtime = self._runtime
        if runtime is None:
            return {}
        try:
            return runtime.core.vitals.snapshot()
        except Exception:  # noqa: BLE001
            return {}

    def _purposes(self) -> dict[str, str]:
        runtime = self._runtime
        if runtime is None:
            return {}
        try:
            return runtime.registry.purposes()
        except Exception:  # noqa: BLE001
            return {}

    def _tick_count(self) -> int:
        runtime = self._runtime
        if runtime is None:
            return 0
        try:
            return int(runtime.core.state.tick_count)
        except Exception:  # noqa: BLE001
            return 0

    def _loom_count(self) -> int:
        runtime = self._runtime
        if runtime is None:
            return 0
        now = time.monotonic()
        if now - self._loom_cache[0] < 10.0:
            return self._loom_cache[1]
        try:
            size = runtime.core.loom.size()
        except Exception:  # noqa: BLE001
            size = 0
        self._loom_cache = (now, size)
        return size

    # --- provider / model pickers --------------------------------------------
    def provider_options(self) -> list[tuple[str, str]]:
        return [(p, f"endpoint: {self._endpoint(p)}") for p in self.display_providers]

    def _endpoint(self, provider: str) -> str:
        base = self._endpoints.get(provider)
        if provider == "nim" and self._runtime is not None:
            base = self._runtime.registry._endpoint("nim") or base  # noqa: SLF001
        return base or "openai-compatible"

    def select_provider(self, provider: str) -> None:
        if provider in self.display_providers:
            self._provider = provider
            log.info("cui: provider choice staged: %s", provider)

    def model_options(self) -> list[tuple[str, str]]:
        if self._runtime is None:
            return []
        models = _fetch_models_sync(self._runtime.registry, self._provider)
        return [(m.model_id, f"tier={m.tier} ctx={m.context_window or '?'}") for m in models]

    def select_model(self, model_id: str) -> None:
        if self._runtime is None:
            return
        self._runtime.registry.bind(
            purpose="cortex",
            provider=self._provider,
            model_id=model_id,
            consent_channel="cui",
        )
        log.info("cui: cortex bound -> %s:%s", self._provider, model_id)
        self.emit_message("system", f"cortex bound to {self._provider}:{model_id}")

    # --- thinking level -------------------------------------------------------
    def thinking_level(self) -> str:
        return str(self._cfg.get("core", "thinking_level", default="medium"))

    def thinking_options(self) -> list[tuple[str, str]]:
        descriptions = {
            "low": "fastest replies, minimal reasoning",
            "medium": "balanced reasoning (default)",
            "high": "deepest reasoning, slower responses",
        }
        current = self.thinking_level()
        return [
            (level, f"{descriptions[level]} (current)" if level == current else descriptions[level])
            for level in self.thinking_levels
        ]

    def select_thinking_level(self, level: str) -> None:
        if level not in self.thinking_levels:
            raise ValueError("thinking level must be low, medium, or high")
        self._cfg.data.setdefault("core", {})["thinking_level"] = level
        # Persist like every other operator decision so a restart cannot
        # silently revert it.
        self._persist_cfg()
        log.info("cui: thinking level set to %s", level)
        self.emit_message("system", f"thinking level set to {level}")

    # --- approvals ------------------------------------------------------------
    def pending_approvals(self) -> list[dict[str, Any]]:
        return self._approvals.pending()

    def decide_approval(self, proposal_id: str, ok: bool) -> None:
        resolved = self._approvals.decide(proposal_id, ok)
        if resolved:
            verdict = "granted" if ok else "denied"
            self.emit_message("system", f"approval {verdict}: {proposal_id}")

    # --- permissions ----------------------------------------------------------
    def permission_mode(self) -> str:
        executor = self._executor()
        if executor is not None and hasattr(executor, "current_mode"):
            try:
                return str(executor.current_mode())
            except Exception:  # noqa: BLE001
                pass
        return self._cfg.permission_mode

    def set_permission_mode(self, mode: str) -> str:
        executor = self._executor()
        if executor is None:
            raise RuntimeError("no executor available")
        executor.set_mode(mode)
        self._cfg.set_permission_mode(mode)
        self._persist_cfg()
        if hasattr(executor, "apply_sandbox_overrides"):
            executor.apply_sandbox_overrides(self._cfg.sandbox_overrides())
        self.emit_message("system", f"permission mode set to {mode}")
        return self.permission_mode()

    def _persist_cfg(self) -> None:
        """Persist permission decisions so a restart cannot silently revert them."""
        path = self._cfg.path or (self._cfg.demesne_root / "hearth" / "config.yaml")
        self._cfg.path = path
        self._cfg.save(path)

    # --- tool capabilities ---------------------------------------------------
    def tool_catalog(self) -> list[dict]:
        """Metadata for every tool the operator can enable or disable."""
        from vigil.executor.tools import tool_catalog

        return tool_catalog()

    def tools_enabled(self) -> set[str]:
        """The act types the shared executor currently allows."""
        executor = self._executor()
        if executor is not None and hasattr(executor, "enabled_tools"):
            try:
                return set(executor.enabled_tools())
            except Exception:  # noqa: BLE001
                pass
        return self._cfg.tools_enabled()

    def set_tools(self, enabled: list[str]) -> dict:
        """Apply a validated tool selection to the executor and config."""
        from vigil.executor.tools import normalize_tools

        tools = normalize_tools(enabled)
        executor = self._executor()
        if executor is None:
            raise RuntimeError("no executor available")
        if hasattr(executor, "set_tools"):
            executor.set_tools(tools)
        self._cfg.set_tools_enabled(sorted(tools))
        # Persist exactly like the web dashboard does; an in-memory-only
        # grant used to vanish on the next VIGIL restart.
        self._persist_cfg()
        self.emit_message(
            "system",
            f"tools updated: {'enabled' if tools else 'disabled all'} "
            f"({', '.join(sorted(tools)) or 'none'})",
        )
        return {"tools": sorted(tools), "catalog": self.tool_catalog()}

    def tools_report(self) -> str:
        """Terminal-safe summary of the current tool policy."""
        from vigil.executor.tools import tools_summary

        enabled = self.tools_enabled()
        return "TOOLS / " + tools_summary(enabled)

    def _executor(self) -> Any:
        runtime = self._runtime
        if runtime is None:
            return None
        return getattr(getattr(runtime, "core", None), "executor", None)

    # --- loop + chat ----------------------------------------------------------
    def cui_input(self, text: str) -> None:
        runtime = self._runtime
        if runtime is None:
            return
        event = runtime.core.sensorium.normalize(
            source="cui",
            channel="cui",
            context_key=self.CUI_CONTEXT,
            salience=0.95,
            payload={"text": text},
        )
        runtime.core.sensorium.emit(event)
        self._busy = True
        self._busy_mark = runtime.core.loom.size()
        log.info("cui event submitted: %s", text[:64])

    def pending_lines(self) -> list[dict[str, str]]:
        lines = self._pending_msgs
        self._pending_msgs = []
        return lines

    def transcript(self, limit: int = 60) -> list[dict[str, str]]:
        """Replay recent loom events for this session so a restarted CUI
        recovers the conversation (context is loaded, not lost)."""
        runtime = self._runtime
        if runtime is None:
            return []
        lines: list[dict[str, str]] = []
        for entry in runtime.core.loom.window(limit + 200):
            if entry.get("context_key") != self.CUI_CONTEXT:
                continue
            kind = entry.get("kind")
            content = str(entry.get("content", ""))
            if kind == "event" and content.startswith("user (cui):"):
                lines.append({"kind": "user", "text": content[len("user (cui):"):].strip()})
            elif kind == "act":
                if entry.get("act_type") == "speak" and entry.get("speak_text"):
                    lines.append({"kind": "vigil", "text": str(entry["speak_text"])})
                else:
                    lines.append({"kind": "act", "text": content})
        return lines[-limit:]

    async def start_loop(self) -> None:
        if self._runtime is None:
            return
        self._running = True
        undercurrent = getattr(self._runtime, "undercurrent", None)
        undercurrent_task = (
            asyncio.create_task(undercurrent.run(), name="cui_undercurrent")
            if undercurrent is not None and self._runtime.cfg.autonomy_enabled
            else None
        )
        try:
            await self._runtime.core.run()
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):  # noqa: BLE001
                await self._runtime.core.stop()
            raise
        except Exception as exc:  # noqa: BLE001 - a loop crash must not kill the CUI
            log.exception("core loop failed; keeping the interface alive")
            self.emit_message(
                "system",
                "the loop hit an error — continuity was persisted; keep talking, or "
                f"restart the session with `vigil` ({type(exc).__name__})",
            )
            with contextlib.suppress(Exception):  # noqa: BLE001
                await self._runtime.core.stop()
        finally:
            if undercurrent_task is not None:
                undercurrent_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await undercurrent_task
            self._running = False


def _telegram_allowlist(cfg: Config) -> set[str] | None:
    """Optional chat-id allowlist from config or the environment."""
    raw = str(
        cfg.get("telegram", "allowed_chats", default="")
        or os.environ.get("VIGIL_TELEGRAM_CHATS", "")
    )
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    return ids or None


def _fetch_models_sync(registry: Any, provider: str, timeout: float = 25.0) -> list[Any]:
    """Bridge the async model listing into synchronous callbacks."""

    outcome: dict[str, Any] = {"models": [], "error": None}

    def runner() -> None:
        try:
            outcome["models"] = asyncio.run(registry.fetch_models(provider))
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if thread.is_alive():
        log.warning("model listing for %r timed out", provider)
        return []
    if outcome["error"] is not None:
        log.warning("cannot list models for %r: %s", provider, outcome["error"])
    return outcome["models"]


def _run_loop(*, ticks: int | None, dry: bool, cfg: Config) -> None:
    from vigil.executor.executor import Approval

    async def approve_high(act: Any) -> Any:
        ok = typer.confirm(f"approve {act.type}: {act.reason}?", default=False)
        return Approval(approved=ok, channel="cli", by="operator")

    async def approve_critical(act: Any) -> Any:
        typer.secho(f"CRITICAL {act.type} cannot run unattended", fg="red")
        return Approval(approved=False)

    runtime = _build_core_runtime(
        cfg,
        dry=dry,
        approve_high=approve_high,
        approve_critical=approve_critical,
    )
    try:
        asyncio.run(_run_core_runtime(runtime, ticks=ticks))
    except KeyboardInterrupt:
        log.info("loop interrupted; persisting continuity state")
        try:
            asyncio.run(runtime.core.stop())
        except Exception:  # noqa: BLE001 - best-effort final checkpoint
            log.warning("final continuity checkpoint failed", exc_info=True)
    except Exception as exc:  # noqa: BLE001 - end readable, never a raw traceback
        log.exception("core loop failed")
        try:
            asyncio.run(runtime.core.stop())
        except Exception:  # noqa: BLE001 - best-effort final checkpoint
            log.warning("final continuity checkpoint failed", exc_info=True)
        typer.secho(
            f"the loop ended after an error ({type(exc).__name__})", fg="red", bold=True
        )
        typer.secho(
            "  hint: continuity was persisted — run `vigil doctor`, then `vigil` to resume",
            fg="yellow",
        )
        raise typer.Exit(code=1) from exc


def main() -> None:
    configure_logging()
    app()


if __name__ == "__main__":
    main()
