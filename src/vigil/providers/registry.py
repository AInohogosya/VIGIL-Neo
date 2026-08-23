"""Provider registry and read-only model fetching (Sections 22, 25).

Provider config and model bindings live in ``hearth/providers.json``.
Fetching is read-only; any change goes through a ModelChangeProposal approved
by one of the consent channels (Section 0.1)."""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import httpx

from vigil.common.attachments import IMAGE_MEDIA_TYPES
from vigil.common.errors import GovernanceViolationError, ProviderError
from vigil.common.log import get_logger
from vigil.common.metrics import provider_model_fetch_total, provider_proposal_total
from vigil.common.naming import new_id
from vigil.providers.secrets import SecretStore

log = get_logger("providers")

PURPOSES = ("cortex", "undercurrent", "savants", "letters", "specialists")

# Status codes that are worth retrying: rate limiting and server hiccups.
TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

T = TypeVar("T")

DEFAULT_RETRY_ATTEMPTS = 4
DEFAULT_RETRY_BASE_DELAY = 1.0
MAX_RETRY_DELAY_SECONDS = 15.0
# Interactive completions must fail promptly rather than holding a chat forever.
COMPLETION_TIMEOUT_SECONDS = 30.0
MAX_CONSECUTIVE_TIMEOUTS = 2

ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "mistral": "https://api.mistral.ai/v1",
    "ollama": "http://localhost:11434",
    "nim": "http://localhost:8000/v1",  # NVIDIA NIM: OpenAI-compatible
    "openai_compatible": None,
    "openrouter": "https://openrouter.ai/api/v1",
}

NIM_BASE_URL_ENV = "VIGIL_NIM_BASE_URL"
EXECUTION_PROVIDER_ALIASES = {"nvidia-nim": "nim"}
EXECUTION_PROVIDERS = frozenset({"openai", "anthropic", "mistral", "nim", "openrouter", "ollama"})


VIGIL_SYSTEM_PROMPT = (
    "You are VIGIL. Return only the required JSON object. No analysis, examples, or prose. "
    "For source tasks include complete concrete source in action parameters; never use placeholders."
)

def normalize_provider(provider: str) -> str:
    """Return the canonical runtime identifier for a settings provider."""
    return EXECUTION_PROVIDER_ALIASES.get(provider, provider)


def supports_completion(provider: str) -> bool:
    """Whether VIGIL has a complete request contract for provider."""
    return normalize_provider(provider) in EXECUTION_PROVIDERS


# --- vision (image input) capability -----------------------------------------
# Models matching these patterns accept image parts in chat requests. The
# lists are read-only static knowledge; unknown models are treated as
# text-only so images are never silently dropped by a provider 400.
VISION_MODEL_PATTERNS: tuple[str, ...] = (
    "gpt-4o", "gpt-4.1", "gpt-4-turbo", "gpt-4-vision",
    "o1", "o3", "o4-mini", "chatgpt-4o",
    "pixtral",
    "llava", "llama3.2-vision", "llama4", "minicpm-v", "moondream",
    "bakllava", "qwen2-vl", "qwen2.5-vl", "qwen3-vl", "gemma3",
    "vision", "-vl", "vl-", "multimodal",
)

VISION_MODEL_CAPABILITY_CACHE_TTL_SECONDS = 300.0
_vision_capability_cache: dict[str, tuple[bool, float]] = {}

# Tokens that mark models that can never answer with images even when a
# pattern above accidentally matches (e.g. "clip-vision embeddings").
NON_VISION_MODEL_TOKENS: tuple[str, ...] = (
    "embed", "embedding", "rerank", "whisper", "tts", "audio", "speech",
    "transcribe", "moderation", "dall-e", "dalle", "image-gen", "sora",
    "search", "guard", "detector", "reward", "video",
)


