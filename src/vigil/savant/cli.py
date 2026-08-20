"""Savant subprocess entry point (Section 15.4): returns a structured distillate.

Internal use only — ``SavantSupervisor`` spawns this as ``python -m
vigil.savant.cli <kind> <charge>``. The process reads the demesne config,
calls the model bound for the ``savants`` purpose, and prints one JSON
distillate object on stdout. Any failure prints nothing on stdout and exits
non-zero, which the supervisor surfaces as ``DistillateRejectedError``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from vigil.common.config import Config
from vigil.common.log import configure_logging, get_logger
from vigil.providers.registry import ProviderRegistry
from vigil.providers.secrets import SecretStore
from vigil.savant.savant import CHARGE_KINDS, normalize_savant_kind, validate_distillate

log = get_logger("savant")

PURPOSE_FALLBACKS = ("savants", "cortex")

CRAFT: dict[str, str] = {
    "code": (
        "You are a senior engineer. Write, extend, or fix code for the charge. "
        "Report exactly what you produced, how to run it, and what you did not verify."
    ),
    "refactor": (
        "You are a refactoring specialist. Analyze the given target, propose a safe "
        "refactor with concrete edits, and list verification steps. Never change "
        "public behavior silently."
    ),
    "test_debug": (
        "You are a debugging specialist. Given a failing behavior, isolate the cause, "
        "propose a fix with evidence, and list the tests or probes that prove it."
    ),
    "research": (
        "You are a researcher. Investigate the charge from the available context, "
        "and report findings with sources of evidence."
    ),
    "memory_audit": (
        "You are a memory archivist. Audit the given memory structures for "
        "duplication, staleness, and gaps; propose consolidation moves."
    ),
    "letter_draft": (
        "You are a careful correspondent. Draft the requested letter with precise, "
        "measured prose suited to the recipient."
    ),
}


def compose_prompt(kind: str, charge: str, payload: dict[str, Any] | None) -> str:
    parts = [
        "=== ROLE ===",
        CRAFT.get(kind, "You are a specialist savant of VIGIL."),
        "",
        f"=== CHARGE ({kind}) ===",
        charge,
        "",
        "=== PAYLOAD ===",
        json.dumps(payload or {}, indent=1, sort_keys=True, ensure_ascii=False),
        "",
        "=== RESPONSE PROTOCOL ===",
    ]
    if kind == "code":
        parts.append(
            'Respond with ONE JSON object exactly: {"claim": string, "evidence": [string, ...], '
            '"confidence": number between 0 and 1, "caveats": [string, ...], '
            '"artifacts": [{"path": string, "content": string}]}. For file creation or replacement, '
            "artifacts MUST contain the complete file content, without Markdown fences or omissions. "
            "Use the requested path when one is supplied. A conversational transcript is NOT acceptable."
        )
    else:
        parts.append(
            'Respond with ONE JSON object exactly: {"claim": string, "evidence": '
            '[string, ...], "confidence": number between 0 and 1, "caveats": '
            '[string, ...]}. The claim is your terse, concrete finding. Evidence '
            "lists what you checked or produced. Caveats list what you did not "
            "verify. A conversational transcript is NOT acceptable."
        )
    return "\n".join(parts)


def _purpose_bound(registry: ProviderRegistry, purpose: str) -> bool:
    try:
        registry.purpose_binding(purpose)
        return True
    except Exception:  # noqa: BLE001 - any binding failure means unbound
        return False


def _parse_json(text: str) -> dict[str, Any]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in savant output")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError(f"savant returned {type(data).__name__}, expected an object")
    return data


def load_registry(demesne: str | None) -> ProviderRegistry:
    """Build the registry for a demesne root (explicit, env, or default)."""
    cfg = Config()
    explicit = (
        str(Path(demesne).expanduser().resolve())
        if demesne
        else os.environ.get("VIGIL_DEMESNE") or str(Path.home() / ".local" / "share" / "vigil")
    )
    cfg.data["demesne_root"] = explicit
    config_path = cfg.demesne_root / "hearth" / "config.yaml"
    if config_path.exists():
        loaded = Config.load(config_path)
        cfg.data = loaded.data
        cfg.data["demesne_root"] = explicit
        cfg.path = loaded.path
    store = SecretStore.detect(cfg.demesne_root / "vault")
    return ProviderRegistry(config=cfg, secrets=store)


async def run_savant(
    *,
    kind: str,
    charge: str,
    payload: dict[str, Any] | None,
    registry: ProviderRegistry,
) -> dict[str, Any]:
    """Call the bound model and return a validated distillate."""
    kind = normalize_savant_kind(kind)
    if kind not in CHARGE_KINDS:
        raise ValueError(f"unknown savant kind {kind!r}")
    purpose = next((p for p in PURPOSE_FALLBACKS if _purpose_bound(registry, p)), None)
    if purpose is None:
        raise RuntimeError("no model bound for savants or cortex purposes")
    prompt = compose_prompt(kind, charge, payload)
    text = await registry.complete(purpose, prompt, max_tokens=8192 if kind == "code" else 2048)
    return validate_distillate(_parse_json(text))


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(prog="vigil.savant", description="savant subprocess")
    parser.add_argument("kind", choices=CHARGE_KINDS)
    parser.add_argument("charge", help="the one-line charge for the savant")
    parser.add_argument("--payload-json", default="", help="JSON payload forwarded by the core")
    parser.add_argument(
        "--demesne", default=None, help="explicit demesne root (defaults to the env or home)"
    )
    args = parser.parse_args(argv)

    async def _main() -> int:
        registry = load_registry(args.demesne)
        payload: dict[str, Any] | None = None
        if args.payload_json:
            try:
                payload = json.loads(args.payload_json)
            except json.JSONDecodeError:
                log.error("savant payload is not valid JSON")
                return 1
        try:
            distillate = await run_savant(
                kind=args.kind, charge=args.charge, payload=payload, registry=registry
            )
        except Exception as exc:  # noqa: BLE001 - stdout must stay clean on failure
            log.error("savant %s failed: %s", args.kind, exc)
            return 1
        print(json.dumps(distillate, ensure_ascii=False, sort_keys=True))
        return 0

    return asyncio.run(_main())


if __name__ == "__main__":
    sys.exit(main())
