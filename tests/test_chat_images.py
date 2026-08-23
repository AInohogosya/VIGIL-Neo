"""Image upload: capability gating, provider payloads, and chat plumbing."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import httpx
import pytest

from vigil.common.attachments import (
    IMAGE_EXTENSIONS,
    MAX_CHAT_ATTACHMENTS,
    attachment_media_type,
    normalize_data_url,
    safe_attachment_name,
)
from vigil.common.errors import ProviderError
from vigil.common.schema import Thought
from vigil.core.cortex import Cortex
from vigil.providers.registry import (
    ProviderModel,
    ProviderRegistry,
    supports_vision,
)
from vigil.web.chat_history import WebChatHistory

# 1x1 transparent PNG
PNG_BLOB = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)
PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(PNG_BLOB).decode()


# ------------------------------------------------------------- capabilities


class TestSupportsVision:
    def test_openai_multimodal_family(self):
        assert supports_vision("openai", "gpt-4o")
        assert supports_vision("openai", "gpt-4o-mini")
        assert supports_vision("openai", "chatgpt-4o-latest")
        assert supports_vision("openai", "o3")

    def test_openai_text_only_models(self):
        assert not supports_vision("openai", "text-embedding-3-small")
        assert not supports_vision("openai", "whisper-1")
        assert not supports_vision("openai", "unknown-future-model")

    def test_anthropic_claude3_plus(self):
        assert supports_vision("anthropic", "claude-3-5-sonnet-20241022")
        assert supports_vision("anthropic", "claude-sonnet-4-20250514")
        assert not supports_vision("anthropic", "claude-2.1")
        assert not supports_vision("anthropic", "claude-instant-1.2")

    def test_mistral_only_pixtral(self):
        assert supports_vision("mistral", "pixtral-large-latest")
        assert not supports_vision("mistral", "mistral-large-latest")

    def test_ollama_local_vision_models(self):
        assert supports_vision("ollama", "llava:13b")
        assert supports_vision("ollama", "llama3.2-vision:11b")
        assert not supports_vision("ollama", "llama3.2:1b")

    def test_non_execution_provider_is_never_vision(self):
        assert not supports_vision("google", "gemini-2.0-flash")


class TestLiveVisionCapability:
    def test_openrouter_catalog_metadata_enables_unknown_model(self, demesne):
        class CatalogClient:
            async def post(self, url, **kwargs):
                class Resp:
                    def raise_for_status(self): pass
                    def json(self):
                        return {"choices": [{"message": {"content": "ok"}}]}
                return Resp()

            async def get(self, url, **kwargs):
                assert url == "https://openrouter.ai/api/v1/models"

                class Resp:
                    def raise_for_status(self): pass
                    def json(self):
                        return {"data": [{"id": "stealth/ox-alpha", "architecture": {
                            "input_modalities": ["text", "image"],
                        }}]}
                return Resp()

        registry = _registry(demesne, "openrouter", "stealth/ox-alpha", CatalogClient())
        assert asyncio.run(registry.complete("cortex", "look", images=[PNG_DATA_URL]))

    @pytest.mark.parametrize("modality,expected", [
        ("text+image->text", True),
        ("text->text", False),
    ])
    def test_legacy_modality_string(self, modality, expected):
        from vigil.providers.registry import _catalog_vision

        assert _catalog_vision({"architecture": {"modality": modality}}) is expected

    def test_provider_model_prefers_catalog_capability(self):
        model = ProviderModel(provider="openrouter", model_id="future/model", vision=True)
        assert model.to_dict()["capabilities"]["vision"] is True


# ------------------------------------------------------------ normalization


class TestAttachmentHelpers:
    def test_normalize_data_url_round_trip(self):
        decoded = normalize_data_url(PNG_DATA_URL)
        assert decoded is not None
        media_type, blob = decoded
        assert media_type == "image/png"
        assert blob == PNG_BLOB

    def test_normalize_data_url_rejects_bad_input(self):
        assert normalize_data_url("hello") is None
        assert normalize_data_url("data:text/html;base64,PGI+") is None
        assert normalize_data_url("data:image/png;base64,!!!not-base64!!!") is None

    def test_safe_attachment_name(self):
        assert safe_attachment_name("att-abc123") == "att-abc123"
        assert safe_attachment_name("../etc/passwd") is None
        assert safe_attachment_name("") is None

    def test_attachment_media_type(self):
        assert attachment_media_type("att-x.png") == "image/png"
        assert attachment_media_type("att-x.jpg") == "image/jpeg"
        assert attachment_media_type("..%2Fpasswd.png") is None
        assert attachment_media_type("att-x.exe") is None


# --------------------------------------------------------- provider payloads


class _CaptureClient:
    """Records the JSON body of the completion POST and returns a canned reply."""

    def __init__(self) -> None:
        self.last_body: dict | None = None

    async def post(self, url: str, **kwargs):
        self.last_body = kwargs.get("json")
        if url.endswith("/messages"):
            payload = {"content": [{"type": "text", "text": '{"thought":"t","reasoning":"r","acts":[]}'}]}
        elif url.endswith("/api/chat"):
            payload = {"message": {"content": '{"thought":"t","reasoning":"r","acts":[]}'}}
        else:
            payload = {"choices": [{"message": {"content": '{"thought":"t","reasoning":"r","acts":[]}'}}]}
        return _OkResp(json.dumps(payload))


class _OkResp:
    def __init__(self, text: str) -> None:
        self._text = text
        self.status_code = 200

    def json(self):
        return json.loads(self._text)

    def raise_for_status(self):
        return None


def _registry(demesne: Path, provider: str, model: str, client) -> ProviderRegistry:
    from vigil.common.config import Config
    from vigil.providers.secrets import SecretStore

    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.data.setdefault("providers", {})["default_provider"] = provider
    cfg.data.setdefault("providers", {})["default_model"] = model
    store = SecretStore(backend=None, fallback_dir=demesne / "vault")
    return ProviderRegistry(config=cfg, secrets=store, client=client)


class TestCompleteWithImages:
    def test_openai_image_content_parts(self, demesne):
        client = _CaptureClient()
        registry = _registry(demesne, "openai", "gpt-4o", client)
        asyncio.run(registry.complete("cortex", "describe this", images=[
            {"media_type": "image/png", "data": base64.b64encode(PNG_BLOB).decode()},
        ]))
        content = client.last_body["messages"][-1]["content"]
        assert isinstance(content, list)
        assert content[0] == {"type": "text", "text": "describe this"}
        assert content[1]["type"] == "image_url"
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")

    def test_anthropic_base64_blocks(self, demesne):
        client = _CaptureClient()
        registry = _registry(demesne, "anthropic", "claude-3-5-haiku-20241022", client)

        async def run():
            return await registry.complete("cortex", "what is this", images=[PNG_DATA_URL])

        asyncio.run(run())
        content = client.last_body["messages"][-1]["content"]
        assert isinstance(content, list)
        image_block = content[0]
        assert image_block["type"] == "image"
        assert image_block["source"]["type"] == "base64"
        assert image_block["source"]["media_type"] == "image/png"
        assert content[-1] == {"type": "text", "text": "what is this"}

    def test_ollama_images_field(self, demesne):
        client = _CaptureClient()
        registry = _registry(demesne, "ollama", "llava:13b", client)
        asyncio.run(registry.complete("cortex", "look", images=[{"media_type": "image/png", "data": "abc"}]))
        message = client.last_body["messages"][-1]
        assert message["images"] == ["abc"]

    def test_non_vision_model_refuses_images(self, demesne):
        client = _CaptureClient()
        registry = _registry(demesne, "openai", "text-embedding-3-small", client)
        with pytest.raises(ProviderError):
            asyncio.run(registry.complete("cortex", "look", images=[PNG_DATA_URL]))

    def test_text_only_call_stays_plain_string(self, demesne):
        client = _CaptureClient()
        registry = _registry(demesne, "openai", "gpt-4o", client)
        asyncio.run(registry.complete("cortex", "plain"))
        content = client.last_body["messages"][-1]["content"]
        assert isinstance(content, str)


# ------------------------------------------------------------------ cortex


class TestCortexAttachments:
    def _prompt(self, attachments=None):
        return {
            "creed": "c",
            "instincts": "i",
            "vitals": {},
            "focus": {},
            "loom_window": [],
            "memories": [],
            "grudges": [],
            "act_schemas": ["speak"],
            "style_guidance": "terse",
            **({"attachments": attachments} if attachments else {}),
        }

    def test_images_flow_to_llm_callable(self):
        seen = {}

        async def llm(prompt, purpose, images=None):
            seen["images"] = images
            return json.dumps({"thought": "t", "reasoning": "r", "acts": []})

        out = asyncio.run(Cortex(llm=llm).think(self._prompt([
            {"media_type": "image/png", "data": "xyz", "name": "shot.png"},
        ])))
        assert isinstance(out, Thought)
        assert seen["images"][0]["data"] == "xyz"

    def test_legacy_two_arg_llm_survives_attachments(self):
        async def llm(_prompt, _purpose):
            return json.dumps({"thought": "t", "reasoning": "r", "acts": []})

        out = asyncio.run(Cortex(llm=llm).think(self._prompt([
            {"media_type": "image/png", "data": "xyz"},
        ])))
        assert isinstance(out, Thought)


# -------------------------------------------------------------- chat history


class TestChatHistoryAttachments:
    def test_metadata_round_trip(self, demesne):
        history = WebChatHistory(demesne)
        history.append(
            kind="user",
            text="see attached",
            message_id="m1",
            attachments=[{"attachment_id": "att-1", "media_type": "image/png", "name": "a.png"}],
        )
        reloaded = WebChatHistory(demesne)
        message = reloaded.messages()[-1]
        assert message["attachments"] == [
            {"attachment_id": "att-1", "media_type": "image/png", "name": "a.png"}
        ]

    def test_raw_bytes_never_persisted(self, demesne):
        history = WebChatHistory(demesne)
        history.append(
            kind="user",
            text="img",
            attachments=[{"attachment_id": "att-1", "media_type": "image/png", "data": PNG_DATA_URL}],
        )
        raw = (demesne / "hearth" / "loom" / "web_chat.jsonl").read_text(encoding="utf-8")
        assert "base64" not in raw


# --------------------------------------------------------------- web runtime


def _cfg_for(demesne: Path):
    from vigil.common.config import Config

    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.path = demesne / "hearth" / "config.yaml"
    return cfg


def _runtime(demesne: Path):
    from vigil.common.contextkey import parse  # noqa: F401
    from vigil.providers.secrets import SecretStore
    from vigil.web.runtime import WebRuntime

    return WebRuntime(_cfg_for(demesne), secrets=SecretStore(backend=None, fallback_dir=demesne / "vault"))


class TestWebRuntimeChatImages:
    def test_chat_saves_image_and_payload_keeps_metadata_only(self, demesne):
        rt = _runtime(demesne)
        core = type("_StubCore", (), {"sensorium": None})()
        from vigil.sensorium.sensorium import Sensorium

        stub_sensorium = Sensorium()
        core.sensorium = stub_sensorium
        rt._core = core

        result = rt.chat("look at this", attachments=[{"name": "dot.png", "data_url": PNG_DATA_URL}])
        assert result == {"ok": True}

        uploads = demesne / "hearth" / "web_uploads"
        files = list(uploads.glob("att-*.*"))
        assert len(files) == 1
        assert files[0].read_bytes() == PNG_BLOB

        event = stub_sensorium.queue.get_nowait()
        meta = event.payload["attachments"][0]
        assert meta["attachment_id"].startswith("att-")
        assert set(meta) <= {"attachment_id", "media_type", "name"}
        assert event.payload["text"] == "look at this"

    def test_chat_rejects_too_many_attachments(self, demesne):
        rt = _runtime(demesne)
        items = [{"data_url": PNG_DATA_URL} for _ in range(MAX_CHAT_ATTACHMENTS + 1)]
        with pytest.raises(ValueError):
            rt.chat("spam", attachments=items)

    def test_chat_rejects_unsupported_data_url(self, demesne):
        rt = _runtime(demesne)
        with pytest.raises(ValueError):
            rt.chat("bad", attachments=[{"data_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="}])


# ------------------------------------------------------------------- server


@pytest.fixture
def web_server(demesne):
    import socket
    import threading

    from vigil.providers.secrets import SecretStore
    from vigil.sensorium.sensorium import Sensorium
    from vigil.web.runtime import WebRuntime
    from vigil.web.server import DashboardServer

    cfg = _cfg_for(demesne)
    store = SecretStore(backend=None, fallback_dir=demesne / "vault")
    rt = WebRuntime(cfg, secrets=store)
    rt._core = type("_StubCore", (), {"sensorium": Sensorium()})()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = DashboardServer(("127.0.0.1", port), rt, auth_token="")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/", rt
    server.shutdown()
    server.server_close()


class TestServerAttachmentFlow:
    def test_chat_with_image_end_to_end(self, web_server):
        url, _rt = web_server
        response = httpx.post(
            url + "api/chat",
            json={"text": "what is in this picture?", "attachments": [
                {"name": "dot.png", "data_url": PNG_DATA_URL},
            ]},
        )
        assert response.status_code == 200
        transcript = httpx.get(url + "api/transcript").json()["messages"]
        user_messages = [m for m in transcript if m["kind"] == "user"]
        assert user_messages[-1]["attachments"][0]["media_type"] == "image/png"

        attachment = user_messages[-1]["attachments"][0]
        ext = IMAGE_EXTENSIONS[attachment["media_type"]]
        image = httpx.get(url + f"api/attachment/{attachment['attachment_id']}.{ext}")
        assert image.status_code == 200
        assert image.headers["Content-Type"] == "image/png"
        assert image.content == PNG_BLOB

    def test_attachment_route_rejects_bad_names(self, web_server):
        url, _rt = web_server
        for name in ("..%2F..%2Fsecret.png", "nope.txt", "att-x"):
            r = httpx.get(url + f"api/attachment/{name}")
            assert r.status_code in (400, 404)

    def test_chat_without_attachments_still_works(self, web_server):
        url, _rt = web_server
        response = httpx.post(url + "api/chat", json={"text": "plain hello"})
        assert response.status_code == 200