def supports_vision(provider: str, model_id: str) -> bool:
    """Whether the bound model accepts image inputs on this provider.

    Unknown model ids are conservative: they are reported as text-only so
    the surfaces disable image upload instead of sending bodies a provider
    would refuse.
    """
    if not supports_completion(provider):
        return False
    provider = normalize_provider(provider)
    lowered = (model_id or "").lower()
    if not lowered:
        return False
    if any(token in lowered for token in NON_VISION_MODEL_TOKENS):
        return False
    if provider == "anthropic":
        # Every Claude 3+ conversation model is multimodal; classic
        # "claude-2"/"claude-instant" ids predate image support.
        return lowered.startswith("claude-") and not (
            lowered.startswith("claude-2") or "instant" in lowered
        )
    if provider == "mistral":
        return "pixtral" in lowered
    return any(pattern in lowered for pattern in VISION_MODEL_PATTERNS)


async def supports_vision_live(provider: str, model_id: str, client: Any | None = None) -> bool:
    """Whether a model can accept image input, including catalog metadata.

    Static rules stay conservative. Providers that publish model capabilities
    (OpenRouter and Ollama today) are consulted for otherwise unknown models,
    so a newly named multimodal model is not mistaken for text-only.
    """
    if supports_vision(provider, model_id):
        return True
    provider = normalize_provider(provider)
    if provider not in ("openrouter", "ollama") or not (model_id or "").strip():
        return False

    key = f"{provider}:{model_id}"
    now = time.monotonic()
    cached = _vision_capability_cache.get(key)
    if cached and now - cached[1] < VISION_MODEL_CAPABILITY_CACHE_TTL_SECONDS:
        return cached[0]

    if client is None:
        client = httpx.AsyncClient(timeout=5.0)
        close_client = True
    else:
        close_client = False
    try:
        if provider == "openrouter":
            response = await client.get("https://openrouter.ai/api/v1/models", timeout=5.0)
            response.raise_for_status()
            entries = {
                str(item.get("id") or ""): item
                for item in response.json().get("data", [])
                if isinstance(item, dict)
            }
            architecture = entries.get(model_id, {}).get("architecture") or {}
            input_modalities = architecture.get("input_modalities")
            vision = "image" in {str(value).lower() for value in (input_modalities or [])}
        else:
            base = ENDPOINTS["ollama"]
            response = await client.post(
                f"{base}/api/show",
                json={"model": model_id},
                timeout=5.0,
            )
            if response.status_code == 404:
                vision = False
            else:
                response.raise_for_status()
                capabilities = response.json().get("capabilities") or []
                vision = any(str(value).lower() == "vision" for value in capabilities)
    except Exception as exc:  # noqa: BLE001 - capability probing must never block chat
        log.debug("could not inspect %s capabilities (%s)", key, type(exc).__name__)
        _vision_capability_cache[key] = (False, now)
        return False
    finally:
        if close_client:
            await client.aclose()
    _vision_capability_cache[key] = (vision, time.monotonic())
    return vision


def supports_vision_sync(provider: str, model_id: str) -> bool:
    """Synchronous fallback for catalogs without provider-provided metadata."""
    try:
        return asyncio.run(asyncio.wait_for(
            supports_vision_live(provider, model_id),
            timeout=7.0,
        ))
    except Exception:
        return False


def _transient_failure(exc: Exception) -> bool:
    """True when a retry is likely to help: rate limit, server hiccup, network."""
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in TRANSIENT_STATUS_CODES
    return False


