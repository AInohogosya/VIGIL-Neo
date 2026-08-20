"""Provider registry governance, secrets, and savant tests (Sections 15.4, 24)."""

from __future__ import annotations

import asyncio
import json
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from vigil.common.config import Config
from vigil.common.errors import (
    DistillateRejectedError,
    GovernanceViolationError,
)
from vigil.providers.registry import ProviderRegistry
from vigil.providers.secrets import SecretStore
from vigil.savant.savant import SavantSupervisor, validate_distillate


class _FakeModelServer:
    """Local OpenAI-compatible chat-completions server (NIM contract)."""

    def __init__(self) -> None:
        self.last_model: str | None = None
        self.last_prompt: str = ""
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def __enter__(self) -> _FakeModelServer:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length))
                server.last_model = body.get("model")
                user_msg = body["messages"][-1]["content"]
                server.last_prompt = user_msg
                payload = {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "claim": "implemented hello world",
                                        "evidence": ["wrote app/main.py"],
                                        "confidence": 0.9,
                                        "caveats": ["not yet tested"],
                                    }
                                )
                            }
                        }
                    ]
                }
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: object) -> None:
                pass

        return partial(Handler)


class _FakeSecrets:
    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str) -> None:
        pass

    def is_fallback(self) -> bool:
        return False


class _FakeClient:
    def __init__(self, models: dict | None = None, completion: str = "hello from NIM") -> None:
        self.requested_urls: list[str] = []
        self._completion = completion

    async def get(self, url, *args, **kwargs):
        self.requested_urls.append(url)

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}]}

        return Resp()

    async def post(self, url, *args, **kwargs):
        self.requested_urls.append(url)
        completion = self._completion

        class Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return {"choices": [{"message": {"content": completion}}]}

        return Resp()

    async def aclose(self):
        pass


@pytest.fixture
def registry(demesne):
    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    return ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=_FakeClient())


class TestRegistryGovernance:
    def test_bind_requires_consent_channel(self, registry):
        with pytest.raises(GovernanceViolationError):
            registry.bind(purpose="cortex", provider="openai", model_id="gpt-4o")

    def test_bind_via_consent_channel_works(self, registry):
        registry.bind(purpose="cortex", provider="openai", model_id="gpt-4o", consent_channel="cli")
        assert registry.purpose_binding("cortex") == "openai:gpt-4o"

    def test_cui_and_config_edit_channels_allowed(self, registry):
        for channel in ("cui", "config_edit"):
            registry.bind(
                purpose="cortex", provider="openai", model_id="gpt-4o-mini", consent_channel=channel
            )
        assert registry.purpose_binding("cortex") == "openai:gpt-4o-mini"

    def test_fetch_models_is_read_only(self, registry):
        models = asyncio.run(registry.fetch_models("openai"))
        assert any(m.model_id == "gpt-4o" for m in models)
        assert registry.purpose_binding("cortex") == "openai:gpt-4o"  # untouched

    def test_suggest_model_change_requires_consent(self, registry):
        with pytest.raises(GovernanceViolationError):
            registry.suggest_model_change(purpose="cortex", model_id="gpt-4o-mini")

    def test_apply_proposal_requires_pending_and_channel(self, registry):
        registry.suggest_model_change(
            purpose="cortex", model_id="gpt-4o-mini", consent_channel="cli"
        )
        pending = registry.memory_pending_proposals()
        assert pending, "proposal recorded with consent channel"
        with pytest.raises(GovernanceViolationError):
            registry.apply_proposal(pending[0]["proposal_id"])


