"""Tests for the localhost web dashboard: hub, channel plumbing, runtime, server."""

from __future__ import annotations

import asyncio
import json
import re
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest

from vigil.common.config import Config, ConfigRefusedError
from vigil.common.contextkey import parse
from vigil.common.errors import GovernanceViolationError
from vigil.providers.registry import ENDPOINTS, ProviderRegistry
from vigil.providers.secrets import SecretStore
from vigil.sensorium.sensorium import SOURCE_CHANNELS, USER_CHANNELS, Sensorium
from vigil.web.hub import ActivityHub
from vigil.web.runtime import TRANSLATIONS, WebRuntime
from vigil.web.server import DashboardServer

# --------------------------------------------------------------------- hub


class TestActivityHub:
    def test_emit_lands_in_history_and_subscribers(self):
        hub = ActivityHub()
        q = hub.subscribe()
        hub.phase("thinking", "a focus")
        event = q.get(timeout=1.0)
        assert event["type"] == "phase"
        assert event["at"]
        assert hub.snapshot()["phase"]["name"] == "thinking"
        assert hub.snapshot()["phase"]["detail"] == "a focus"
        hub.unsubscribe(q)

    def test_subscribe_starts_with_future_events_only(self):
        hub = ActivityHub()
        hub.emit({"type": "channel", "activity": {"channel": "web", "text": "hi"}})
        hub.emit({"type": "phase", "phase": {"name": "sensing"}})
        q = hub.subscribe()
        types = []
        while not q.empty():
            types.append(q.get_nowait()["type"])
        assert types == []
        assert [event["type"] for event in hub.snapshot()["history"]] == ["channel", "phase"]

    def test_llm_start_end_lifecycle(self):
        hub = ActivityHub()
        call_id = hub.llm_start(
            purpose="cortex", provider="openai", model="gpt-4o", prompt="summarize"
        )
        snap = hub.snapshot()
        assert any(c["call_id"] == call_id for c in snap["active_llms"])
        time.sleep(0.01)
        hub.llm_end(call_id, ok=True, chars=42)
        snap = hub.snapshot()
        assert not any(c["call_id"] == call_id for c in snap["active_llms"])
        assert any(e["type"] == "llm.end" for e in snap["history"])

    def test_channel_event_records_per_channel(self):
        hub = ActivityHub()
        hub.channel_event(
            source="web",
            channel="web",
            context_key="web:local:session_default",
            text="hello",
            salience=0.95,
        )
        hub.channel_event(
            source="telegram",
            channel="telegram",
            context_key="telegram:user:1",
            text="hi",
            salience=0.95,
        )
        snap = hub.snapshot()
        assert "web" in snap["channels"]
        assert "telegram" in snap["channels"]

    def test_sleep_state(self):
        hub = ActivityHub()
        hub.sleep_start("settling")
        assert hub.snapshot()["sleeping"] is True
        hub.sleep_stage("rem")
        hub.sleep_end()
        assert hub.snapshot()["sleeping"] is False


# ----------------------------------------------------- "web" channel plumbing


class TestWebChannel:
    def test_context_key_parse(self):
        key = parse("web:local:session_default")
        assert key.channel == "web"
        assert key.scope == "local"

    def test_web_in_source_and_user_channels(self):
        assert "web" in SOURCE_CHANNELS
        assert "web" in USER_CHANNELS

    def test_sensorium_normalize_web(self):
        s = Sensorium(on_user_event=None)
        event = s.normalize(
            source="web",
            channel="web",
            context_key="web:local:session_default",
            salience=0.95,
            payload={"text": "hi"},
        )
        assert event.source == "web"
        assert event.context_key == "web:local:session_default"


class TestWebConsentChannel:
    def _registry(self, demesne: Path) -> ProviderRegistry:
        cfg = Config()
        cfg.data["demesne_root"] = str(demesne)
        store = SecretStore(backend=None, fallback_dir=demesne / "vault")
        return ProviderRegistry(config=cfg, secrets=store, client=_FakeClient())

    def test_bind_via_web_consent(self, demesne):
        reg = self._registry(demesne)
        reg.bind(purpose="cortex", provider="openai", model_id="gpt-4o", consent_channel="web")
        assert reg.purpose_binding("cortex") == "openai:gpt-4o"

    def test_unknown_consent_still_rejected(self, demesne):
        reg = self._registry(demesne)
        with pytest.raises(GovernanceViolationError):
            reg.bind(purpose="cortex", provider="openai", model_id="gpt-4o")


class _FakeClient:
    """Trivial httpx client stand-in so we never hit the network in tests."""

    def __init__(self, completion: str = "ok", models_payload: dict | None = None) -> None:
        self.completion = completion
        self.models_payload = models_payload or {"data": [{"id": "gpt-4o"}]}
        self.requested_urls: list[str] = []

    async def get(self, url: str, **kwargs):
        self.requested_urls.append(url)
        return _FakeResp(json.dumps(self.models_payload))

    async def post(self, url: str, **kwargs):
        self.requested_urls.append(url)
        return _FakeResp(json.dumps({"choices": [{"message": {"content": self.completion}}]}))


class _FakeResp:
    def __init__(self, text: str) -> None:
        self._text = text
        self.status_code = 200

    def json(self):
        return json.loads(self._text)

    def raise_for_status(self):
        return None


# -------------------------------------------------------------- WebRuntime


def _cfg_for(demesne: Path) -> Config:
    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.path = demesne / "hearth" / "config.yaml"
    return cfg