async def _call_with_retry(
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int = DEFAULT_RETRY_ATTEMPTS,
    base_delay: float = DEFAULT_RETRY_BASE_DELAY,
    what: str = "provider call",
) -> T:
    """Run ``fn`` with exponential backoff + jitter on transient failures.

    Client errors (4xx other than 429) fail fast: retrying them cannot help.
    """
    last_exc: Exception | None = None
    consecutive_timeouts = 0
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except Exception as exc:  # noqa: BLE001 - deferred to the caller after the last attempt
            last_exc = exc
            if isinstance(exc, httpx.TimeoutException):
                consecutive_timeouts += 1
                if consecutive_timeouts >= MAX_CONSECUTIVE_TIMEOUTS:
                    break
            else:
                consecutive_timeouts = 0
            if not _transient_failure(exc):
                raise
            if attempt >= attempts:
                break
            retry_after = (
                _delay_from_retry_after(exc)
                if isinstance(exc, httpx.HTTPStatusError)
                else None
            )
            delay = retry_after if retry_after is not None else (
                base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
            )
            delay = min(delay, MAX_RETRY_DELAY_SECONDS)
            log.warning(
                "%s transient failure (%s) on attempt %d/%d; retrying in %.1fs",
                what,
                type(exc).__name__,
                attempt,
                attempts,
                delay,
            )
            await asyncio.sleep(delay)
    assert last_exc is not None
    raise last_exc


def _delay_from_retry_after(exc: httpx.HTTPStatusError) -> float | None:
    """Read the Retry-After header (seconds or HTTP-date) when present."""
    raw = exc.response.headers.get("Retry-After")
    if not raw:
        return None
    if raw.isdigit():
        return float(raw)
    return None


_DATA_URL_PREFIX = "data:"


def _normalize_images(images: list[dict[str, str]] | list[str] | None) -> list[dict[str, str]]:
    """Normalize attachment inputs into ``{"media_type", "data"}`` dicts.

    Accepts either ready-made dicts or strings holding either a full
    ``data:image/png;base64,...`` URL or bare base64 (assumed PNG). Invalid
    entries are dropped rather than corrupting the whole request.
    """
    if not images:
        return []
    normalized: list[dict[str, str]] = []
    for item in images:
        if isinstance(item, dict):
            media_type = str(item.get("media_type") or "image/png").lower()
            data = str(item.get("data") or "")
        elif isinstance(item, str):
            raw = item.strip()
            if raw.startswith(_DATA_URL_PREFIX):
                header, _, payload = raw.partition(",")
                media_type = header[len(_DATA_URL_PREFIX):].split(";", 1)[0].lower()
                data = payload.strip()
            else:
                media_type = "image/png"
                data = raw
        else:
            continue
        if not data:
            continue
        if media_type not in IMAGE_MEDIA_TYPES:
            continue
        normalized.append({"media_type": media_type, "data": data})
    return normalized


# Static context-window knowledge for common models (read-only metadata).


def _catalog_vision(model: Any) -> bool | None:
    """Extract image-input support from an OpenAI-compatible catalog entry."""
    if not isinstance(model, dict):
        return None
    architecture = model.get("architecture") or {}
    if isinstance(architecture, dict):
        modalities = architecture.get("input_modalities")
        if modalities is None:
            modality = architecture.get("modality")
            if isinstance(modality, str):
                modalities = [part for part in modality.split("->", 1)[0].split("+")]
        if modalities is not None:
            return "image" in {str(value).lower() for value in modalities}
    return None


def _ollama_vision(details: Any) -> bool | None:
    """Read Ollama's model-family hint without guessing unknown families."""
    family = str((details or {}).get("family") or "").lower()
    if not family:
        return None
    return any(pattern in family for pattern in ("clip", "vision", "llava"))


MODEL_META: dict[str, dict[str, Any]] = {
    "gpt-4o": {"context_window": 128_000, "tier": "high", "family": "openai"},
    "gpt-4o-mini": {"context_window": 128_000, "tier": "low", "family": "openai"},
    "gpt-4.1": {"context_window": 1_047_576, "tier": "high", "family": "openai"},
    "claude-3-5-sonnet-20241022": {
        "context_window": 200_000,
        "tier": "medium",
        "family": "anthropic",
    },
    "claude-3-5-haiku-20241022": {"context_window": 200_000, "tier": "low", "family": "anthropic"},
    "llama3.2:1b": {"context_window": 128_000, "tier": "local", "family": "ollama"},
    "llama3.3:70b": {"context_window": 128_000, "tier": "local", "family": "ollama"},
}