class TestNim:
    def test_fetch_models_openai_compatible(self, registry):
        models = asyncio.run(registry.fetch_models("nim"))
        assert any(m.model_id == "gpt-4o" for m in models)

    def test_complete_via_chat_completions(self, demesne):
        client = _FakeClient(completion="done")
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        reg.bind(
            purpose="cortex",
            provider="nim",
            model_id="meta/llama-3.3-70b-instruct",
            consent_channel="cli",
        )
        out = asyncio.run(reg.complete("cortex", "summarize"))
        assert out == "done"
        assert client.requested_urls[-1].endswith("/chat/completions")
        assert "localhost:8000" in client.requested_urls[-1]

    def test_config_base_url_override(self, demesne):
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        cfg.data["providers"]["nim"] = {"base_url": "http://nim.test:8443/v1"}
        client = _FakeClient()
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        reg.bind(
            purpose="cortex",
            provider="nim",
            model_id="nvidia/llama-3.3-70b-instruct",
            consent_channel="cli",
        )
        asyncio.run(reg.fetch_models("nim"))
        assert client.requested_urls[0].startswith("http://nim.test:8443/v1/models")

    def test_keyless_nim_sends_no_auth_header(self, registry):
        assert registry._bearer_header("nim") == {}

    def test_nim_key_sends_bearer(self, demesne):
        class FakeSecretsWithKey(_FakeSecrets):
            def get(self, key: str) -> str | None:
                return "nvapi-fake-key" if key == "nim:api_key" else None

        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=FakeSecretsWithKey(), client=_FakeClient())
        headers = reg._bearer_header("nim")
        assert headers["Authorization"] == "Bearer nvapi-fake-key"

class TestMistral:
    def test_fetch_models_openai_compatible(self, demesne):
        client = _FakeClient()
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        models = asyncio.run(reg.fetch_models("mistral"))
        assert any(m.model_id == "gpt-4o" for m in models)
        assert client.requested_urls[-1] == "https://api.mistral.ai/v1/models"

    def test_complete_via_chat_completions(self, demesne):
        client = _FakeClient(completion="done")
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        reg.bind(
            purpose="cortex",
            provider="mistral",
            model_id="mistral-small-latest",
            consent_channel="cli",
        )
        assert asyncio.run(reg.complete("cortex", "summarize")) == "done"
        assert client.requested_urls[-1] == "https://api.mistral.ai/v1/chat/completions"

    def test_bearer_header_uses_mistral_key(self, demesne):
        class FakeSecretsWithKey(_FakeSecrets):
            def get(self, key: str) -> str | None:
                return "mistral-test-key" if key == "mistral:api_key" else None

        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=FakeSecretsWithKey(), client=_FakeClient())
        assert reg._bearer_header("mistral") == {"Authorization": "Bearer mistral-test-key"}


class TestOpenRouter:
    def test_complete_via_chat_completions(self, demesne):
        client = _FakeClient(completion="done")
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        reg.bind(
            purpose="cortex",
            provider="openrouter",
            model_id="nvidia/nemotron-3-ultra-550b-a55b",
            consent_channel="cli",
        )
        out = asyncio.run(reg.complete("cortex", "summarize"))
        assert out == "done"
        assert client.requested_urls[-1] == "https://openrouter.ai/api/v1/chat/completions"



