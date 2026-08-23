"""Localhost web server for the VIGIL dashboard (stdlib only).

A ``ThreadingHTTPServer`` bound to 127.0.0.1 serves:

- the static dashboard (``index.html``, ``app.js``, ``style.css``),
- a small JSON API that mirrors everything the CUI can do (chat, provider
  and model bindings, approvals, transcript, config, secrets),
- an SSE stream (``/api/stream``) fed by the ``ActivityHub`` for realtime
  visualization.

No third-party web framework is needed; the surface is intentionally small
and localhost-only.  The shell HTML is rendered server-side so the ``lang``
attribute and ``window.__VIGIL_LANG__`` are set without client routing.
"""

from __future__ import annotations

import concurrent.futures
import hmac
import json
import os
import queue
import re
import secrets
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import yaml

from vigil.common.attachments import (
  WEB_UPLOADS_DIR,
  attachment_media_type,
)
from vigil.common.errors import ConfigRefusedError
from vigil.common.log import get_logger
from vigil.web.runtime import ConfigStaleError, WebRuntime, get_gateway

log = get_logger("web.server")

MIME_TYPES: dict[str, str] = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".mp3": "audio/mpeg",
  ".wav": "audio/wav",

}
INDEX_FILE = "index.html"
STATIC_DIR: str | None = None
MAX_JSON_BODY_BYTES = 64 * 1024
# Chat with image attachments: base64 inflates bytes by ~4/3, so the cap is
# the 12 MB attachment budget plus JSON overhead headroom.
MAX_CHAT_BODY_BYTES = 24 * 1024 * 1024
DASHBOARD_COOKIE = "vigil_dashboard_capability"
DASHBOARD_ROLES = ("operator", "sales_rep", "soc_analyst", "researcher", "developer")
DASHBOARD_AUTH_PATHS = frozenset({"/", "/index.html", "/specialists", "/specialists.html"})
# Every signed provider webhook the dashboard can terminate. The isolated
# receiver (``webhook_only``) must expose exactly these paths, so keep new
# channels in this set instead of inline literals.
WEBHOOK_PATHS = frozenset({"/webhook/whatsapp", "/webhook/wechat", "/webhook/discord"})



def _static_dir() -> str:
  global STATIC_DIR
  if STATIC_DIR is None:
    STATIC_DIR = str(Path(__file__).resolve().parent / "static")
  return STATIC_DIR

def _load_webhook_seen(path: Path) -> list[str]:
  if not path.exists():
    return []
  try:
    rows = path.read_text(encoding="utf-8").splitlines()[-10_000:]
  except OSError:
    return []
  return list(dict.fromkeys(row for row in rows if row and len(row) <= 512))


class DashboardServer(ThreadingHTTPServer):
  """Server with a reference to the runtime."""

  daemon_threads = True
  allow_reuse_address = True

  def __init__(self, addr: tuple[str, int], runtime: WebRuntime, *, auth_token: str | None = None, webhook_only: bool = False) -> None:
    self.runtime = runtime
    self.auth_token = auth_token if auth_token is not None else secrets.token_urlsafe(32)
    self.webhook_only = webhook_only
    self._webhook_seen_path = runtime.cfg.demesne_root / "hearth" / "loom" / "webhook_seen.txt"
    self._webhook_seen = dict.fromkeys(_load_webhook_seen(self._webhook_seen_path))
    self._webhook_lock = threading.Lock()
    self._webhook_inflight: set[str] = set()
    super().__init__(addr, DashboardHandler)


