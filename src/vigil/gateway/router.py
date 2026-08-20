"""Delivery router and notification-safe chunking (Section 19)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vigil.common.log import get_logger
from vigil.common.metrics import gateway_chunk_groups_total
from vigil.common.naming import new_id

log = get_logger("router")

STRATEGIES = ("single", "edit_until_limit", "reply_chain_silent", "thread", "document")

# Reasonable channel limits (characters; Telegram 4096 is the hard cap).
CHANNEL_LIMITS: dict[str, int] = {
    "telegram": 4000,
    "discord": 2000,
    "whatsapp": 4096,
    "wechat": 2048,
    "cli": 60000,
    "cui": 60000,
}

CHANNEL_SUPPORT: dict[str, set[str]] = {
    "telegram": {"single", "edit_until_limit", "reply_chain_silent", "document"},
    "discord": {"single", "thread", "reply_chain_silent", "document"},
    "whatsapp": {"single", "document"},
    "wechat": {"single", "reply_chain_silent"},
    "cli": {"single", "document"},
    "cui": {"single", "document"},
}

SILENT_CAPABLE = {"telegram", "discord", "wechat"}


@dataclass
class ChunkGroup:
    group_id: str
    strategy: str
    parts: list[str] = field(default_factory=list)
    sent: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "strategy": self.strategy,
            "parts": len(self.parts),
            "sent": self.sent,
        }


def chunk_text(text: str, limit: int, prefer_breaks: bool = True) -> list[str]:
    """Split long text into notification-safe chunks.

    When prefer_breaks is set, chunks are split at paragraph/newline
    boundaries first, then by words, then hard-split."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    if not prefer_breaks:
        return [text[i : i + limit] for i in range(0, len(text), limit)]
    first_pass = _split_with_breaks(text, limit)
    out: list[str] = []
    for piece in first_pass:
        if len(piece) <= limit:
            out.append(piece)
        else:
            out.extend([piece[i : i + limit] for i in range(0, len(piece), limit)])
    return out


def _split_with_breaks(text: str, limit: int) -> list[str]:
    parts: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        if len(paragraph) <= limit:
            parts.append(paragraph)
        else:
            # break on sentence/line boundaries
            cursor = 0
            while cursor < len(paragraph):
                if len(paragraph) - cursor <= limit:
                    parts.append(paragraph[cursor:])
                    break
                cut = paragraph.rfind("\n", cursor, cursor + limit)
                if cut <= cursor:
                    cut = paragraph.rfind(". ", cursor, cursor + limit)
                if cut <= cursor:
                    cut = cursor + limit
                else:
                    cut += 1
                parts.append(paragraph[cursor:cut])
                cursor = cut
    return parts


def select_strategy(channel: str, text: str) -> str:
    """Strategy per channel capability and message size (Section 19)."""
    limit = CHANNEL_LIMITS.get(channel, 4000)
    chunks = chunk_text(text, limit)
    if len(chunks) <= 1:
        return "single"
    channel_support = CHANNEL_SUPPORT.get(channel, {"single"})
    if channel == "telegram" and len(chunks) <= 3:
        return "reply_chain_silent"
    if "thread" in channel_support and len(chunks) >= 4:
        return "thread"
    if "document" in channel_support:
        return "document"
    if "reply_chain_silent" in channel_support:
        return "reply_chain_silent"
    return "single"


class DeliveryRouter:
    """Selects strategies, tracks chunk groups, and prevents alert spam."""

    def __init__(self) -> None:
        self._groups: dict[str, ChunkGroup] = {}
        self._edited: dict[str, str] = {}

    def plan(self, channel: str, text: str, *, force: str | None = None) -> dict[str, Any]:
        strategy = force if force and force in STRATEGIES else select_strategy(channel, text)
        limit = CHANNEL_LIMITS.get(channel, 4000)
        chunks = chunk_text(text, limit)
        group_id = new_id("chunk")
        gateway_chunk_groups_total.inc()
        group = ChunkGroup(group_id=group_id, strategy=strategy, parts=chunks)
        self._groups[group_id] = group
        return {
            "group_id": group_id,
            "strategy": strategy,
            "chunk_count": len(chunks),
            "chunks": chunks,
            "silent": strategy == "reply_chain_silent" and channel in SILENT_CAPABLE,
        }

    def mark_sent(self, group_id: str) -> None:
        group = self._groups.get(group_id)
        if group:
            group.sent = len(group.parts)

    def edit_target(self, group_id: str) -> str | None:
        return self._edited.get(group_id)
