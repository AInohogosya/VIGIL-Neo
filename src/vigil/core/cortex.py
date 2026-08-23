"""The Cortex: primary thought loop (Sections 5.1, 10)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from vigil.common.log import get_logger
from vigil.common.redact import redact
from vigil.common.schema import Act, Thought, validate_act

log = get_logger("cortex")

# The primary LLM callable. ``images`` is optional keyword input so injected
# test doubles with the historical two-argument signature keep working.
LLMComplete = Callable[..., Awaitable[str]]

# Appended when a previous reply could not be parsed, so the retry steers the
# model back to the required JSON object instead of letting it drift again.
RETRY_HINT = (
    "\n\nNote: your previous reply could not be parsed as the required JSON "
    'object. Reply once more with ONLY the JSON object: {"thought": string, '
    '"reasoning": string, "acts": [{"type": string, "reason": string, '
    '"params": object}]}. When changing a source file, include the full concrete '
    'source text in the patch or shell command; never use a description, ellipsis, '
    'or placeholder.'
)

class Cortex:
    """Composes one primary thought at a time (invariant 5.1.2).

    ``parse_retries`` is the number of extra LLM calls made when the model
    output is garbled or fails validation. One retry is the default: a transient
    model blunder gets a second chance before the thought degrades to a murmur.
    """

    def __init__(self, llm: LLMComplete | None = None, *, parse_retries: int = 10) -> None:
        self.llm = llm
        self.parse_retries = max(0, int(parse_retries))
        self._thinking = False

    @property
    def busy(self) -> bool:
        return self._thinking

    @staticmethod
    def compose_prompt(
        *,
        creed: str,
        instincts: str,
        vitals: dict[str, Any],
        focus: dict[str, Any],
        loom_window: list[dict[str, Any]],
        conversation: list[dict[str, Any]] | None = None,
        memories: list[dict[str, Any]],
        grudges: list[dict[str, Any]],
        act_schemas: list[str],
        style_guidance: str,
        idle_guidance: str = "",
        tool_result: dict[str, Any] | None = None,
        continuation: bool = False,
        attachments: list[dict[str, Any]] | None = None,
    ) -> str:
        parts = [
            "=== THE CREED ===",
            creed,
            "",
            "=== INSTINCTS ===",
            instincts,
            "",
            "=== VITALS ===",
            json.dumps(vitals, indent=1, sort_keys=True),
            "",
            "=== FOCUS ===",
            json.dumps(focus, indent=1, sort_keys=True),
            "",
            "=== LOOM WINDOW ===",
            json.dumps(loom_window[-40:], indent=1, sort_keys=True, ensure_ascii=False),
            "",
            "=== CONVERSATION (THREAD HISTORY) ===",
            json.dumps(conversation or [], indent=1, sort_keys=True, ensure_ascii=False),
            "",
            "=== MEMORIES ===",
            json.dumps(memories[:12], indent=1, sort_keys=True, ensure_ascii=False),
            "",
            "=== GRUDGES ===",
            json.dumps(grudges[:12], indent=1, sort_keys=True, ensure_ascii=False),
            "",
            "=== ALLOWED ACTS ===",
            json.dumps(list(act_schemas or [])),
            "",
            "=== STYLE ===",
            style_guidance,
            "",
        ]
        if idle_guidance:
            parts.extend([
                "=== IDLE OPPORTUNITY ===",
                idle_guidance,
                "This focus is not an inbound user request and carries no fixed schedule. "
                "You are free to send a message now, but only if you genuinely choose to. "
                "Do not invent a task or force a message. "
                "If you speak, include exactly one useful, low-pressure \"speak\" act with the focus's context_key.",
                "",
            ])
        parts.extend([
            "=== RESPONSE PROTOCOL ===",
            "When the focus originates from a user intervention "
            "(source in cui/telegram/discord/whatsapp/wechat/web/cli), "
            "you MUST include a \"speak\" act with the user-facing reply "
            "in params.text AND include the focus's context_key in "
            "params.context_key. The \"thought\" field remains your internal reasoning. If the user explicitly requests multiple separate responses, emit one speak act per response in the requested order; multiple speak acts are allowed and MUST NOT be combined into one message.",
            "",
            'Respond with one JSON object: {"thought": string, "reasoning": string, '
            '"acts": [{"type": string, "reason": string, "params": object}]}. '
            "Every act MUST carry an explicit reason. A shell act is invalid unless params.command is a non-empty string. An edit act is invalid unless params.path and params.patch are present. For code creation, emit as many edit acts as the task requires: each edit act must carry the complete patch of exactly one concrete file. Never claim a file was created unless an edit or shell act carrying its actual parameters is included.",
            "Tool protocol: emit a tool act first, then consume its result in a later act. Canonical result fields are stdout, stderr, output, exit_code, ok, and error. In a speak act, use {{tool_output}} or {{shell_output}} in params.text; VIGIL expands these markers before delivery. Never emit unresolved placeholders or invent a tool result.",
        ])
        if continuation and tool_result is not None:
            parts.extend([
                "",
                "=== LAST TOOL RESULT ===",
                json.dumps(tool_result, indent=1, sort_keys=True, ensure_ascii=False),
                "The previous tool act has completed. Continue the same user task now. "
                "Do not repeat the completed tool act. Emit the next concrete act(s), "
                "including a speak act when the task is complete.",
            ])
        if attachments:
            described = ", ".join(
                str(item.get("name") or item.get("media_type") or "image")
                for item in attachments[:8]
            )
            parts.extend([
                "",
                "=== ATTACHED IMAGES ===",
                f"The focus carries {len(attachments)} image attachment(s): {described}. "
                "The actual image data is delivered with this request; read it from "
                "the images provided to you rather than from the JSON above.",
            ])
        return "\n".join(parts)

    async def think(self, prompt: dict[str, Any]) -> Thought | str:
        """Run the cortex. Returns a Thought, or a murmur string on any failure.

        Garbled or invalid output is retried up to ``parse_retries`` times —
        "let's try again" — before the reply degrades to a murmur.
        """
        if self._thinking:
            raise RuntimeError("cortex is already thinking")
        if self.llm is None:
            return "no LLM bound: thought deferred"
        self._thinking = True
        raw = ""
        attempts = self.parse_retries + 1
        attachments = [item for item in (prompt.get("attachments") or []) if isinstance(item, dict)]
        prompt = {key: value for key, value in prompt.items() if key != "attachments"}
        attachment_meta = [
            {"name": item.get("name"), "media_type": item.get("media_type")}
            for item in attachments
        ]
        try:
            text = await self._call_llm(self.compose_prompt(**prompt, attachments=attachment_meta), attachments)
            for attempt in range(attempts):
                if not isinstance(text, str):
                    text = str(text)
                raw = text
                log.info("cortex raw response: %s", redact(raw)[:12000])
                try:
                    thought = self._parse(text)
                    for act in thought.acts:
                        validate_act(act)
                    return thought
                except (json.JSONDecodeError, ValueError) as exc:
                    if attempt < attempts - 1:
                        log.warning(
                            "cortex output garbled (attempt %d/%d: %s); trying again",
                            attempt + 1,
                            attempts,
                            exc,
                        )
                        retry_prompt = (
                            self.compose_prompt(**prompt, attachments=attachment_meta)
                            + RETRY_HINT
                            + f"\nPrevious validation error: {exc}"
                        )
                        text = await self._call_llm(retry_prompt, attachments)
                        continue
                    log.warning(
                        "cortex output garbled after %d attempts (%s); storing as murmur",
                        attempts,
                        exc,
                    )
                    return raw or "murmur: unparseable cortex"
            return raw or "murmur: unparseable cortex"
        except json.JSONDecodeError as exc:
            log.warning("cortex output is not JSON (%s); storing as murmur", exc)
            return raw or "murmur: unparseable cortex"
        except ValueError as exc:
            log.warning("cortex thought failed validation (%s); storing as murmur", exc)
            return raw or "murmur: unparseable cortex"
        except TimeoutError:
            log.warning("cortex LLM timed out; storing as murmur")
            return raw or "murmur: cortex timeout"
        except Exception as exc:  # noqa: BLE001 - any provider failure degrades to a murmur, never raises
            log.warning("cortex thought failed (%s: %s); storing as murmur", type(exc).__name__, exc)
            return raw or f"murmur: cortex failure ({type(exc).__name__})"
        finally:
            self._thinking = False

    async def _call_llm(self, text: str, attachments: list[dict[str, Any]]) -> str:
        """Call the injected LLM, passing image data only when present.

        Legacy two-argument callables (tests, alternate runtimes) keep
        working: when they reject the ``images`` keyword the call is retried
        without it and a warning notes that images were dropped.
        """
        assert self.llm is not None
        if not attachments:
            return await self.llm(text, "cortex")
        images = [
            {"media_type": str(item.get("media_type") or "image/png"), "data": str(item.get("data") or "")}
            for item in attachments
            if item.get("data")
        ]
        if not images:
            return await self.llm(text, "cortex")
        try:
            return await self.llm(text, "cortex", images=images)
        except TypeError:
            log.warning("bound llm callable ignores image attachments; continuing text-only")
            return await self.llm(text, "cortex")

    @staticmethod
    def _parse(text: str) -> Thought:
        """Extract the final usable thought object from a model response.

        NVIDIA NIM reasoning models can discuss example JSON before emitting
        their answer. Scanning complete JSON boundaries avoids greedy matching,
        and retaining the last usable object prevents an illustrative placeholder
        command from being executed.
        """
        decoder = json.JSONDecoder()
        candidate: Thought | None = None
        for offset, char in enumerate(text):
            if char != "{":
                continue
            try:
                data, _ = decoder.raw_decode(text[offset:])
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict) or "thought" not in data or "reasoning" not in data:
                continue
            acts: list[Act] = []
            for item in data.get("acts") or []:
                if not isinstance(item, dict):
                    continue
                act_type = str(item.get("type") or "")
                params = dict(item.get("params") or {})
                patch = params.get("patch")
                if act_type == "edit" and isinstance(patch, list) and len(patch) == 1 and isinstance(patch[0], dict):
                    params["patch"] = patch[0]
                acts.append(
                    Act(
                        type=act_type,
                        reason=str(item.get("reason") or ""),
                        params=params,
                    )
                )
            placeholders = {"...", "<code>", "TODO"}
            if any(
                str(act.params.get("command", "")).strip() in placeholders
                for act in acts
            ):
                continue
            candidate = Thought(
                thought=str(data["thought"]),
                reasoning=str(data["reasoning"]),
                acts=acts,
            )
        if candidate is None:
            fenced = text.strip()
            if fenced.startswith("```"):
                first_newline = fenced.find("\n")
                closing = fenced.rfind("```")
                if first_newline != -1 and closing > first_newline:
                    stripped = fenced[first_newline + 1 : closing].strip()
                    try:
                        data = json.loads(stripped)
                    except json.JSONDecodeError as exc:
                        raise ValueError(
                            "no complete usable thought JSON object in LLM output"
                        ) from exc
                    if not isinstance(data, dict) or not {"thought", "reasoning"} <= data.keys():
                        raise ValueError(
                            "no complete usable thought JSON object in LLM output"
                        )
                    acts = [
                        Act(
                            type=str(item.get("type") or ""),
                            reason=str(item.get("reason") or ""),
                            params=dict(item.get("params") or {}),
                        )
                        for item in data.get("acts") or []
                        if isinstance(item, dict)
                    ]
                    candidate = Thought(
                        thought=str(data["thought"]), reasoning=str(data["reasoning"]), acts=acts
                    )
        if candidate is not None:
            return candidate
        raise ValueError("no complete usable thought JSON object in LLM output")