class TestProviderRequestContracts:
    def _registry(self, demesne, provider: str, model: str, client):
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        reg = ProviderRegistry(config=cfg, secrets=_FakeSecrets(), client=client)
        reg.bind("cortex", provider=provider, model_id=model, consent_channel="cli")
        return reg

    def test_ollama_disables_streaming_and_includes_system_instruction(self, demesne):
        class OllamaClient:
            body: dict | None = None

            async def post(self, _url, *args, **kwargs):
                self.body = kwargs["json"]

                class Resp:
                    def raise_for_status(self):
                        pass

                    def json(self):
                        return {"message": {"content": "done"}}

                return Resp()

        client = OllamaClient()
        reg = self._registry(demesne, "ollama", "llama3.2:1b", client)
        assert asyncio.run(reg.complete("cortex", "summarize")) == "done"
        assert client.body is not None
        assert client.body["stream"] is False
        assert client.body["messages"][0]["role"] == "system"

    def test_anthropic_uses_top_level_system_instruction(self, demesne):
        class AnthropicClient:
            body: dict | None = None

            async def post(self, _url, *args, **kwargs):
                self.body = kwargs["json"]

                class Resp:
                    def raise_for_status(self):
                        pass

                    def json(self):
                        return {"content": [{"text": "done"}]}

                return Resp()

        client = AnthropicClient()
        reg = self._registry(demesne, "anthropic", "claude-test", client)
        assert asyncio.run(reg.complete("cortex", "summarize")) == "done"
        assert client.body is not None
        assert client.body["system"].startswith("You are VIGIL")

    def test_openai_uses_current_completion_token_parameter(self, demesne):
        class OpenAIClient:
            body: dict | None = None

            async def post(self, _url, *args, **kwargs):
                self.body = kwargs["json"]

                class Resp:
                    def raise_for_status(self):
                        pass

                    def json(self):
                        return {"choices": [{"message": {"content": "done"}}]}

                return Resp()

        client = OpenAIClient()
        reg = self._registry(demesne, "openai", "gpt-4.1", client)
        assert asyncio.run(reg.complete("cortex", "summarize")) == "done"
        assert client.body is not None
        assert client.body["max_completion_tokens"] == 4096
        assert "max_tokens" not in client.body


class TestSecrets:
    def test_fallback_vault_roundtrip(self, tmp_path):
        store = SecretStore(backend=None, fallback_dir=tmp_path)
        store.set("openai:api_key", "sk-vault-test-1234567890")
        assert store.get("openai:api_key") == "sk-vault-test-1234567890"
        store.delete("openai:api_key")
        assert store.get("openai:api_key") is None

    def test_fallback_vault_warns(self, tmp_path):
        store = SecretStore(backend=None, fallback_dir=tmp_path)
        assert store.is_fallback() is True


class TestSavant:
    def test_transcript_rejected(self):
        with pytest.raises(DistillateRejectedError):
            validate_distillate([{"role": "user", "content": "hi"}])

    def test_schema_validated(self):
        ok = validate_distillate(
            {"claim": "it works", "evidence": ["ran it"], "confidence": 1.2, "caveats": ["x"]}
        )
        assert ok["confidence"] == 1.0

    def test_missing_fields_rejected(self):
        with pytest.raises(DistillateRejectedError):
            validate_distillate({"summary": "not normative"})

    def test_in_process_spawn(self):
        supervisor = SavantSupervisor(
            in_process_impl=lambda kind, charge, payload: {
                "claim": f"inspected {charge}",
                "evidence": ["read the spec"],
                "confidence": 0.8,
                "caveats": [],
            }
        )
        distillate_id = asyncio.run(supervisor.spawn("test_debug", "the failing probe"))
        assert supervisor.fetch(distillate_id)["claim"].startswith("inspected")

    def test_seven_alias_runs_code_savant_and_keeps_artifact(self):
        seen: list[str] = []

        def implementation(kind, charge, payload):
            seen.append(kind)
            return {
                "claim": "created a standalone file",
                "evidence": ["generated code"],
                "confidence": 0.9,
                "caveats": [],
                "artifacts": [{"path": "tic_tac_toe.html", "content": "<!doctype html>"}],
            }

        supervisor = SavantSupervisor(in_process_impl=implementation)
        distillate_id = asyncio.run(supervisor.spawn("seven", "create the game"))
        assert seen == ["code"]
        assert supervisor.fetch(distillate_id)["artifacts"][0]["content"] == "<!doctype html>"

    def test_unknown_charge_rejected(self):
        supervisor = SavantSupervisor(in_process_impl=lambda kind, charge, payload: {})
        with pytest.raises(DistillateRejectedError):
            asyncio.run(supervisor.spawn("mind_reading", "x"))

    def test_spawn_forwards_payload_and_demesne(self, monkeypatch):
        """The subprocess command must carry the payload and demesne root."""
        seen: list[str] = []
        supervisor = SavantSupervisor(demesne_root="/tmp/some/demesne")

        class FakeProc:
            def __init__(self, cmd: list[str]) -> None:
                seen.extend(cmd)

            async def communicate(self):
                return (
                    b'{"claim": "x", "evidence": [], "confidence": 0.5, "caveats": []}',
                    b"",
                )

        async def fake_exec(*cmd, **kwargs):
            return FakeProc(list(cmd))

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
        distillate_id = asyncio.run(supervisor.spawn("code", "write it", {"file": "x.py"}))
        assert supervisor.fetch(distillate_id)["claim"] == "x"
        assert "--payload-json" in seen
        assert '{"file": "x.py"}' in seen
        assert "--demesne" in seen
        assert "/tmp/some/demesne" in seen

    def test_subprocess_supervisor_end_to_end(self, tmp_path, monkeypatch):
        """A real ``python -m vigil.savant.cli`` child process must return a
        distillate when the savants model endpoint is reachable."""
        import sys as _sys

        demesne = tmp_path / "demesne"
        (demesne / "hearth").mkdir(parents=True)
        (demesne / "hearth" / "config.yaml").write_text("providers:\n  model_switching_enabled: true\n", encoding="utf-8")
        (demesne / "hearth" / "providers.json").write_text(
            json.dumps({"purposes": {"savants": "nim:test-model"}}), encoding="utf-8"
        )
        server = _FakeModelServer()
        supervisor = SavantSupervisor(python=_sys.executable, demesne_root=demesne)
        with server:
            monkeypatch.setenv("VIGIL_NIM_BASE_URL", server.base_url)
            distillate_id = asyncio.run(
                supervisor.spawn("code", "implement hello world", {"target": "app"})
            )
        distillate = supervisor.fetch(distillate_id)
        assert distillate["claim"] == "implemented hello world"
        assert "CHARGE (code)" in server.last_prompt
        assert server.last_model == "test-model"


