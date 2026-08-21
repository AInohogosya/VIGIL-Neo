"""WhatsApp adapter — Business Cloud API with the 24-hour window discipline.

Out-of-window messages REQUIRE an approved template (Section 17). Message text
outside the window raises TemplateRequiredError and nothing is sent.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from vigil.common.demesne import atomic_write_text
from vigil.common.errors import TemplateRequiredError
from vigil.common.log import get_logger
from vigil.gateway.adapters import Adapter, OutboundPayload

log = get_logger("gateway.whatsapp")

GRAPH = "https://graph.facebook.com/v21.0"
WINDOW_SECONDS = 24 * 3600


class WhatsAppAdapter(Adapter):
    channel = "whatsapp"

    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        client: httpx.AsyncClient | None = None,
        window_path: Path | str | None = None,
    ) -> None:
        super().__init__(client)
        self.token = access_token
        self.phone_id = phone_number_id
        self._client = client or httpx.AsyncClient(base_url=GRAPH, timeout=30.0)
        self._window_path = Path(window_path) if window_path else None
        self._window_until: dict[str, float] = self._load_windows()

    def _load_windows(self) -> dict[str, float]:
        if self._window_path is None or not self._window_path.exists():
            return {}
        try:
            data = json.loads(self._window_path.read_text(encoding="utf-8"))
            return {str(key): float(value) for key, value in data.items() if float(value) > time.time()}
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            log.warning("invalid WhatsApp window state; resetting")
            return {}

    def _persist_windows(self) -> None:
        if self._window_path is not None:
            atomic_write_text(self._window_path, json.dumps(self._window_until, sort_keys=True))

    def _conversation_open(self, external_id: str) -> bool:
        return self._window_until.get(external_id, 0.0) > time.time()

    def remember_inbound(self, external_id: str) -> None:
        """An inbound user message opens (or extends) the 24h window."""
        self._window_until[external_id] = time.time() + WINDOW_SECONDS
        self._persist_windows()

    def _require_template(self, external_id: str) -> None:
        raise TemplateRequiredError(
            f"whatsapp:{external_id} is outside the 24h session window; media_policy "
            "requires a template message"
        )

    async def send(self, payload: OutboundPayload) -> dict[str, Any]:
        external = self._receiver_id(payload.context_key)
        wa_id = external["wa_id"]
        if not payload.options.get("template") and not self._conversation_open(wa_id):
            self._require_template(wa_id)
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": wa_id,
        }
        if payload.options.get("template"):
            body["type"] = "template"
            body["template"] = payload.options["template"]
        else:
            body["type"] = "text"
            body["text"] = {"body": payload.text}
            reply_to_message_id = str(payload.options.get("reply_to_message_id") or "").strip()
            if reply_to_message_id:
                body["context"] = {"message_id": reply_to_message_id}
        resp = await self._client.post(f"/{self.phone_id}/messages", json=body, headers={"Authorization": f"Bearer {self.token}"})
        resp.raise_for_status()
        data = resp.json()
        return {"wa_message_id": str(data.get("messages", [{}])[0].get("id", ""))}

    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if group and group.get("reply_to_message_id"):
            options["reply_to_message_id"] = group["reply_to_message_id"]
        return await self.send(OutboundPayload(text=chunk, context_key=context_key, options=options))

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        resp = await self._client.get(f"/{self.phone_id}/contacts/{external_id}")
        resp.raise_for_status()
        return resp.json()

    def _receiver_id(self, context_key: str) -> dict[str, str]:
        # whatsapp:dm:<number> — the identifier is the wa_id.
        return {"wa_id": context_key.split(":")[2]}

    def capabilities(self) -> dict[str, Any]:
        return {"channel": self.channel, "templates": True, "24h_window": True}

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        return {}
