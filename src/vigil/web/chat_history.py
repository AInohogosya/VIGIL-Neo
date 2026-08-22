from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vigil.common.demesne import AppendOnlyGuard

WEB_CHAT_HISTORY = "hearth/loom/web_chat.jsonl"
WEB_CHAT_HISTORY_LIMIT = 400


class WebChatHistory:
    """Append-only local transcript for the dashboard's web chat channel."""

    def __init__(self, demesne_root: Path) -> None:
        self._path = Path(demesne_root) / WEB_CHAT_HISTORY
        self._guard = AppendOnlyGuard(Path(demesne_root))
        self._lock = threading.RLock()
        self._messages = self._load()
        self._message_ids = {
            message["message_id"]
            for message in self._messages
            if isinstance(message.get("message_id"), str) and message["message_id"]
        }

    def append(
        self,
        *,
        kind: str,
        text: str,
        at: str | None = None,
        message_id: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> bool:
        if kind not in {"user", "vigil"}:
            raise ValueError(f"invalid web chat message kind: {kind}")
        if at is None:
            at = datetime.now(UTC).isoformat()
        elif not isinstance(at, str):
            raise ValueError("invalid web chat message timestamp")
        else:
            try:
                parsed_at = datetime.fromisoformat(at.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("invalid web chat message timestamp") from exc
            if parsed_at.tzinfo is None:
                raise ValueError("web chat message timestamp must include a timezone")

        normalized_message_id = str(message_id or "").strip()
        message: dict[str, Any] = {"kind": kind, "text": str(text), "at": at}
        if normalized_message_id:
            message["message_id"] = normalized_message_id
        attachment_meta = _clean_attachments(attachments)
        if attachment_meta:
            message["attachments"] = attachment_meta
        with self._lock:
            if normalized_message_id and normalized_message_id in self._message_ids:
                return False
            self._guard.append(
                self._path,
                json.dumps(message, ensure_ascii=False, sort_keys=True),
            )
            self._messages.append(message)
            self._messages = self._messages[-WEB_CHAT_HISTORY_LIMIT:]
            # The duplicate index must have the same bounded lifetime as the
            # in-memory transcript; otherwise a long-running dashboard leaks IDs.
            self._message_ids = {
                item["message_id"] for item in self._messages
                if isinstance(item.get("message_id"), str) and item["message_id"]
            }
            return True

    def messages(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._messages)

    def has_message(self, message_id: str) -> bool:
        """Whether this client-supplied id was already recorded (retry guard)."""
        with self._lock:
            return bool(message_id) and message_id in self._message_ids

    def _load(self) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        messages: list[dict[str, Any]] = []
        with self._path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                kind = record.get("kind")
                text = record.get("text")
                at = record.get("at", "")
                if (
                    kind in {"user", "vigil"}
                    and isinstance(text, str)
                    and isinstance(at, str)
                ):
                    message = {"kind": kind, "text": text, "at": at}
                    message_id = record.get("message_id")
                    if isinstance(message_id, str) and message_id:
                        message["message_id"] = message_id
                    attachment_meta = _clean_attachments(record.get("attachments"))
                    if attachment_meta:
                        message["attachments"] = attachment_meta
                    messages.append(message)
        return messages[-WEB_CHAT_HISTORY_LIMIT:]


def _clean_attachments(raw: Any) -> list[dict[str, Any]]:
    """Keep only lightweight image metadata in the transcript.

    Raw bytes never belong in the append-only JSONL; entries reference
    stored files by id instead.
    """
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in raw[:8]:
        if not isinstance(item, dict):
            continue
        attachment_id = item.get("attachment_id")
        media_type = str(item.get("media_type") or "")
        if not isinstance(attachment_id, str) or not attachment_id.strip():
            continue
        entry: dict[str, Any] = {
            "attachment_id": attachment_id.strip()[:128],
            "media_type": media_type,
        }
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            entry["name"] = name.strip()[:128]
        cleaned.append(entry)
    return cleaned
