"""Tests for the localhost-only product display-name (branding) feature."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from vigil.common.config import Config, ConfigRefusedError
from vigil.providers.secrets import SecretStore
from vigil.web.runtime import WebRuntime
from vigil.web.server import DashboardServer


def _cfg_for(demesne: Path) -> Config:
    cfg = Config()
    cfg.data["demesne_root"] = str(demesne)
    cfg.path = demesne / "hearth" / "config.yaml"
    return cfg


def _free_port() -> int:
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestBrandingConfig:
    def test_default_display_name_is_vigil(self):
        cfg = Config()
        assert cfg.get("branding", "display_name") == "VIGIL"

    def test_invalid_display_names_are_refused(self):
        cfg = Config()
        for bad in ("", "   ", "x" * 41):
            cfg.data["branding"] = {"display_name": bad}
            with pytest.raises(ConfigRefusedError):
                from vigil.common.config import validate_config_data

                validate_config_data(cfg.data)

    def test_custom_display_name_survives_validation(self):
        from vigil.common.config import validate_config_data

        cfg = Config()
        cfg.data["branding"] = {"display_name": "哨戒機 NEO"}
        validate_config_data(cfg.data)


class TestBrandingRuntime:
    def test_display_name_defaults_and_round_trips(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        assert rt.display_name == "VIGIL"
        assert rt.branding() == {"display_name": "VIGIL"}

        result = rt.set_display_name("  NEO Watcher ")
        assert result == {"ok": True, "display_name": "NEO Watcher"}
        assert rt.display_name == "NEO Watcher"

        reloaded = WebRuntime(Config.load(demesne / "hearth" / "config.yaml"))
        assert reloaded.display_name == "NEO Watcher"

    def test_blank_display_name_is_rejected(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        with pytest.raises(ValueError):
            rt.set_display_name("   ")

    def test_shell_html_injects_brand(self, demesne):
        rt = WebRuntime(_cfg_for(demesne))
        assert "window.__VIGIL_BRAND__" in rt.shell_html()
        rt.set_display_name("NEO")
        html = rt.shell_html()
        assert 'window.__VIGIL_BRAND__ = "NEO"' in html
        assert "/brand.js" in html

    def test_branding_script_tag_is_html_safe(self, demesne):
        import re

        rt = WebRuntime(_cfg_for(demesne))
        rt.set_display_name('NEO"</script><script>alert(1)</script>')
        tag = rt.branding_script_tag()
        payload = re.search(r"__VIGIL_BRAND__ = (.*?);</script>", tag).group(1)
        assert "<" not in payload and ">" not in payload


@pytest.fixture
def web_server(demesne):
    cfg = _cfg_for(demesne)
    store = SecretStore(backend=None, fallback_dir=demesne / "vault")
    rt = WebRuntime(cfg, secrets=store)
    port = _free_port()
    server = DashboardServer(("127.0.0.1", port), rt, auth_token="")
    import threading

    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
    )
    thread.start()
    yield f"http://127.0.0.1:{port}/", rt
    server.shutdown()
    server.server_close()


class TestBrandingServer:
    def test_branding_endpoints_round_trip(self, web_server):
        url, rt = web_server
        r = httpx.get(url + "api/branding")
        assert r.status_code == 200
        assert r.json() == {"display_name": "VIGIL"}

        r = httpx.post(url + "api/branding", json={"display_name": "Aurora"})
        assert r.status_code == 200
        assert r.json() == {"ok": True, "display_name": "Aurora"}
        assert rt.display_name == "Aurora"

        r = httpx.get(url + "api/branding")
        assert r.json() == {"display_name": "Aurora"}

    def test_branding_rejects_blank_names(self, web_server):
        url, rt = web_server
        r = httpx.post(url + "api/branding", json={"display_name": "  "})
        assert r.status_code == 400
        assert rt.display_name == "VIGIL"

    def test_branding_persists_to_config_yaml(self, web_server, demesne):
        url, _ = web_server
        httpx.post(url + "api/branding", json={"display_name": "Sentinel"})
        raw = (demesne / "hearth" / "config.yaml").read_text(encoding="utf-8")
        assert "display_name: Sentinel" in raw

    def test_index_and_specialists_shells_inject_brand(self, web_server):
        url, rt = web_server
        rt.set_display_name("Aurora")
        index = httpx.get(url).text
        assert 'window.__VIGIL_BRAND__ = "Aurora"' in index
        specialists = httpx.get(url + "specialists").text
        assert 'window.__VIGIL_BRAND__ = "Aurora"' in specialists
        assert "/brand.js" in specialists

    def test_brand_js_is_served(self, web_server):
        url, _ = web_server
        r = httpx.get(url + "brand.js")
        assert r.status_code == 200
        assert "VIGILBrand" in r.text

    def test_chat_bubble_label_follows_brand_variable(self, web_server):
        url, _ = web_server
        css = httpx.get(url + "style.css").text
        assert 'content: var(--brand-name, "VIGIL")' in css
        js = httpx.get(url + "brand.js").text
        assert "--brand-name" in js