class TestExecutionProviderCapabilities:
    def test_only_complete_providers_are_enabled(self):
        from vigil.providers.registry import supports_completion

        assert supports_completion("openai") is True
        assert supports_completion("anthropic") is True
        assert supports_completion("nvidia-nim") is True
        assert supports_completion("openrouter") is True
        assert supports_completion("ollama") is True
        assert supports_completion("deepseek") is False
        assert supports_completion("google-ai-studio") is False

    def test_bind_rejects_provider_without_completion_contract(self, registry):
        with pytest.raises(ValueError, match="not enabled for VIGIL completions"):
            registry.bind(
                purpose="cortex",
                provider="deepseek",
                model_id="deepseek-chat",
                consent_channel="cli",
            )

    def test_bind_normalizes_nvidia_nim_alias(self, registry):
        registry.bind(
            purpose="cortex",
            provider="nvidia-nim",
            model_id="meta/llama-3.3-70b-instruct",
            consent_channel="cli",
        )
        assert registry.purpose_binding("cortex") == "nim:meta/llama-3.3-70b-instruct"

class TestModelSwitchingModes:
    def test_fixed_mode_uses_one_model_for_every_purpose(self, registry):
        registry.bind("letters", provider="ollama", model_id="llama3.2:1b", consent_channel="cli")
        assert registry.purpose_binding("cortex") == "ollama:llama3.2:1b"
        assert registry.purpose_binding("savants") == "ollama:llama3.2:1b"
    def test_auto_mode_uses_the_model_bound_to_each_purpose(self, registry):
        registry.config.data["providers"]["model_switching_enabled"] = True
        registry.bind("letters", provider="ollama", model_id="llama3.2:1b", consent_channel="cli")
        assert registry.purpose_binding("letters") == "ollama:llama3.2:1b"
        assert registry.purpose_binding("cortex") == "openai:gpt-4o"