@dataclass
class ProviderModel:
    provider: str
    model_id: str
    context_window: int | None = None
    tier: str = "unknown"
    live_latency_ms: float | None = None
    vision: bool | None = None

    def key(self) -> str:
        return f"{self.provider}:{self.model_id}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model_id,
            "context_window": self.context_window,
            "tier": self.tier,
            "latency_ms": self.live_latency_ms,
            **({} if self.vision is None else {"capabilities": {"vision": self.vision}}),
        }


@dataclass
class ModelChangeProposal:
    proposal_id: str = field(default_factory=lambda: new_id("prop"))
    suggested_by: str = "vigil-core"
    reason: str = ""
    current_model: str = ""
    proposed_model: str = ""
    purpose: str = "cortex"
    status: str = "pending_approval"

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "suggested_by": self.suggested_by,
            "reason": self.reason,
            "current_model": self.current_model,
            "proposed_model": self.proposed_model,
            "purpose": self.purpose,
            "status": self.status,
        }


class ProviderRegistry:
    """Registry + binding enforcement. Mutations go through consent channels only."""

    def __init__(
        self,
        *,
        config: Any,
        secrets: SecretStore,
        client: httpx.AsyncClient | None = None,
        memory: Any = None,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self._client = client or httpx.AsyncClient(timeout=30.0)
        self.memory = memory
        self.providers_path = Path(config.demesne_root) / "hearth" / "providers.json"
        self._bindings: dict[str, str] = {}
        self._proposals: dict[str, ModelChangeProposal] = {}
        self._load_bindings()

    def _load_bindings(self) -> None:
        if self.providers_path.exists():
            try:
                data = json.loads(self.providers_path.read_text(encoding="utf-8"))
                self._bindings = dict(data.get("purposes", {}))
            except (json.JSONDecodeError, OSError):
                log.warning("providers.json unreadable; using config defaults")
        for purpose in PURPOSES:
            if purpose not in self._bindings:
                default = self.config.get("providers", "purposes", purpose)
                if default:
                    self._bindings[purpose] = default

    def _endpoint(self, provider: str) -> str | None:
        provider = normalize_provider(provider)
        if provider == "nim":
            return (
                os.environ.get(NIM_BASE_URL_ENV)
                or self.config.get("providers", "nim", "base_url")
                or ENDPOINTS["nim"]
            )
        return ENDPOINTS.get(provider)

    def purpose_binding(self, purpose: str) -> str:
        if purpose not in PURPOSES:
            raise ValueError(f"unknown purpose {purpose!r}")
        if not self.model_switching_enabled:
            return self.default_binding()
        binding = self._bindings.get(purpose)
        if not binding and purpose == "specialists":
            binding = self._bindings.get("cortex")
        if not binding:
            raise ProviderError(f"no model bound for purpose {purpose!r}")
        return binding


    @property
    def model_switching_enabled(self) -> bool:
        return bool(self.config.get("providers", "model_switching_enabled", default=False))

    def default_binding(self) -> str:
        provider = normalize_provider(str(self.config.get("providers", "default_provider", default="openai")))
        model = str(self.config.get("providers", "default_model", default="gpt-4o")).strip()
        if not model:
            raise ProviderError("no default model is configured")
        return f"{provider}:{model}"

    def purpose_model(self, purpose: str) -> tuple[str, str]:
        binding = self.purpose_binding(purpose)
        provider, _, model = binding.partition(":")
        return normalize_provider(provider), model

    def purposes(self) -> dict[str, str]:
        if not self.model_switching_enabled:
            binding = self.default_binding()
            return {purpose: binding for purpose in PURPOSES}
        return dict(self._bindings)

    def resolve(self, purpose: str) -> tuple[httpx.AsyncClient, str]:
        provider, model = self.purpose_model(purpose)
        base = self._endpoint(provider)
        if base is None:
            raise ProviderError(f"provider {provider!r} has no endpoint mapping")
        headers: dict[str, str] = {}
        if provider in ("openai", "mistral"):
            key = self.secrets.get(f"{provider}:api_key") or ""
            headers["Authorization"] = f"Bearer {key}"
        elif provider == "anthropic":
            headers["x-api-key"] = self.secrets.get("anthropic:api_key") or ""
            headers["anthropic-version"] = "2023-06-01"
        elif provider == "nim":
            nim_key = self.secrets.get("nim:api_key") or ""
            if nim_key:
                headers["Authorization"] = f"Bearer {nim_key}"
        return self._client, base

    # --- read-only fetching -----------------------------------------------------
    async def fetch_models(self, provider: str) -> list[ProviderModel]:
        """READ-ONLY model list per provider. Never mutates bindings."""
        provider = normalize_provider(provider)
        base = self._endpoint(provider)
        if base is None:
            raise ProviderError(f"unknown provider {provider!r}")
        if provider == "ollama":
            async def _tags() -> httpx.Response:
                resp = await self._client.get(f"{base}/api/tags", timeout=15.0)
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(_tags, what=f"ollama model list ({base})")
            models = [
                ProviderModel(
                    provider=provider,
                    model_id=m.get("name", ""),
                    tier="local",
                    vision=_ollama_vision(m.get("details") or {}),
                )
                for m in resp.json().get("models", [])
            ]
        elif provider in ("openai", "mistral", "nim", "openrouter"):
            headers = self._bearer_header(provider)

            async def _openai_models() -> httpx.Response:
                resp = await self._client.get(f"{base}/models", headers=headers, timeout=15.0)
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(_openai_models, what=f"{provider} model list ({base})")
            models = [
                ProviderModel(
                    provider=provider,
                    model_id=m.get("id", ""),
                    tier=_tier(m.get("id", "")),
                    vision=_catalog_vision(m),
                )
                for m in resp.json().get("data", [])
            ]
        elif provider == "anthropic":
            headers = {
                "x-api-key": self.secrets.get("anthropic:api_key") or "",
                "anthropic-version": "2023-06-01",
            }

            async def _anthropic_models() -> httpx.Response:
                resp = await self._client.get(f"{base}/models", headers=headers, timeout=15.0)
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(_anthropic_models, what=f"anthropic model list ({base})")
            models = [
                ProviderModel(
                    provider=provider, model_id=m.get("id", ""), tier=_tier(m.get("id", ""))
                )
                for m in resp.json().get("data", [])
            ]
        else:
            raise ProviderError(f"provider {provider!r} has no model listing contract")
        provider_model_fetch_total.inc()
        for m in models:
            meta = MODEL_META.get(m.model_id, {})
            m.context_window = meta.get("context_window")
            if not m.tier or m.tier == "unknown":
                m.tier = meta.get("tier", "unknown")
        return models

    def _bearer_header(self, provider: str) -> dict[str, str]:
        if provider in ("openai", "mistral"):
            key = self.secrets.get(f"{provider}:api_key") or "x"
            return {"Authorization": f"Bearer {key}"}
        if provider == "nim":
            nim_key = self.secrets.get("nim:api_key") or ""
            return {"Authorization": f"Bearer {nim_key}"} if nim_key else {}
        if provider == "openrouter":
            key = self.secrets.get("openrouter:api_key") or ""
            return {"Authorization": f"Bearer {key}"} if key else {}
        return {}

    # --- completion (cortex uses this; read-only identity, no tuning) -----------
    async def complete(
        self,
        purpose: str,
        prompt: str,
        max_tokens: int = 4096,
        images: list[dict[str, str]] | None = None,
    ) -> str:
        """Call the bound model for a purpose. Never changes bindings.

        ``images`` optionally carries image attachments as
        ``{"media_type": "image/png", "data": "<base64>"}`` dicts. They are
        only sent when the bound model supports image inputs; otherwise a
        ProviderError is raised so callers never lose an attachment silently.

        Transient failures (timeouts, 429, 5xx) are retried with backoff before
        the failure reaches the cortex — the session keeps going instead of
        dying on a network blip.
        """
        provider, model = self.purpose_model(purpose)
        client, base = self.resolve(purpose)
        image_parts = _normalize_images(images)
        if image_parts and not await supports_vision_live(provider, model, self._client):
            raise ProviderError(
                f"model {provider}:{model} does not support image input; "
                "attach images from a vision-capable model binding"
            )
        if provider in ("openai", "mistral", "nim", "openrouter"):
            headers = self._bearer_header(provider)

            token_field = "max_completion_tokens" if provider == "openai" else "max_tokens"
            user_content: str | list[dict[str, Any]] = prompt
            if image_parts:
                user_content = [
                    {"type": "text", "text": prompt},
                    *[
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{part['media_type']};base64,{part['data']}"},
                        }
                        for part in image_parts
                    ],
                ]

            async def _chat() -> httpx.Response:
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": VIGIL_SYSTEM_PROMPT},
                            {"role": "user", "content": user_content},
                        ],
                        token_field: max_tokens,
                        **({"response_format": {"type": "json_object"}} if provider == "nim" else {}),
                        **({"reasoning_effort": str(self.config.get("core", "thinking_level", default="medium"))} if provider in ("openai", "openrouter") else {}),
                    },
                    timeout=COMPLETION_TIMEOUT_SECONDS,
                )
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(
                _chat,
                what=f"{provider} completion ({model})",
            )
            payload = resp.json()
            choices = payload.get("choices") or []
            if not choices:
                raise ProviderError("completion response has no choices")
            message = choices[0].get("message") or {}
            content = message.get("content") or message.get("reasoning_content") or message.get("reasoning") or ""
            if not isinstance(content, str) or not content.strip():
                raise ProviderError("completion response has no usable content")
            return content

        if provider == "anthropic":
            headers = {
                "x-api-key": self.secrets.get("anthropic:api_key") or "",
                "anthropic-version": "2023-06-01",
            }
            anthropic_content: str | list[dict[str, Any]] = prompt
            if image_parts:
                anthropic_content = [
                    *[
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": part["media_type"],
                                "data": part["data"],
                            },
                        }
                        for part in image_parts
                    ],
                    {"type": "text", "text": prompt},
                ]

            async def _messages() -> httpx.Response:
                resp = await client.post(
                    f"{base}/messages",
                    headers=headers,
                    json={
                        "model": model,
                        "max_tokens": max_tokens,
                        "system": VIGIL_SYSTEM_PROMPT,
                        **({"response_format": {"type": "json_object"}} if provider == "nim" else {}),
                        "messages": [{"role": "user", "content": anthropic_content}],
                    },
                    timeout=COMPLETION_TIMEOUT_SECONDS,
                )
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(
                _messages,
                what=f"anthropic completion ({model})",
            )
            return "".join(b.get("text", "") for b in resp.json()["content"])
        if provider == "ollama":
            ollama_messages: list[dict[str, Any]] = [
                {"role": "system", "content": VIGIL_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": prompt,
                    **({"images": [part["data"] for part in image_parts]} if image_parts else {}),
                },
            ]

            async def _ollama_chat() -> httpx.Response:
                resp = await client.post(
                    f"{base}/api/chat",
                    json={
                        "model": model,
                        "messages": ollama_messages,
                        "stream": False,
                    },
                    timeout=COMPLETION_TIMEOUT_SECONDS,
                )
                resp.raise_for_status()
                return resp

            resp = await _call_with_retry(
                _ollama_chat,
                what=f"ollama completion ({model})",
            )
            message = resp.json().get("message") or {}
            content = message.get("content") or ""
            if not isinstance(content, str) or not content.strip():
                raise ProviderError("ollama completion response has no usable content")
            return content
        raise ProviderError(f"no completion contract for {provider!r}")

    # --- governance: proposals only; binding edits via explicit consent ---------
    def suggest_model_change(
        self,
        *,
        purpose: str,
        model_id: str,
        reason: str = "",
        consent_channel: str | None = None,
    ) -> ModelChangeProposal:
        """Generate a pending proposal; does NOT change anything. Recording a
        suggestion itself requires an explicit consent channel (Section 0.1)."""
        if consent_channel not in ("cui", "web", "cli", "config_edit", "proposal_approval"):
            raise GovernanceViolationError(
                f"model change suggestion requires a consent channel, got {consent_channel!r}"
            )
        proposal = ModelChangeProposal(
            suggested_by="vigil-core",
            reason=reason,
            current_model=self._bindings.get(purpose, ""),
            proposed_model=model_id,
            purpose=purpose,
            status="pending_approval",
        )
        self._proposals[proposal.proposal_id] = proposal
        if self.memory:
            self.memory.create_proposal(proposal.to_dict())
        provider_proposal_total.inc()
        return proposal

    def apply_proposal(
        self,
        proposal_id: str,
        *,
        by: str = "vigil-core",
        consent_channel: str | None = None,
    ) -> None:
        """Apply a pending proposal — only via an explicit consent channel."""
        if consent_channel not in ("cui", "web", "cli", "config_edit", "proposal_approval"):
            raise GovernanceViolationError(
                f"proposal approval requires a consent channel, got {consent_channel!r}"
            )
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise GovernanceViolationError(f"no such proposal {proposal_id!r}")
        if proposal.status != "pending_approval":
            raise GovernanceViolationError(f"proposal {proposal_id} is not pending")
        self._bindings[proposal.purpose] = proposal.proposed_model
        self._save_bindings()
        if self.memory:
            self.memory.resolve_proposal(proposal_id, "approved")
            self.memory.audit(
                by,
                "binding_change",
                proposal.purpose,
                f"{proposal.current_model} -> {proposal.proposed_model}",
            )
        proposal.status = "approved"

    def bind(
        self,
        purpose: str,
        *,
        provider: str,
        model_id: str,
        consent_channel: str | None = None,
    ) -> None:
        """Direct binding change through a consent channel (config edit or CLI)."""
        if consent_channel not in ("cli", "config_edit", "cui", "web", "bootstrap"):
            raise GovernanceViolationError(
                f"binding change requires a consent channel, got {consent_channel!r}"
            )
        if purpose not in PURPOSES:
            raise ValueError(f"unknown purpose {purpose!r}")
        provider = normalize_provider(provider)
        if not supports_completion(provider):
            raise ValueError(f"provider {provider!r} is not enabled for VIGIL completions")
        binding = f"{provider}:{model_id}"
        if self.model_switching_enabled:
            self._bindings[purpose] = binding
        else:
            self.config.data.setdefault("providers", {})["default_provider"] = provider
            self.config.data.setdefault("providers", {})["default_model"] = model_id
            self._bindings = {configured_purpose: binding for configured_purpose in PURPOSES}
        self._save_bindings()
        if self.memory:
            self.memory.audit("vigil-core", "binding_change", purpose, binding)

    def memory_pending_proposals(self) -> list[dict[str, Any]]:
        """Pending proposals awaiting explicit consent-channel approval."""
        return [
            proposal.to_dict()
            for proposal in self._proposals.values()
            if proposal.status == "pending_approval"
        ]

    def _save_bindings(self) -> None:
        self.providers_path.parent.mkdir(parents=True, exist_ok=True)
        data = {"purposes": dict(self._bindings)}
        tmp = self.providers_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.providers_path)


def _tier(model_id: str) -> str:
    lowered = model_id.lower()
    if "mini" in lowered or "haiku" in lowered or "lite" in lowered:
        return "low"
    if "sonnet" in lowered:
        return "medium"
    return "high"