class TestWebRuntimeConfig:
    def test_web_chat_history_survives_runtime_restart(self, demesne):
        from vigil.web.chat_history import WebChatHistory

        history = WebChatHistory(demesne)
        sent_at = "2026-08-14T12:34:56.789Z"
        reply_at = "2026-08-14T12:34:58.012Z"
        history.append(kind="user", text="Remember this.", at=sent_at)
        history.append(kind="vigil", text="Stored.", at=reply_at)

        first_transcript = history.messages()
        assert [(message["kind"], message["text"]) for message in first_transcript] == [
            ("user", "Remember this."),
            ("vigil", "Stored."),
        ]
        assert [message["at"] for message in first_transcript] == [sent_at, reply_at]

        restarted = WebRuntime(_cfg_for(demesne))
        assert restarted.transcript() == first_transcript

    def test_transcript_keeps_live_messages_before_core_persists(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        rt._messages = [
            {"kind": "user", "text": "Are you there?"},
            {"kind": "vigil", "text": "I am here."},
        ]
        assert rt.transcript() == rt._messages

    def test_deliver_speak_is_restorable_and_streamed(self, demesne):
        import asyncio

        rt = WebRuntime(_cfg_for(demesne))
        asyncio.run(
            rt.deliver_speak({"context_key": "web:local:session_default", "text": "I am here."})
        )
        transcript = rt.transcript()
        assert [(message["kind"], message["text"]) for message in transcript] == [
            ("vigil", "I am here.")
        ]
        assert transcript[0]["at"].endswith("+00:00")
        assert any(event["type"] == "speak" for event in rt.hub.snapshot()["history"])

    def test_deliver_speak_stamps_matching_message_id(self, demesne):
        """The reply id must be identical in the transcript and the SSE event
        so a dashboard re-entry cannot render the same reply twice."""
        import asyncio

        rt = WebRuntime(_cfg_for(demesne))
        asyncio.run(
            rt.deliver_speak({"context_key": "web:local:session_default", "text": "I am here."})
        )
        transcript = rt.transcript()
        speak_events = [
            event for event in rt.hub.snapshot()["history"] if event["type"] == "speak"
        ]
        assert transcript[0]["message_id"]
        assert speak_events[-1]["message_id"] == transcript[0]["message_id"]

    def test_safe_round_trip(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        safe = rt.config_safe()
        assert "yaml" in safe and "data" in safe
        assert "version" in safe["data"]

    def test_save_config_writes_and_updates(self, demesne):
        cfg = _cfg_for(demesne)
        cfg.path.parent.mkdir(parents=True, exist_ok=True)
        rt = WebRuntime(cfg)
        out = rt.save_config(data={"telegram": {"allowed_chats": "999"}})
        assert out["telegram"]["allowed_chats"] == "999"
        loaded = Config.load(cfg.path)
        assert loaded.data["telegram"]["allowed_chats"] == "999"

    def test_save_config_enables_model_switching(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        out = rt.save_config(data={"providers": {"model_switching_enabled": True}})
        assert out["providers"]["model_switching_enabled"] is True

    def test_save_config_merges_with_defaults(self, demesne):
        cfg = _cfg_for(demesne)
        rt = WebRuntime(cfg)
        out = rt.save_config(data={"metronome": {"interval_min_seconds": 1.0}})
        assert out["metronome"]["interval_min_seconds"] == 1.0
        assert out["metronome"]["interval_max_seconds"] == 60.0
        assert out["providers"]["purposes"]["cortex"] == "openai:gpt-4o"

    def test_save_config_updates_thinking_level(self, demesne):
        """The Model Center thinking-level control patches only its own key."""
        cfg = _cfg_for(demesne)
        rt = WebRuntime(cfg)
        out = rt.save_config(data={"core": {"thinking_level": "high"}})
        assert out["core"]["thinking_level"] == "high"
        loaded = Config.load(cfg.path)
        assert loaded.data["core"]["thinking_level"] == "high"

    def test_save_config_refuses_unknown_thinking_level(self, demesne):
        import pytest

        from vigil.common.errors import ConfigRefusedError

        rt = WebRuntime(_cfg_for(demesne))
        with pytest.raises(ConfigRefusedError):
            rt.save_config(data={"core": {"thinking_level": "maximum"}})


class TestWebRuntimeSecrets:
    def test_set_and_status_with_fallback_store(self, tmp_path: Path):
        cfg = _cfg_for(tmp_path)
        store = SecretStore(backend=None, fallback_dir=tmp_path / "vault")
        rt = WebRuntime(cfg, secrets=store)
        rt.set_secret("openai:api_key", "sk-test-12345")
        status = rt.secrets_status()
        assert status["backend"] == "encrypted-vault"
        openai = next(f for f in status["fields"] if f["key"] == "openai:api_key")
        assert openai["stored"] is True

    def test_unknown_secret_key_rejected(self, tmp_path: Path):
        rt = WebRuntime(_cfg_for(tmp_path))
        with pytest.raises(ValueError):
            rt.set_secret("not_a_real_key", "x")

    def test_provider_credentials_match_cli_catalog(self, tmp_path: Path):
        from vigil.web.provider_kit import providers, secret_fields

        catalog = providers()
        provider_fields = secret_fields()
        expected_ids = {item["id"] for item in catalog if item["envVars"]}
        actual_ids = {field["provider"] for field in provider_fields}
        assert len(catalog) >= 40
        assert expected_ids <= actual_ids
        assert "nim:api_key" in {field["key"] for field in provider_fields}
        assert "mistral:api_key" in {field["key"] for field in provider_fields}

        rt = WebRuntime(_cfg_for(tmp_path))
        rt.set_secret("google-ai-studio:google_api_key", "test-key")
        status = rt.secrets_status()
        keys = {field["key"] for field in status["fields"]}
        assert "amazon-bedrock:aws_secret_access_key" in keys
        stored = next(
            field for field in status["fields"] if field["key"] == "google-ai-studio:google_api_key"
        )
        assert stored["stored"] is True

    def test_fallback_fields_still_render_provider_rows(self, tmp_path: Path, monkeypatch):
        """Without the ai-provider-kit bridge (e.g. no Node.js on PATH), the
        static fields must carry provider metadata so the Settings tab keeps
        showing the LLM API key inputs."""
        import vigil.web.provider_kit as provider_kit

        monkeypatch.setattr(provider_kit, "providers", lambda: [])
        rt = WebRuntime(_cfg_for(tmp_path))
        status = rt.secrets_status()
        by_key = {field["key"]: field for field in status["fields"]}
        assert by_key["openai:api_key"]["provider"] == "openai"
        assert by_key["anthropic:api_key"]["provider"] == "anthropic"
        assert by_key["nim:api_key"]["provider"] == "nvidia-nim"
        messaging = by_key["telegram:api_key"]
        assert not messaging.get("provider")


class TestWebRuntimeBindings:
    def test_bindings_lists_purposes_and_providers(self, demesne):
        cfg = _cfg_for(demesne)
        store = SecretStore(backend=None, fallback_dir=demesne / "vault")
        reg = ProviderRegistry(config=cfg, secrets=store, client=_FakeClient())
        rt = WebRuntime(cfg)
        rt._runtime = type("R", (), {"registry": reg, "store": store, "core": None})()
        rt.bind_model("cortex", "openai", "gpt-4o")
        assert rt.bindings()["purposes"]["cortex"] == "openai:gpt-4o"

    def test_list_models_uses_the_persistent_core_loop(self, demesne):
        """Provider HTTP resources must not be used from a transient HTTP loop."""
        cfg = _cfg_for(demesne)
        store = SecretStore(backend=None, fallback_dir=demesne / "vault")

        class LoopRecordingClient(_FakeClient):
            def __init__(self):
                super().__init__()
                self.loop = None

            async def get(self, url, *args, **kwargs):
                self.loop = asyncio.get_running_loop()
                return await super().get(url, *args, **kwargs)

        client = LoopRecordingClient()
        registry = ProviderRegistry(config=cfg, secrets=store, client=client)
        rt = WebRuntime(cfg)
        rt._runtime = type("R", (), {"registry": registry, "store": store, "core": None})()

        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run_loop() -> None:
            asyncio.set_event_loop(loop)
            loop.call_soon(ready.set)
            loop.run_forever()

        thread = threading.Thread(target=run_loop)
        thread.start()
        assert ready.wait(timeout=1.0)
        rt._loop = loop
        try:
            models = rt.list_models("openai")
            assert models
            assert client.loop is loop
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=1.0)
            loop.close()
            rt._loop = None


# ------------------------------------------------------------ server / HTTP


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _permissions_url(web_server) -> str:
    url, _ = web_server
    return url + "api/permissions"


@pytest.fixture
def web_server(demesne):
    cfg = _cfg_for(demesne)
    store = SecretStore(backend=None, fallback_dir=demesne / "vault")
    rt = WebRuntime(cfg, secrets=store)
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt, auth_token="")
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    thread.start()
    yield f"http://127.0.0.1:{port}/", rt
    server.shutdown()
    server.server_close()


class TestDashboardServer:
    def test_client_uses_server_detected_os_language_not_legacy_browser_setting(self):
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert 'function clientLang() {\n  return langFromShell();\n}' in source
        assert 'localStorage.setItem("vigil-lang", lang);' not in source

    def test_reply_notification_sound_plays_only_for_live_replies(self):
        """Reply sounds must not replay for events already in the hub history:
        the snapshot replay is suppressed, the media element is primed on the
        first user interaction, and a reply is always played unmuted."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "replyNotificationReplaying" in source
        assert 'if (isSnapshot) replyNotificationReplaying = true;' in source
        assert "if (replyNotificationReplaying) return;" in source
        assert "primeReplyNotificationOnInteraction" in source
        assert 'document.addEventListener(type, primeReplyNotificationOnInteraction, { passive: true })' in source
        assert "audio.muted = false;" in source
        for index in (1, 2, 3, 4):
            assert f"notification{index}: \"/sounds/notification-{index}.mp3\"" in source

    def test_translations_have_same_keys_everywhere(self):
        en = set(TRANSLATIONS["en"])
        for lang, table in TRANSLATIONS.items():
            assert set(table) == en, f"translation key mismatch in {lang}"

    def test_index_serves_html(self, web_server):
        url, _ = web_server
        r = httpx.get(url)
        assert r.status_code == 200
        assert 'id="view-theater"' in r.text
        assert "data-i18n" in r.text

    def test_static_js(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "app.js")
        assert r.status_code == 200
        assert "EventSource" in r.text or "handleEvent" in r.text
        assert "if (isBrowserTextShortcut(event)" in r.text

    def test_index_dashboard_semantics(self, web_server):
        url, _ = web_server
        html = httpx.get(url).text
        assert 'id="orb"' not in html
        assert 'role="tablist"' in html
        assert 'id="stageBody"' in html
        assert 'id="connPill"' in html and 'id="connBanner"' in html
        assert 'id="streamFilters"' in html
        assert 'id="configYaml"' in html and 'id="reloadYaml"' in html
        assert "data-gloss" in html
        # The LLM thinking level is configured inside the Model Center frame,
        # next to provider/model, not only in the Behavior section.
        model_center = html.split('id="model-center"')[1].split('id="provider-access"')[0]
        assert 'id="modelThinkingLevel"' in model_center
        assert "prefers-reduced-motion" in httpx.get(url + "style.css").text
        css = httpx.get(url + "style.css").text
        assert "body,\nbody *" in css
        assert "user-select: text !important" in css

    def test_dashboard_ids_all_resolve(self, web_server):
        url, _ = web_server
        html = httpx.get(url).text
        js = httpx.get(url + "app.js").text
        referenced = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', js))
        missing = [i for i in referenced if f'id="{i}"' not in html]
        assert not missing, f"app.js references missing element ids: {missing}"

    def test_static_favicon(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "favicon.svg")
        assert r.status_code == 200
        assert "<svg" in r.text

    def test_static_background_image(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "Tokyonightview-skyview01.webp")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/webp"
        root_file = Path.cwd() / "assets" / "branding" / "Tokyonightview-skyview01.webp"
        if root_file.is_file():
            assert r.content == root_file.read_bytes()

    def test_api_status(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "api/status")
        assert r.status_code == 200
        data = r.json()
        assert {"phase", "vitals", "provider", "model", "ticks", "loom"} <= data.keys()

    def test_api_config_round_trip(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "api/config")
        assert r.status_code == 200
        safe = r.json()
        assert "yaml" in safe and "data" in safe
        assert isinstance(safe.get("rev"), int)

    def test_api_config_rejects_stale_base_rev(self, web_server):
        """A full-config save based on an older revision must be refused.

        Applying it would silently revert permissions changed in the meantime
        (CUI, another tab) — the exact 'my grants vanished' defect.
        """
        url, rt = web_server
        rt._cfg.set_tools_enabled(["shell"])
        rt._persist_config()
        r = httpx.post(
            url + "api/config",
            json={"data": {"threshold": {"max_daily_letters": 7}}, "base_rev": 0},
        )
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "stale_config"
        assert rt._cfg.tools_enabled() == {"shell"}

    def test_api_config_accepts_current_base_rev(self, web_server):
        url, _ = web_server
        rev = httpx.get(url + "api/config").json()["rev"]
        r = httpx.post(
            url + "api/config",
            json={"data": {"threshold": {"max_daily_letters": 7}}, "base_rev": rev},
        )
        assert r.status_code == 200
        assert r.json()["rev"] == rev + 1

    def test_api_config_partial_patch_keeps_permissions(self, web_server):
        """A behavior-form patch must not carry stale permission keys."""
        url, rt = web_server
        rt._cfg.set_tools_enabled(["shell"])
        rt._persist_config()
        r = httpx.post(
            url + "api/config",
            json={"data": {"threshold": {"max_daily_letters": 9}}},
        )
        assert r.status_code == 200
        assert rt._cfg.tools_enabled() == {"shell"}
        assert rt._cfg.get("threshold", "max_daily_letters") == 9

    def test_api_permissions_save_bumps_config_rev(self, web_server):
        """Permission writes participate in the same staleness contract."""
        from types import SimpleNamespace

        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                pass

            def set_tools(self, tools: set[str]) -> None:
                pass

            def enabled_tools(self) -> set[str]:
                return {"shell", "edit", "speak"}

        url, rt = web_server
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=FakeExecutor()))
        before = httpx.get(url + "api/config").json()["rev"]
        r = httpx.post(_permissions_url(web_server), json={"mode": "auto"})
        assert r.status_code == 200
        after = httpx.get(url + "api/config").json()["rev"]
        assert after == before + 1

    def test_api_lang_switch(self, web_server):
        url, rt = web_server
        assert rt.lang == "en"
        r = httpx.post(url + "api/lang", json={"lang": "ja"})
        assert r.status_code == 200
        assert r.json()["lang"] == "ja"
        assert rt.lang == "ja"
        i18n = httpx.get(url + "api/i18n").json()
        assert i18n["lang"] == "ja"
        assert i18n["strings"]["bg_abstract"] == "\u62bd\u8c61\u753b"

    def test_api_lang_rejects_unknown(self, web_server):
        url, rt = web_server
        r = httpx.post(url + "api/lang", json={"lang": "xx"})
        assert r.status_code == 400
        assert r.json()["error"] == "unsupported language"
        assert rt.lang == "en"

    def test_api_config_enables_model_switching(self, web_server):
        url, _ = web_server
        r = httpx.post(
            url + "api/config",
            json={"data": {"providers": {"model_switching_enabled": True}}},
        )
        assert r.status_code == 200
        assert r.json()["data"]["providers"]["model_switching_enabled"] is True

    def test_api_secret_set_and_delete(self, web_server):
        url, _ = web_server
        r = httpx.post(
            url + "api/secrets",
            json={"key": "openai:api_key", "value": "sk-test-abcdefghi"},
        )
        assert r.status_code == 200
        r = httpx.delete(url + "api/secrets/openai:api_key")
        assert r.status_code == 200

    def test_api_bind_unknown_purpose(self, web_server):
        url, _ = web_server
        r = httpx.post(
            url + "api/bind",
            json={"purpose": "not_a_purpose", "provider": "openai", "model_id": "gpt-4o"},
        )
        assert r.status_code == 400

    def test_api_permissions_get_shape(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "api/permissions")
        assert r.status_code == 200
        data = r.json()
        assert data["mode"] == "policy"
        assert data["valid_modes"] == ["policy", "auto", "god"]
        assert "sandbox_overrides" in data
        assert "description" in data
        assert "tools" in data
        assert data["tools"]["catalog"]
        assert data["tools"]["enabled"]

    def test_api_permissions_sets_tools(self, web_server):
        from types import SimpleNamespace

        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"
                self.tools: set[str] = set()
                self.sandbox = SimpleNamespace()

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                pass

            def set_tools(self, tools: set[str]) -> None:
                self.tools = set(tools)

            def enabled_tools(self) -> set[str]:
                return set(self.tools)

        url, rt = web_server
        executor = FakeExecutor()
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=executor))
        r = httpx.post(
            url + "api/permissions",
            json={"mode": "auto", "tools": ["shell", "edit", "speak"]},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        permissions = data["permissions"]
        assert permissions["tools"]["enabled"] == ["edit", "shell", "speak"]
        assert executor.tools == {"shell", "edit", "speak"}
        assert rt.cfg.tools_enabled() == {"shell", "edit", "speak"}
        assert permissions["mode"] == "auto"

    def test_api_permissions_with_tools_persists_once(self, web_server, monkeypatch):
        """One Apply click must not create two independent config writes."""
        from types import SimpleNamespace

        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"
                self.tools: set[str] = set()

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def set_tools(self, tools: set[str]) -> None:
                self.tools = set(tools)

        url, rt = web_server
        executor = FakeExecutor()
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=executor))
        writes: list[None] = []
        monkeypatch.setattr(rt, "_persist_config", lambda: writes.append(None))

        response = httpx.post(
            url + "api/permissions",
            json={"mode": "auto", "tools": ["shell", "edit"]},
        )

        assert response.status_code == 200
        assert writes == [None]
        assert executor.tools == {"shell", "edit"}

    def test_api_permissions_set_mode_and_overrides(self, web_server):
        from types import SimpleNamespace

        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"
                self.overrides: dict = {}
                self.sandbox = SimpleNamespace()

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                self.overrides = overrides

        url, rt = web_server
        executor = FakeExecutor()
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=executor))
        r = httpx.post(
            url + "api/permissions",
            json={
                "mode": "auto",
                "overrides": {
                    "network_deny": False,
                    "allow_destructive": True,
                    "allow_chaining": False,
                    "allow_workspace_escape": False,
                    "timeout_seconds": 45,
                },
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        permissions = data["permissions"]
        assert permissions["mode"] == "auto"
        sb = permissions["sandbox_overrides"]
        assert sb["network_deny"] is False
        assert sb["allow_destructive"] is True
        assert sb["timeout_seconds"] == 45
        assert executor.mode == "auto"
        assert executor.overrides["timeout_seconds"] == 45

    def test_api_permissions_rejects_unknown_mode(self, web_server):
        from types import SimpleNamespace

        class FakeExecutor:
            def current_mode(self) -> str:
                return "policy"

            def set_mode(self, mode: str) -> None:
                if mode not in ("policy", "auto", "god"):
                    raise ValueError(f"permission_mode {mode!r} invalid")

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                pass

        url, rt = web_server
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=FakeExecutor()))
        r = httpx.post(url + "api/permissions", json={"mode": "nonsense"})
        assert r.status_code == 400

    def test_api_permissions_rejects_empty_payload(self, web_server):
        """A save that changes nothing must be refused, not silently ignored."""
        r = httpx.post(_permissions_url(web_server), json={})
        assert r.status_code == 400

    def test_api_permissions_rejects_unknown_override_key(self, web_server):
        r = httpx.post(
            _permissions_url(web_server),
            json={"overrides": {"allow_nuclear_launch": True}},
        )
        assert r.status_code == 400

    def test_api_permissions_rejects_non_boolean_override(self, web_server):
        r = httpx.post(
            _permissions_url(web_server),
            json={"overrides": {"network_deny": "yes"}},
        )
        assert r.status_code == 400

    def test_api_permissions_rejects_invalid_timeout(self, web_server):
        for bad in (0, -5, "forever"):
            r = httpx.post(
                _permissions_url(web_server),
                json={"overrides": {"timeout_seconds": bad}},
            )
            assert r.status_code == 400

    def test_api_permissions_snapshot_reports_effective_sandbox(self, web_server):
        """The snapshot merges stored overrides over the shipped defaults."""
        url, rt = web_server
        rt._cfg.set_sandbox_override("network_deny", False)
        data = httpx.get(_permissions_url(web_server)).json()
        sb = data["sandbox_overrides"]
        assert sb["network_deny"] is False
        assert sb["timeout_seconds"] == 30.0
        assert data["valid_modes"] == ["policy", "auto", "god"]

    def test_api_permissions_persist_to_config_file(self, web_server):
        """Loosened permissions must survive a dashboard restart."""
        from types import SimpleNamespace

        class FakeExecutor:
            def __init__(self) -> None:
                self.mode = "policy"

            def current_mode(self) -> str:
                return self.mode

            def set_mode(self, mode: str) -> None:
                self.mode = mode

            def apply_sandbox_overrides(self, overrides: dict) -> None:
                pass

        url, rt = web_server
        rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=FakeExecutor()))
        r = httpx.post(
            url + "api/permissions",
            json={
                "mode": "god",
                "overrides": {"network_deny": False, "allow_destructive": True},
                "tools": ["shell", "edit"],
            },
        )
        assert r.status_code == 200
        reloaded = Config.load(rt.cfg.path)
        assert reloaded.permission_mode == "god"
        assert reloaded.sandbox_overrides()["allow_destructive"] is True
        assert reloaded.sandbox_overrides()["network_deny"] is False
        assert reloaded.tools_enabled() == {"shell", "edit"}

    def test_permissions_save_keeps_current_tools_when_catalog_missing(self):
        """A save with an unloaded tool grid must not disable every tool."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "toolInputs.length" in source
        assert ": null;" in source

    def test_behavior_save_sends_partial_patch_not_stale_snapshot(self):
        """The behavior form must post only the keys it manages.

        Posting the whole config snapshot silently reverted permissions that
        changed elsewhere (CUI, another tab) after the page was loaded — the
        reported 'grants vanished without touching settings' defect.
        """
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "const patch = {};" in source
        assert "await saveConfig({ data: patch }" in source
        assert "{ data: cfgData }" not in source

    def test_yaml_save_guards_with_config_revision(self):
        """A full-YAML write must carry the revision it was loaded at."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "payload.base_rev = state.configRev" in source
        assert 'data.code === "stale_config"' in source

    def test_permission_screen_keeps_unsaved_edits_on_background_refresh(self):
        """state.sync re-renders must not flip toggles the operator has not
        applied yet; the unsaved state stays visible until apply."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "if (permDirty && !force) return;" in source
        assert "if (behaviorDirty) return;" in source
        assert 'id="permDirtyBadge"' in (Path(__file__).resolve().parents[1] / "src/vigil/web/static/index.html").read_text(encoding="utf-8")

    def test_unsaved_and_stale_strings_translated_everywhere(self):
        for lang, table in TRANSLATIONS.items():
            assert "perm_unsaved" in table, f"missing perm_unsaved in {lang}"
            assert "config_stale_reload" in table, f"missing config_stale_reload in {lang}"

    def test_sse_stream_authenticates_with_capability_token(self):
        """EventSource cannot send headers and outlives the session cookie, so
        the stream URL must carry the capability token itself."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "/api/stream?token=${encodeURIComponent(VIGIL_API_TOKEN)}" in source

    def test_session_recovery_probes_before_navigating(self):
        """A stream blip must reconnect a live session, not reload the page
        into a tokenless 401; an invalid capability must raise a banner."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "window.location.replace" not in source.split("function refreshDashboardSession")[1].split("}")[0]
        assert "markSessionInvalid" in source
        assert 'nativeFetch("/api/status", { headers })' in source

    def test_fetch_wrapper_flags_401_responses(self):
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "if (res.status === 401) markSessionInvalid();" in source

    def test_permissions_save_surfaces_http_errors(self):
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "`HTTP ${res.status}`" in source

    def test_permissions_save_reconciles_lost_responses(self):
        """A reset socket may lose the response after the server committed it."""
        source = (Path(__file__).resolve().parents[1] / "src/vigil/web/static/app.js").read_text(encoding="utf-8")
        assert "const readBackSavedPermissions" in source
        assert "matchesSavedPayload(current)" in source
        assert "attempt < 3" in source

    def test_session_invalid_banner_translated_everywhere(self):
        for lang, table in TRANSLATIONS.items():
            assert "session_invalid_banner" in table, f"missing session_invalid_banner in {lang}"

    def test_core_runtime_boots_executor_with_configured_permission_mode(self, tmp_path):
        """A persisted permissive mode must be active right after boot."""
        from vigil.cli import _build_core_runtime

        cfg = Config()
        cfg.data["demesne_root"] = str(tmp_path)
        cfg.data["permission_mode"] = "god"
        runtime = _build_core_runtime(cfg, dry=True)
        assert runtime.core.executor.current_mode() == "god"

    def test_api_chat_preserves_client_timestamp(self, web_server):
        from types import SimpleNamespace

        class FakeSensorium:
            def normalize(self, **kwargs):
                return kwargs

            def emit(self, event):
                return None

        url, rt = web_server
        rt._core = SimpleNamespace(sensorium=FakeSensorium())
        sent_at = "2026-08-14T12:34:56.789Z"
        response = httpx.post(url + "api/chat", json={"text": "Keep this time.", "at": sent_at})

        assert response.status_code == 200
        messages = httpx.get(url + "api/transcript").json()["messages"]
        assert [m["kind"] for m in messages] == ["user"]
        assert messages[0] == {"kind": "user", "text": "Keep this time.", "at": sent_at}

    def test_api_chat_ignores_retried_message_id(self, web_server):
        from types import SimpleNamespace

        class FakeSensorium:
            def __init__(self):
                self.emitted = []

            def normalize(self, **kwargs):
                return kwargs

            def emit(self, event):
                self.emitted.append(event)
                return True

        url, rt = web_server
        sensorium = FakeSensorium()
        rt._core = SimpleNamespace(sensorium=sensorium)
        payload = {
            "text": "Process this once.",
            "at": "2026-08-14T12:34:56.789Z",
            "message_id": "retry-safe-1",
        }

        first = httpx.post(url + "/api/chat", json=payload)
        second = httpx.post(url + "/api/chat", json=payload)

        assert first.json() == {"ok": True}
        assert second.json() == {"ok": True, "duplicate": True}
        assert len(sensorium.emitted) == 1
        messages = httpx.get(url + "/api/transcript").json()["messages"]
        assert [(m["kind"], m["text"]) for m in messages] == [("user", "Process this once.")]

    def test_api_chat_empty(self, web_server):
        url, _ = web_server
        r = httpx.post(url + "api/chat", json={"text": "  "})
        assert r.status_code == 400

    def test_api_chat_rejects_malformed_json_without_internal_detail(self, web_server):
        url, _ = web_server
        response = httpx.post(
            url + "api/chat",
            content="{not-valid-json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 400
        assert response.json() == {"error": "invalid JSON body"}

    def test_options_does_not_grant_cross_origin_api_access(self, web_server):
        url, _ = web_server
        response = httpx.options(
            url + "api/lang",
            headers={
                "Origin": "https://untrusted.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert response.status_code == 204
        assert response.headers["allow"] == "GET, POST, DELETE, OPTIONS"
        assert "access-control-allow-origin" not in response.headers

    def test_sse_sends_snapshot(self, web_server):
        import socket
        from urllib.parse import urlparse

        url, _ = web_server
        parsed = urlparse(url)
        host, port = parsed.hostname, parsed.port
        with socket.socket() as s:
            s.settimeout(3.0)
            s.connect((host, port))
            s.sendall(b"GET /api/stream HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            buf = b""
            event_data = None
            deadline = time.monotonic() + 3.0
            while event_data is None and time.monotonic() < deadline:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n\n" in buf:
                    frame, buf = buf.split(b"\n\n", 1)
                    for line in frame.splitlines():
                        if line.startswith(b"data: "):
                            event_data = json.loads(line[6:])
                            break
                    if event_data is not None:
                        break
            assert event_data is not None, "no SSE frame received"
            assert event_data["type"] == "snapshot"
            assert "active_llms" in event_data["snapshot"]


# ----------------------------------------------------- ENDPOINTS sanity


class TestEndpointsExposed:
    """Quick sanity that the configured providers & purpose strings match."""

    def test_endpoints_have_openai_and_ollama(self):
        assert ENDPOINTS["openai"].startswith("https://")
        assert ENDPOINTS["ollama"].startswith("http://")


# ------------------------------------------------ settings search UI
class TestSettingsSearchUi:
    def test_model_center_exposes_searchable_provider_and_model_pickers(self):
        static_dir = Path(__file__).parents[1] / "src" / "vigil" / "web" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        app = (static_dir / "app.js").read_text(encoding="utf-8")
        css = (static_dir / "style.css").read_text(encoding="utf-8")

        assert 'id="providerSearch"' in html
        assert 'id="modelSearch"' in html
        assert 'id="modelPicker"' in html
        assert "renderProviderOptions" in app
        assert "renderModelOptions" in app
        assert "matchesPickerSearch" in app
        assert "let modelCatalog = []" in app
        assert ".model-picker" in css


class TestRuntimeProviderCatalog:
    def test_catalog_keeps_native_mistral_when_kit_is_unavailable(self, tmp_path, monkeypatch):
        import vigil.web.provider_kit as provider_kit

        monkeypatch.setattr(provider_kit, "providers", lambda: [])
        runtime = WebRuntime(_cfg_for(tmp_path))
        provider_ids = {item["id"] for item in runtime.provider_catalog()}
        assert "mistral" in provider_ids

    def test_catalog_only_exposes_completion_ready_providers(self, tmp_path):
        runtime = WebRuntime(_cfg_for(tmp_path))
        provider_ids = {item["id"] for item in runtime.provider_catalog()}
        assert provider_ids == {
            "openai",
            "anthropic",
            "mistral",
            "nvidia-nim",
            "openrouter",
            "ollama",
        }

    def test_model_listing_rejects_provider_without_completion_contract(self, tmp_path):
        runtime = WebRuntime(_cfg_for(tmp_path))
        with pytest.raises(ValueError, match="not enabled for VIGIL completions"):
            runtime.list_models("deepseek")


class TestChatDeliveryGuards:
    def test_chat_client_has_single_submit_and_single_render_guards(self):
        app = (Path(__file__).parents[1] / "src" / "vigil" / "web" / "static" / "app.js").read_text(
            encoding="utf-8"
        )
        assert "let chatSubmitInFlight = false;" in app
        assert "if (chatSubmitInFlight) return;" in app
        assert "chatSubmitInFlight = true;" in app
        assert "finally { chatSubmitInFlight = false; }" in app
        assert "existing.kind === m.kind && existing.text === m.text && existing.at === m.at" in app


class TestRegressionContracts:
    def test_chat_accepts_message_alias_and_rejects_non_object(self, web_server):
        url, _ = web_server
        ok = httpx.post(url + "api/chat", json={"message": "hello"})
        assert ok.status_code == 503
        assert "not started" in ok.json()["error"]
        bad = httpx.post(url + "api/chat", json=[])
        assert bad.status_code == 400
        assert bad.json()["error"] == "invalid JSON body"

    def test_unknown_approval_is_not_success(self, web_server):
        url, _ = web_server
        response = httpx.post(url + "api/approvals/no-such-id", json={"approved": True})
        assert response.status_code == 404
        assert "not found" in response.json()["error"]

    def test_empty_model_is_rejected(self, tmp_path):
        runtime = WebRuntime(_cfg_for(tmp_path))
        with pytest.raises(ValueError, match="model is required"):
            runtime.bind_model("cortex", "openai", "")

    def test_invalid_config_range_is_rejected(self, tmp_path):
        runtime = WebRuntime(_cfg_for(tmp_path))
        with pytest.raises(ConfigRefusedError, match="interval range"):
            runtime.save_config(
                data={"metronome": {"interval_min_seconds": 10, "interval_max_seconds": 1}}
            )


class TestCuiLauncherEndpoint:
    def test_open_cui_endpoint_uses_local_launcher(self, web_server, monkeypatch):
        import vigil.surface as surface

        called: dict[str, object] = {}

        def fake_launch(demesne_root):
            called["demesne_root"] = demesne_root
            return {"ok": True, "command": "vigil cui --demesne test"}

        monkeypatch.setattr(surface, "launch_cui_terminal", fake_launch)
        url, runtime = web_server
        response = httpx.post(url + "api/open-cui", json={})

        assert response.status_code == 200
        assert response.json()["ok"] is True
        assert called["demesne_root"] == runtime.cfg.demesne_root

class TestOperatorPauseApi:
    def test_pause_endpoint_toggles_the_shared_core(self, web_server):
        from types import SimpleNamespace

        class FakeCore:
            def __init__(self) -> None:
                self.paused = False
            def pause(self) -> bool:
                changed = not self.paused
                self.paused = True
                return changed
            def resume(self) -> bool:
                changed = self.paused
                self.paused = False
                return changed
            def is_paused(self) -> bool:
                return self.paused

        url, runtime = web_server
        runtime._core = FakeCore()
        runtime._runtime = SimpleNamespace(core=runtime._core)

        paused = httpx.post(url + "api/pause", json={"paused": True})
        assert paused.status_code == 200
        assert paused.json() == {"ok": True, "paused": True, "changed": True}

        resumed = httpx.post(url + "api/pause", json={"paused": False})
        assert resumed.status_code == 200
        assert resumed.json() == {"ok": True, "paused": False, "changed": True}


def test_dashboard_default_capability_token_and_headers(demesne):
    """Sensitive dashboard APIs require the one-time launch capability."""
    cfg = _cfg_for(demesne)
    rt = WebRuntime(cfg, secrets=SecretStore(backend=None, fallback_dir=demesne / "vault"))
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}/"
        denied = httpx.get(base + "api/status")
        assert denied.status_code == 401
        allowed = httpx.get(base + "api/status", params={"token": server.auth_token})
        assert allowed.status_code == 200
        for header in ("content-security-policy", "x-frame-options", "referrer-policy", "x-content-type-options"):
            assert header in allowed.headers
    finally:
        server.shutdown()
        server.server_close()


def test_unauthorized_post_drains_body_so_keepalive_survives(demesne):
    """A 401 to a POST must consume the request body; an undrained body
    poisons the pooled keep-alive socket and every later request on it
    fails as a network error ("connection to VIGIL lost")."""
    from types import SimpleNamespace

    cfg = _cfg_for(demesne)
    rt = WebRuntime(cfg, secrets=SecretStore(backend=None, fallback_dir=demesne / "vault"))

    class FakeExecutor:
        def __init__(self) -> None:
            self.mode = "policy"

        def current_mode(self) -> str:
            return self.mode

        def set_mode(self, mode: str) -> None:
            self.mode = mode

        def apply_sandbox_overrides(self, overrides: dict) -> None:
            pass

    rt._runtime = SimpleNamespace(core=SimpleNamespace(executor=FakeExecutor()))
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/", timeout=5.0) as client:
            first = client.post("/api/permissions", json={"mode": "god", "overrides": {"network_deny": False}})
            assert first.status_code == 401
            second = client.post("/api/permissions", json={"mode": "auto"})
            assert second.status_code == 401
            allowed = client.post(f"/api/permissions?token={server.auth_token}", json={"mode": "auto"})
            assert allowed.status_code == 200
    finally:
        server.shutdown()
        server.server_close()


def test_dashboard_rejects_malformed_pause_and_language_payloads(web_server):
    url, _ = web_server
    for payload in ({}, {"paused": "false"}, {"paused": 0}):
        response = httpx.post(url + "api/pause", json=payload)
        assert response.status_code == 400
    for payload in ({}, {"lang": None}, {"lang": "zz"}):
        response = httpx.post(url + "api/lang", json=payload)
        assert response.status_code == 400



class TestCrossPageSynchronization:
    def test_chat_fans_out_saved_message_to_other_pages(self, demesne):
        from types import SimpleNamespace

        class FakeSensorium:
            def normalize(self, **kwargs):
                return kwargs

            def emit(self, event):
                return True

        runtime = WebRuntime(_cfg_for(demesne))
        runtime._core = SimpleNamespace(sensorium=FakeSensorium())
        subscriber = runtime.hub.subscribe()
        sent_at = "2026-08-15T12:00:00.000Z"
        runtime.chat("Synchronize this.", at=sent_at, message_id="shared-1")

        event = subscriber.get(timeout=1.0)
        assert event["type"] == "chat"
        assert event["message"] == {
            "kind": "user",
            "text": "Synchronize this.",
            "at": sent_at,
            "message_id": "shared-1",
        }
        runtime.hub.unsubscribe(subscriber)

    def test_client_listens_for_shared_ui_and_server_state(self):
        app = (Path(__file__).parents[1] / "src" / "vigil" / "web" / "static" / "app.js").read_text(
            encoding="utf-8"
        )
        assert "window.addEventListener(\"storage\"" in app
        assert "vigil-theme" in app
        assert "vigil-accent" in app
        assert "vigil-stage-bg" in app
        assert 'case "chat":' in app
        assert 'case "state.sync":' in app

class TestDesignAuditImprovements:
    def test_design_audit_assets_and_safety_controls_are_served(self, web_server):
        url, _ = web_server
        html = httpx.get(url).text
        js = httpx.get(url + "audit-improvements.js").text
        css = httpx.get(url + "audit-improvements.css").text
        assert 'audit-improvements.css' in html
        assert 'audit-improvements.js' in html
        assert "auditOpsSummary" in js
        assert "auditSafetyBrief" in js
        assert "auditConfirmDialog" in js
        assert "audit-model-guidance" in css


def test_dashboard_capability_bootstrap_uses_cookie_without_exposing_token(demesne):
    """The one-time URL capability bootstraps an HttpOnly cookie and is never injected into HTML."""
    cfg = _cfg_for(demesne)
    rt = WebRuntime(cfg, secrets=SecretStore(backend=None, fallback_dir=demesne / "vault"))
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}/"
        client = httpx.Client()
        assert client.get(base).status_code == 401
        bootstrap = client.get(base, params={"token": server.auth_token})
        assert bootstrap.status_code == 200
        assert server.auth_token not in bootstrap.text
        assert "__VIGIL_API_TOKEN__" not in bootstrap.text
        assert "vigil_dashboard_capability" in bootstrap.headers.get("set-cookie", "")
        assert client.get(base + "api/status").status_code == 200
        assert httpx.get(base + "api/status", headers={"X-VIGIL-Token": server.auth_token}).status_code == 200
    finally:
        server.shutdown()
        server.server_close()