class DashboardHandler(BaseHTTPRequestHandler):
  server: DashboardServer
  protocol_version = "HTTP/1.1"

  def log_message(self, fmt: str, *args: Any) -> None:
    # Query strings can contain a one-time dashboard capability. Never persist it.
    message = re.sub(r"([?&]token=)[^&\s]+", r"\1[REDACTED]", fmt % args, flags=re.IGNORECASE)
    log.info("web %s", message)

  def _capability_matches(self, supplied: str) -> bool:
    token = self.server.auth_token
    if not token:
      return True
    return bool(supplied and hmac.compare_digest(supplied, token))

  def _cookie_capability(self) -> str:
    cookie = SimpleCookie()
    cookie.load(self.headers.get("Cookie", ""))
    morsel = cookie.get(DASHBOARD_COOKIE)
    return morsel.value if morsel is not None else ""

  def _query_capability(self) -> str:
    return parse_qs(urlparse(self.path).query).get("token", [""])[0]

  def _dashboard_authorized(self) -> bool:
    # A fresh owner URL must supersede a stale dashboard cookie after restart.
    # Header auth remains first for API calls made by the loaded dashboard.
    supplied = self.headers.get("X-VIGIL-Token", "") or self._query_capability() or self._cookie_capability()
    return self._capability_matches(supplied)

  def _dashboard_actor(self) -> dict[str, Any]:
    # The browser may select a task, never an authority. Medical roles remain unavailable
    # until a separate authenticated clinician integration is implemented.
    return {"actor_id": "local-dashboard", "tenant_id": "local", "roles": list(DASHBOARD_ROLES)}

  # ----------------------------------------------------------------- routing --
  def do_GET(self) -> None:  # noqa: N802
    path = urlparse(self.path).path
    if self.server.webhook_only and path not in WEBHOOK_PATHS:
        return self._json({"error": "webhook endpoint not found"}, status=404)
    try:
      if (path.startswith("/api/") or path in DASHBOARD_AUTH_PATHS) and not self._dashboard_authorized():
        return self._json({"error": "unauthorized"}, status=401)
      if path in ("/", "/index.html"):
        return self._send_shell()
      if path in ("/specialists", "/specialists.html"):
        return self._send_specialists_shell()
      if path == "/api/i18n":
        return self._json(self.server.runtime.translations())
      if path == "/api/branding":
        return self._json(self.server.runtime.branding())
      if path in ("/app.js", "/style.css", "/brand.js", "/audit-improvements.js", "/audit-improvements.css", "/model-provider-rebuild.css", "/specialists.js", "/specialists.css", "/favicon.svg", "/favicon-reply.svg", "/favicon.ico"):
        return self._send_static(path.lstrip("/"))
      if path.startswith("/sounds/") or path.startswith("/assets/"):
        return self._send_static(path.lstrip("/"))

      if path == "/Tokyonightview-skyview01.webp":
        return self._send_background()
      if path == "/api/status":
        return self._json(self.server.runtime.status())
      if path == "/api/engagements":
        return self._json({"engagements": self.server.runtime.engagement_list()})
      if path == "/api/autonomy":
        return self._json(self.server.runtime.autonomy_status())
      if path == "/api/stream":
        return self._stream()
      if path == "/api/hub":
        return self._json(self.server.runtime.hub.snapshot())
      if path == "/api/config":
        return self._json(self.server.runtime.config_safe())
      if path == "/api/permissions":
        return self._json(self.server.runtime.get_permissions())
      if path == "/api/work-areas":
        return self._json(self.server.runtime.get_work_areas())
      if path == "/api/secrets":
        return self._json(self.server.runtime.secrets_status())
      if path == "/api/bindings":
        return self._json(self.server.runtime.bindings())
      if path == "/api/models":
        provider = parse_qs(urlparse(self.path).query).get("provider", [""])[0].strip()
        if not provider:
          binding = self.server.runtime.bindings().get("purposes", {}).get("cortex", "")
          provider = binding.split(":", 1)[0]
        try:
          models = self.server.runtime.list_models(provider)
          return self._json({"models": models, "error": None})
        except ValueError as exc:
          return self._json({"models": [], "error": str(exc)}, status=400)
        except Exception:  # noqa: BLE001
          log.exception("model catalog lookup failed for %s", provider)
          return self._json({"models": [], "error": "model catalog unavailable"}, status=503)
      if path == "/api/providers":
        return self._json({"providers": self.server.runtime.provider_catalog()})
      if path == "/api/transcript":
        return self._json({"messages": self.server.runtime.transcript(limit=80)})
      parts = path.split("/", 3)
      if len(parts) == 4 and parts[1:3] == ["api", "attachment"]:
        return self._send_attachment(unquote(parts[3]))
      if path == "/api/approvals":
        return self._json({"pending": self.server.runtime.pending_approvals()})
      if path == "/api/specialists/catalog":
        return self._json(self.server.runtime.specialist_catalog())
      if path == "/api/specialists":
        query = parse_qs(urlparse(self.path).query)
        domain = query.get("domain", [None])[0]
        actor = {"actor_id": "local-operator", "roles": ["operator"], "tenant_id": "local"}
        return self._json(self.server.runtime.specialist_snapshot(actor, domain=domain))
      parts = path.split("/")
      if len(parts) == 4 and parts[1:3] == ["api", "engagements"]:
        try:
          return self._json(self.server.runtime.engagement_show(unquote(parts[3])))
        except KeyError:
          return self._json({"error": "engagement not found"}, status=404)
      if len(parts) == 5 and parts[1:4] == ["api", "specialists", "tasks"]:
        actor = {"actor_id": "local-operator", "roles": ["operator"], "tenant_id": "local"}
        task = self.server.runtime.specialist_task_detail(unquote(parts[4]), actor)
        if task is None:
          return self._json({"error": "specialist task not found"}, status=404)
        return self._json(task)
      # Webhook verification endpoints (GET)
      if path == "/webhook/whatsapp":
        return self._webhook_whatsapp_verify()
      if path == "/webhook/discord":
        return self._webhook_discord_verify()
      if path == "/webhook/wechat":
        return self._webhook_wechat_verify()
      return self._json({"error": f"no such endpoint {path}"}, status=404)
    except BrokenPipeError:
      return
    except Exception:  # noqa: BLE001 - never disclose implementation details
      log.exception("web GET %s failed", path)
      return self._json({"error": "internal server error"}, status=500)

  def _drain_body(self) -> None:
    """Consume an unread request body so keep-alive stays in sync.

    Responding to a POST before draining its body leaves those bytes in the
    socket; the next request on the pooled connection then parses them as a
    request line and the browser sees cascading connection failures.
    """
    try:
      length = int(self.headers.get("Content-Length", 0))
    except ValueError:
      length = 0
    if 0 < length <= MAX_CHAT_BODY_BYTES:
      self.rfile.read(length)

  def do_POST(self) -> None:  # noqa: N802
    path = urlparse(self.path).path
    try:
      if self.server.webhook_only and path not in WEBHOOK_PATHS:
        self._drain_body()
        return self._json({"error": "webhook endpoint not found"}, status=404)
      if path.startswith("/api/") and not self._dashboard_authorized():
        self._drain_body()
        return self._json({"error": "unauthorized"}, status=401)
      if path == "/webhook/whatsapp":
        return self._run_async_webhook(self._webhook_whatsapp_receive())
      if path == "/webhook/discord":
        return self._run_async_webhook(self._webhook_discord_receive())
      if path == "/webhook/wechat":
        return self._run_async_webhook(self._webhook_wechat_receive())
      try:
        body = self._read_json(
          max_bytes=MAX_CHAT_BODY_BYTES if path == "/api/chat" else MAX_JSON_BODY_BYTES
        )
      except (UnicodeDecodeError, ValueError):
        return self._json({"error": "invalid JSON body"}, status=400)
      if path == "/api/operator-action":
        if self.server.runtime.get_permissions().get("mode") != "god":
          return self._json({"error": "operator action requires god mode"}, status=403)
        command = body.get("command")
        if not isinstance(command, str) or not command.strip():
          return self._json({"error": "command is required"}, status=400)
        import asyncio

        from vigil.common.schema import Act
        core, loop = self.server.runtime._core, self.server.runtime._loop
        if core is None or loop is None:
          return self._json({"error": "core loop not running"}, status=503)
        act = Act(type="shell", reason="authenticated localhost operator maintenance", params={"command": command, "cwd": "workspace"})
        receipt = asyncio.run_coroutine_threadsafe(core.executor.execute(act), loop).result(timeout=610)
        return self._json({"ok": receipt.ok, "receipt": receipt.to_dict()})
      if path == "/api/open-cui":
        from vigil.surface import launch_cui_terminal
        result = launch_cui_terminal(self.server.runtime.cfg.demesne_root)
        return self._json(result, status=200 if result.get("ok") else 409)
      if path == "/api/chat":
        try:
          return self._json(self.server.runtime.chat(
              body.get("text", body.get("message", "")),
              at=body.get("at"),
              message_id=body.get("message_id"),
              attachments=body.get("attachments"),
            ))
        except ValueError as exc:
          return self._json({"error": str(exc)}, status=400)
        except RuntimeError as exc:
          return self._json({"error": str(exc)}, status=503)
      if path == "/api/specialists/tasks":
        try:
          body = {**body, "actor": self._dashboard_actor()}
          return self._json(self.server.runtime.specialist_task(body), status=202)
        except (ValueError, RuntimeError) as exc:
          return self._json({"error": str(exc)}, status=400)
      if path == "/api/specialists/approvals":
        try:
          body = {**body, "actor": self._dashboard_actor()}
          return self._json(self.server.runtime.specialist_request_approval(body), status=201)
        except (KeyError, ValueError, RuntimeError) as exc:
          return self._json({"error": str(exc)}, status=400)
      if path == "/api/specialists/approvals/decision":
        try:
          body = {**body, "actor": self._dashboard_actor()}
          decided = self.server.runtime.specialist_decide_approval(body)
          return self._json({"decided": decided}, status=200 if decided else 404)
        except (ValueError, RuntimeError) as exc:
          return self._json({"error": str(exc)}, status=400)
      if path == "/api/activity/clear":
        self.server.runtime.clear_activity_history()
        self.server.runtime.hub.emit({"type": "activity.clear"})
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"ok": True})
      if path == "/api/engagements/control":
        try:
          engagement_id = str(body.get("engagement_id", "")).strip()
          action = str(body.get("action", "")).strip()
          if not engagement_id:
            return self._json({"error": "engagement_id is required"}, status=400)
          return self._json({"ok": True, **self.server.runtime.engagement_control(engagement_id, action, reason=str(body.get("reason", "")))})
        except KeyError:
          return self._json({"error": "engagement not found"}, status=404)
        except ValueError as exc:
          return self._json({"error": str(exc)}, status=400)
      if path == "/api/autonomy":
        paused = body.get("paused")
        if not isinstance(paused, bool):
          return self._json({"error": "paused must be a JSON boolean"}, status=400)
        return self._json({"ok": True, **self.server.runtime.set_autonomy_paused(paused)})
      if path == "/api/pause":
        try:
          paused = body.get("paused")
          if not isinstance(paused, bool):
            return self._json({"error": "paused must be a JSON boolean"}, status=400)
          pause_result = self.server.runtime.set_paused(paused)
          self.server.runtime.hub.emit({"type": "state.sync"})
          return self._json({"ok": True, **pause_result})
        except RuntimeError as exc:
          return self._json({"error": str(exc)}, status=503)
      if path == "/api/config":
        try:
          saved = self.server.runtime.save_config(
            yaml_text=body.get("yaml"), data=body.get("data"),
            base_rev=body.get("base_rev"),
          )
          self.server.runtime.hub.emit({"type": "state.sync"})
          return self._json({"ok": True, "data": saved, "rev": self.server.runtime.config_rev})
        except ConfigStaleError as exc:
          # The editor was loaded before an unrelated settings change; saving
          # would revert that change, so the client must reload instead.
          return self._json({"error": str(exc), "code": "stale_config"}, status=409)
        except ConfigRefusedError as exc:
          return self._json({"error": str(exc)}, status=403)
        except (TypeError, ValueError, yaml.YAMLError) as exc:
          return self._json({"error": str(exc)}, status=400)
      if path == "/api/secrets":
        key = str(body.get("key", "")).strip()
        value = str(body.get("value", ""))
        try:
          if body.get("delete"):
            self.server.runtime.delete_secret(key)
          else:
            self.server.runtime.set_secret(key, value)
        except ValueError as exc:
          return self._json({"error": str(exc)}, status=400)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"ok": True, "key": key, "deleted": bool(body.get("delete"))})
      if path == "/api/branding":
        try:
          result = self.server.runtime.set_display_name(body.get("display_name"))
        except (TypeError, ValueError) as exc:
          return self._json({"error": str(exc)}, status=400)
        except ConfigRefusedError as exc:
          return self._json({"error": str(exc)}, status=403)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json(result)
      if path == "/api/lang":
        lang = body.get("lang")
        if not isinstance(lang, str) or lang not in self.server.runtime.translations()["supported"]:
          return self._json({"error": "unsupported language"}, status=400)
        self.server.runtime.set_lang(lang)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"ok": True, "lang": self.server.runtime.lang})
      if path == "/api/permissions":
        try:
          result = self.server.runtime.set_permission_mode(
            body.get("mode"), body.get("overrides"), tools=body.get("tools")
          )
        except ValueError as exc:
          return self._json({"error": str(exc)}, status=400)
        except RuntimeError as exc:
          return self._json({"error": str(exc)}, status=503)
        except Exception:  # noqa: BLE001
          log.exception("permissions POST failed")
          return self._json({"error": "permission update failed"}, status=500)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"ok": True, "permissions": result})
      if path == "/api/work-areas":
        try:
          result = self.server.runtime.update_work_area(body)
        except ValueError as exc:
          # Includes the explicit-confirmation requirement: the dashboard only
          # sends confirm=true after its dialog, so a missing flag lands here.
          return self._json({"error": str(exc), "code": "confirmation_required" if "confirm" in str(exc) else "invalid"}, status=400)
        except RuntimeError as exc:
          return self._json({"error": str(exc)}, status=503)
        except Exception:  # noqa: BLE001
          log.exception("work areas POST failed")
          return self._json({"error": "work area update failed"}, status=500)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"ok": True, "work_areas": result})
      if path == "/api/bind":
        try:
          result = self.server.runtime.bind_model(
            purpose=str(body.get("purpose", "cortex")),
            provider=str(body.get("provider", "")),
            model_id=str(body.get("model_id", body.get("model", ""))),
          )
        except (ValueError, RuntimeError) as exc:
          return self._json({"error": str(exc)}, status=400)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json(result)
      if path == "/api/model-mode":
        try:
          enabled = body.get("enabled")
          if not isinstance(enabled, bool):
            return self._json({"error": "enabled must be a JSON boolean"}, status=400)
          result = self.server.runtime.set_model_switching(enabled)
        except (TypeError, ValueError, RuntimeError) as exc:
          return self._json({"error": str(exc)}, status=400)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json(result)
      parts = path.split("/")
      if len(parts) == 4 and parts[1] == "api" and parts[2] == "approvals":
        proposal_id = unquote(parts[3])
        decision = bool(body.get("decision", body.get("approved", False)))
        if not proposal_id:
          return self._json({"error": "approval id is required"}, status=400)
        resolved = self.server.runtime.decide_approval(proposal_id, decision)
        if not resolved:
          return self._json({"error": "approval not found or already resolved"}, status=404)
        self.server.runtime.hub.emit({"type": "state.sync"})
        return self._json({"resolved": True})
      return self._json({"error": f"no such endpoint {path}"}, status=404)
    except (BrokenPipeError, ConnectionResetError):
      return
    except Exception:  # noqa: BLE001 - never disclose implementation details
      log.exception("web POST %s failed", path)
      return self._json({"error": "internal server error"}, status=500)

  def do_DELETE(self) -> None:  # noqa: N802
    path = urlparse(self.path).path
    try:
      if path.startswith("/api/") and not self._api_authorized():
        self._drain_body()
        return self._json({"error": "unauthorized"}, status=401)
      parts = path.split("/")
      if len(parts) == 4 and parts[1] == "api" and parts[2] == "secrets":
        self.server.runtime.delete_secret(unquote(parts[3]))
        return self._json({"ok": True})
      return self._json({"error": f"no such endpoint {path}"}, status=404)
    except ValueError as exc:
      return self._json({"error": str(exc)}, status=400)
    except Exception:  # noqa: BLE001
      log.exception("web DELETE %s failed", path)
      return self._json({"error": "internal server error"}, status=500)

  def do_OPTIONS(self) -> None:  # noqa: N802
    self.send_response(HTTPStatus.NO_CONTENT)
    # The dashboard is a same-origin localhost application. Do not grant
    # arbitrary webpages permission to invoke state-changing APIs.
    self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
    self.send_header("Content-Length", "0")
    self.end_headers()

  # --- helpers ---------------------------------------------------------------
  def _read_json(self, *, max_bytes: int = MAX_JSON_BODY_BYTES) -> dict[str, Any]:
    try:
      length = int(self.headers.get("Content-Length", 0))
    except ValueError as exc:
      raise ValueError("invalid Content-Length") from exc
    if length < 0 or length > max_bytes:
      raise ValueError(f"JSON body exceeds the {max_bytes // 1024} KiB limit")
    raw = self.rfile.read(length) if length else b"{}"
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
      raise ValueError("JSON body must be an object")
    return data

  def _api_authorized(self) -> bool:
    # Compatibility name for tests and extensions; all protected paths use the
    # same cookie/header/query bootstrap validation.
    return self._dashboard_authorized()

  def _set_capability_cookie(self) -> None:
    if self._capability_matches(self._query_capability()):
      self.send_header(
        "Set-Cookie",
        f"{DASHBOARD_COOKIE}={self.server.auth_token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=3600",
      )
  def _security_headers(self) -> None:
    self.send_header("X-Content-Type-Options", "nosniff")
    self.send_header("X-Frame-Options", "DENY")
    self.send_header("Referrer-Policy", "no-referrer")
    self.send_header("Cross-Origin-Resource-Policy", "same-origin")
    self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
  def _method_not_allowed(self) -> None:
    self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
    self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
    self.send_header("Content-Length", "0")
    self.end_headers()
  def do_HEAD(self) -> None:  # noqa: N802
    self._method_not_allowed()
  def do_PUT(self) -> None:  # noqa: N802
    self._method_not_allowed()
  def _send_shell(self) -> None:
    body = self.server.runtime.shell_html().encode("utf-8")
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self._set_capability_cookie()
    self.send_header("Content-Type", MIME_TYPES[".html"])
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-cache")
    self.end_headers()
    self.wfile.write(body)

  def _send_specialists_shell(self) -> None:
    """Serve the dedicated catalog-driven specialist operations surface."""
    target = Path(_static_dir()) / "specialists.html"
    if not target.is_file():
      return self._json({"error": "specialist surface not found"}, status=404)
    raw = target.read_text(encoding="utf-8").replace('<html lang="ja"', f'<html lang="{self.server.runtime.lang}"', 1)
    body = raw.replace(
      "</head>", self.server.runtime.branding_script_tag() + "</head>", 1
    ).encode("utf-8")
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self._set_capability_cookie()
    self.send_header("Content-Type", MIME_TYPES[".html"])
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-cache")
    self.end_headers()
    self.wfile.write(body)

  def _send_attachment(self, filename: str) -> None:
    """Serve a stored chat image from the Demesne uploads directory."""
    runtime = self.server.runtime
    media = attachment_media_type(filename)
    if media is None:
      return self._json({"error": "not found"}, status=404)
    target = runtime.cfg.demesne_root.joinpath(*WEB_UPLOADS_DIR) / filename
    if not target.is_file():
      return self._json({"error": "not found"}, status=404)
    payload = target.read_bytes()
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self.send_header("Content-Type", media)
    self.send_header("Content-Length", str(len(payload)))
    self.send_header("Cache-Control", "no-cache")
    self.end_headers()
    self.wfile.write(payload)

  def _send_background(self) -> None:
    """Serve the dashboard wallpaper from the project root (CWD) when present,
    falling back to the bundled copy in ``static/``."""
    root_file = Path.cwd() / "assets" / "branding" / "Tokyonightview-skyview01.webp"
    if root_file.is_file():
      return self._send_file(root_file)
    return self._send_static("Tokyonightview-skyview01.webp")

  def _send_static(self, name: str) -> None:
    base = Path(_static_dir()).resolve()
    target = (base / name).resolve()
    if base not in target.parents and target != base:
      return self._json({"error": "forbidden"}, status=403)
    if not target.is_file():
      return self._json({"error": "not found"}, status=404)
    self._send_file(target)

  def _send_file(self, target: Path) -> None:
    payload = target.read_bytes()
    mime = MIME_TYPES.get(target.suffix, "application/octet-stream")
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self.send_header("Content-Type", mime)
    self.send_header("Content-Length", str(len(payload)))
    self.send_header("Cache-Control", "no-cache")
    self.end_headers()
    self.wfile.write(payload)

  def _json(self, payload: Any, status: int = 200) -> None:
    body = json.dumps(payload).encode("utf-8")
    self.send_response(status)
    self._security_headers()
    self.send_header("Content-Type", "application/json; charset=utf-8")
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-store")
    self.end_headers()
    self.wfile.write(body)

  def _stream(self) -> None:
    """Server-Sent Events: replay history, then stream every hub event."""
    runtime = self.server.runtime
    hub = runtime.hub
    q = hub.subscribe()
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
    self.send_header("Cache-Control", "no-cache")
    self.send_header("Connection", "keep-alive")
    self.end_headers()
    log.info("web SSE connected from %s", self.client_address[0])
    try:
      first = {"type": "snapshot", "snapshot": hub.snapshot()}
      self._sse_write(first)
      while True:
        try:
          event = q.get(timeout=15.0)
        except queue.Empty:
          self.wfile.write(b": ping\n\n")
          self.wfile.flush()
          continue
        self._sse_write(event)
    except (BrokenPipeError, ConnectionResetError, OSError) as exc:
      log.info("web SSE disconnected from %s: %s", self.client_address[0], type(exc).__name__)
    except Exception:  # noqa: BLE001 - a broken stream must not kill the server
      log.exception("web SSE stream failed")
    finally:
      hub.unsubscribe(q)

  def _sse_write(self, event: dict[str, Any]) -> None:
    payload = json.dumps(event, ensure_ascii=False)
    self.wfile.write(f"data: {payload}\n\n".encode())
    self.wfile.flush()
  def _begin_webhook_event(self, channel: str, event_id: str) -> bool:
    """Reserve one delivery without marking it durable until intake succeeds."""
    if not event_id:
      return False
    key = f"{channel}:{event_id}"
    with self.server._webhook_lock:
      if key in self.server._webhook_seen or key in self.server._webhook_inflight:
        return False
      self.server._webhook_inflight.add(key)
      return True

  def _complete_webhook_event(self, channel: str, event_id: str) -> bool:
    """Persist a receipt only after the event is accepted by the gateway."""
    key = f"{channel}:{event_id}"
    with self.server._webhook_lock:
      self.server._webhook_inflight.discard(key)
      if key in self.server._webhook_seen:
        return True
      trimmed = False
      if len(self.server._webhook_seen) >= 10_000:
        self.server._webhook_seen.pop(next(iter(self.server._webhook_seen)))
        trimmed = True
      self.server._webhook_seen[key] = None
      try:
        self.server._webhook_seen_path.parent.mkdir(parents=True, exist_ok=True)
        if trimmed:
          self.server._webhook_seen_path.write_text("\n".join(self.server._webhook_seen) + "\n", encoding="utf-8")
        else:
          with self.server._webhook_seen_path.open("a", encoding="utf-8") as fh:
            fh.write(key + "\n")
      except OSError:
        self.server._webhook_seen.pop(key, None)
        return False
      return True

  def _abandon_webhook_event(self, channel: str, event_id: str) -> None:
    """Release a failed delivery so the provider may safely retry it."""
    with self.server._webhook_lock:
      self.server._webhook_inflight.discard(f"{channel}:{event_id}")
  def _run_async_webhook(self, coro) -> None:
    """Run an async webhook handler on the core's event loop."""
    import asyncio
    runtime = self.server.runtime
    loop = getattr(runtime, "_loop", None)
    if loop is None or loop.is_closed():
      self._json({"error": "core loop not running"}, status=503)
      return
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
      try:
        future.result(timeout=30.0)
      except concurrent.futures.TimeoutError:
        future.cancel()
        self._json({"error": "webhook processing timed out"}, status=504)
        return
    except Exception:
      log.exception("webhook handler failed")
      self._json({"error": "webhook processing failed"}, status=500)
    finally:
      coro.close()

  # --- webhook handlers -------------------------------------------------------
  def _webhook_whatsapp_verify(self) -> None:
    """WhatsApp webhook verification (GET)."""
    from urllib.parse import parse_qs, urlparse
    query = parse_qs(urlparse(self.path).query)
    mode = query.get("hub.mode", [""])[0]
    token = query.get("hub.verify_token", [""])[0]
    challenge = query.get("hub.challenge", [""])[0]

    # Verify token matches config
    store = self.server.runtime._store()
    expected_token = store.get("whatsapp:verify_token") or ""

    if mode == "subscribe" and token == expected_token and challenge:
      self.send_response(HTTPStatus.OK)
      self.send_header("Content-Type", "text/plain")
      self.end_headers()
      self.wfile.write(challenge.encode())
    else:
      self.send_response(HTTPStatus.FORBIDDEN)
      self.end_headers()

  async def _webhook_whatsapp_receive(self) -> None:
    """Receive only signed, bounded, well-formed WhatsApp deliveries."""
    import hashlib
    try:
      length = int(self.headers.get("Content-Length", "0"))
    except ValueError:
      return self._json({"error": "invalid Content-Length"}, status=400)
    if length < 0 or length > MAX_JSON_BODY_BYTES:
      return self._json({"error": "payload too large"}, status=413)
    raw = self.rfile.read(length) if length else b"{}"
    runtime = self.server.runtime
    app_secret = runtime._store().get("whatsapp:app_secret") or ""
    signature = self.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    if not app_secret or not hmac.compare_digest(signature, expected):
      return self._json({"error": "invalid webhook signature"}, status=403)
    try:
      data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
      return self._json({"error": "invalid JSON body"}, status=400)
    if not isinstance(data, dict) or not isinstance(data.get("entry", []), list):
      return self._json({"error": "invalid webhook payload"}, status=400)
    gateway = get_gateway()
    if gateway is None:
      return self._json({"error": "gateway not ready"}, status=503)
    allowed = getattr(runtime, "_whatsapp_allowed", None)
    for entry in data.get("entry", []):
      if not isinstance(entry, dict) or not isinstance(entry.get("changes", []), list):
        continue
      for change in entry["changes"]:
        value = change.get("value") if isinstance(change, dict) else None
        messages = value.get("messages", []) if isinstance(value, dict) else []
        if not isinstance(messages, list):
          continue

        for msg in messages:
          if not isinstance(msg, dict):
            continue
          wa_id = msg.get("from")
          text_node = msg.get("text")
          text = text_node.get("body") if isinstance(text_node, dict) else None
          event_id = msg.get("id")
          if not isinstance(wa_id, str) or not wa_id or not isinstance(text, str) or not text or not isinstance(event_id, str) or not event_id:
            continue
          if allowed is not None and wa_id not in allowed:
            continue
          if not self._begin_webhook_event("whatsapp", event_id):
            continue
          try:
            await gateway.receive("whatsapp", {
              "context_key": f"whatsapp:dm:{wa_id}", "text": text,
              "from": wa_id, "message_id": event_id,
              "dedup_key": f"whatsapp:{event_id}",
            })
          except Exception:
            self._abandon_webhook_event("whatsapp", event_id)
            raise
          if not self._complete_webhook_event("whatsapp", event_id):
            raise RuntimeError("could not persist WhatsApp webhook receipt")
    self._json({"status": "ok"})

  def _webhook_discord_verify(self) -> None:
    self._json({"status": "discord uses POST only"})


  async def _webhook_discord_receive(self) -> None:
    """Receive only authentic Discord interactions and message deliveries."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
      length = int(self.headers.get("Content-Length", "0"))
    except ValueError:
      return self._json({"error": "invalid Content-Length"}, status=400)
    if length < 0 or length > MAX_JSON_BODY_BYTES:
      return self._json({"error": "payload too large"}, status=413)
    raw = self.rfile.read(length) if length else b"{}"
    store = self.server.runtime._store()
    public_key = store.get("discord:public_key") or ""
    signature = self.headers.get("X-Signature-Ed25519", "")
    timestamp = self.headers.get("X-Signature-Timestamp", "")
    if not public_key or not signature or not timestamp:
      return self._json({"error": "missing Discord webhook signature"}, status=401)
    try:
      Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(
        bytes.fromhex(signature), timestamp.encode() + raw
      )
    except (ValueError, InvalidSignature):
      return self._json({"error": "invalid Discord webhook signature"}, status=401)
    try:
      data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
      return self._json({"error": "invalid JSON body"}, status=400)
    if not isinstance(data, dict):
      return self._json({"error": "invalid webhook payload"}, status=400)
    if data.get("type") == 1:
      return self._json({"type": 1})
    event_id = data.get("id")
    channel_id = data.get("channel_id")
    text = data.get("content")
    author = data.get("author", {})
    author_id = author.get("id") if isinstance(author, dict) else None
    if not isinstance(event_id, str) or not event_id or not isinstance(channel_id, str) or not channel_id or not isinstance(text, str) or not text:
      return self._json({"error": "invalid Discord message payload"}, status=400)
    runtime = self.server.runtime
    allowed = getattr(runtime, "_discord_allowed", None)
    if allowed is not None and channel_id not in allowed:
      return self._json({"status": "ignored"})
    if not self._begin_webhook_event("discord", event_id):
      return self._json({"status": "duplicate"})
    gateway = get_gateway()
    if gateway is None:
      self._abandon_webhook_event("discord", event_id)
      return self._json({"error": "gateway not ready"}, status=503)
    try:
      await gateway.receive("discord", {
        "context_key": f"discord:channel:{channel_id}", "text": text,
        "author_id": author_id or "", "message_id": event_id,
        "dedup_key": f"discord:{event_id}",
      })
    except Exception:
      self._abandon_webhook_event("discord", event_id)
      raise
    if not self._complete_webhook_event("discord", event_id):
      raise RuntimeError("could not persist Discord webhook receipt")
    self._json({"status": "ok"})
  def _webhook_wechat_verify(self) -> None:
    import hashlib
    query = parse_qs(urlparse(self.path).query)
    signature = query.get("signature", [""])[0]
    timestamp = query.get("timestamp", [""])[0]
    nonce = query.get("nonce", [""])[0]
    echostr = query.get("echostr", [""])[0]
    token = self.server.runtime._store().get("wechat:api_key") or ""
    expected = hashlib.sha1("".join(sorted([token, timestamp, nonce])).encode()).hexdigest()
    if token and echostr and hmac.compare_digest(signature, expected):
      self.send_response(HTTPStatus.OK)
      self._security_headers()
      self.send_header("Content-Type", "text/plain; charset=utf-8")
      self.end_headers()
      self.wfile.write(echostr.encode())
      return
    self._json({"error": "invalid WeChat verification"}, status=403)

  async def _webhook_wechat_receive(self) -> None:
    """Receive only signed, bounded encrypted WeChat callbacks."""
    import hashlib

    from defusedxml import ElementTree as ET
    try:
      length = int(self.headers.get("Content-Length", "0"))
    except ValueError:
      return self._json({"error": "invalid Content-Length"}, status=400)
    if length <= 0 or length > MAX_JSON_BODY_BYTES:
      return self._json({"error": "invalid payload size"}, status=413)
    raw = self.rfile.read(length)
    runtime = self.server.runtime
    store = runtime._store()
    token = store.get("wechat:api_key") or ""
    aes_key = store.get("wechat:aes_key_b64") or ""
    app_id = store.get("wechat:app_id") or ""
    if not (token and aes_key and app_id):
      return self._json({"error": "wechat not configured"}, status=503)
    query = parse_qs(urlparse(self.path).query)
    signature = query.get("msg_signature", query.get("signature", [""]))[0]
    timestamp = query.get("timestamp", [""])[0]
    nonce = query.get("nonce", [""])[0]
    try:
      encrypted = ET.fromstring(raw).findtext("Encrypt") or ""
    except ET.ParseError:
      return self._json({"error": "invalid XML body"}, status=400)
    expected = hashlib.sha1("".join(sorted([token, timestamp, nonce, encrypted])).encode()).hexdigest()
    if not encrypted or not hmac.compare_digest(signature, expected):
      return self._json({"error": "invalid WeChat webhook signature"}, status=403)
    gateway = get_gateway()
    if gateway is None:
      return self._json({"error": "gateway not ready"}, status=503)
    from vigil.gateway.adapters.wechat import WeChatAdapter
    adapter = gateway.adapters.get("wechat")
    if adapter is None:
      adapter = WeChatAdapter(token=token, aes_key_b64=aes_key, app_id=app_id)
      gateway.register_adapter(adapter)
    try:
      msg_id, parsed = adapter.parse_callback(raw, encrypted=True)
    except (ValueError, ET.ParseError):
      return self._json({"error": "invalid WeChat callback"}, status=400)
    if not isinstance(msg_id, str) or not msg_id or adapter.duplicate(msg_id) or not self._begin_webhook_event("wechat", msg_id):
      return self._json({"status": "duplicate"})
    if parsed.get("MsgType") == "text":
      from_user = parsed.get("FromUserName", "")
      content = parsed.get("Content", "")
      if not isinstance(from_user, str) or not isinstance(content, str) or not from_user or not content:
        self._abandon_webhook_event("wechat", msg_id)
        return self._json({"error": "invalid WeChat text message"}, status=400)
      allowed = getattr(runtime, "_wechat_allowed", None)
      if allowed is not None and from_user not in allowed:
        if not self._complete_webhook_event("wechat", msg_id):
          raise RuntimeError("could not persist ignored WeChat webhook receipt")
        return self._json({"status": "ignored"})
      try:
        await gateway.receive("wechat", {"context_key": f"wechat:official:{from_user}", "text": content, "from_user": from_user, "msg_id": msg_id, "dedup_key": f"wechat:{msg_id}"})
      except Exception:
        self._abandon_webhook_event("wechat", msg_id)
        raise
      adapter.mark_handled(msg_id, "received")
    if not self._complete_webhook_event("wechat", msg_id):
      raise RuntimeError("could not persist WeChat webhook receipt")
    self.send_response(HTTPStatus.OK)
    self._security_headers()
    self.send_header("Content-Type", "application/xml")
    self.end_headers()
    self.wfile.write(b"success")
def serve(
  runtime: WebRuntime,
  *,
  host: str = "127.0.0.1",
  port: int = 8787,
  lang: str | None = None,
  on_ready: Callable[[str], None] | None = None,
) -> None:
  """Run the dashboard server until interrupted."""
  if lang is not None:
    runtime.set_lang(lang)
  token = secrets.token_urlsafe(32)
  server = DashboardServer((host, port), runtime, auth_token=token)
  url = f"http://{host}:{server.server_address[1]}/?token={token}"
  capability_path = runtime.cfg.demesne_root / "hearth" / "dashboard-capability.url"
  capability_path.parent.mkdir(parents=True, exist_ok=True)
  descriptor = os.open(capability_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
  with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
    handle.write(url + "\n")
  capability_path.chmod(0o600)
  if on_ready is not None:
    on_ready(url)
  log.info(
    "dashboard online at http://%s:%d (capability withheld from logs; owner-only URL file: %s)",
    host,
    server.server_address[1],
    capability_path,
  )
  try:
    server.serve_forever(poll_interval=0.5)
  except KeyboardInterrupt:
    pass
  finally:
    server.server_close()


def serve_in_background(
  runtime: WebRuntime,
  *,
  host: str = "127.0.0.1",
  port: int = 8787,
) -> tuple[DashboardServer, str]:
  """Start the server on a daemon thread; returns (server, url)."""
  server = DashboardServer((host, port), runtime)
  thread = threading.Thread(
    target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
  )
  thread.start()
  url = f"http://{host}:{server.server_address[1]}/?token={server.auth_token}"
  return server, url


def serve_webhooks(
  runtime: WebRuntime,
  *,
  host: str = "127.0.0.1",
  port: int = 8788,
) -> None:
  """Run an isolated WhatsApp/WeChat/Discord receiver without dashboard routes.

  This listener deliberately terminates only plain HTTP. Production exposure
  must be through a TLS-terminating reverse proxy, while the dashboard remains
  bound to localhost on its separate port.
  """
  server = DashboardServer((host, port), runtime, webhook_only=True)
  log.info("isolated webhook receiver listening on %s:%d", host, server.server_address[1])
  try:
    server.serve_forever(poll_interval=0.5)
  except KeyboardInterrupt:
    pass
  finally:
    server.server_close()
