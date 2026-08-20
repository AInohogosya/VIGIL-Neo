"""Mandatory context key grammar (Section 16)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vigil.common.errors import ContextKeyError

CHANNELS = ("cli", "cui", "web", "telegram", "discord", "whatsapp", "wechat")

SCOPES: dict[str, frozenset[str]] = {
    "cli": frozenset({"local"}),
    "cui": frozenset({"local"}),
    "web": frozenset({"local"}),
    "telegram": frozenset({"user", "group", "channel"}),
    "discord": frozenset({"guild", "user"}),
    "whatsapp": frozenset({"dm", "group"}),
    "wechat": frozenset({"official", "wecom", "group"}),
}

_IDENT = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_INT = re.compile(r"^\d{1,32}$")


@dataclass(frozen=True, slots=True)
class ContextKey:
    """Parsed context key. Immutable; equality is structural."""

    channel: str
    scope: str
    identifier: str
    topic: str | None = None
    thread: str | None = None
    sub_channel: str | None = None

    def __str__(self) -> str:
        parts = [self.channel, self.scope, self.identifier]
        if self.sub_channel is not None:
            parts.extend(["channel", self.sub_channel])
        if self.topic is not None:
            parts.extend(["topic", self.topic])
        if self.thread is not None:
            parts.extend(["thread", self.thread])
        return ":".join(parts)

    @property
    def group_mask(self) -> str:
        """Contexts bleed into one another only when the whole mask matches."""
        mask = [self.channel, self.scope, self.identifier]
        for tag, val in (
            ("channel", self.sub_channel),
            ("topic", self.topic),
            ("thread", self.thread),
        ):
            if val is not None:
                mask.append(f"{tag}:{val}")
        return ":".join(mask)

    @property
    def is_group(self) -> bool:
        return self.scope in ("group", "guild", "channel", "official", "wecom")


def parse(value: str) -> ContextKey:
    """Parse and strictly validate a context key string."""
    if not isinstance(value, str) or ":" not in value:
        raise ContextKeyError(f"malformed context key {value!r}")
    bits = value.split(":")
    channel = bits[0]
    if channel not in CHANNELS:
        raise ContextKeyError(f"unknown channel {channel!r}")
    if len(bits) < 3 or bits[1] not in SCOPES[channel]:
        raise ContextKeyError(f"{channel!r} requires a valid scope, got {bits[1]!r}")
    ctx = ContextKey(channel=channel, scope=bits[1], identifier=bits[2])
    if not _IDENT.match(ctx.identifier):
        raise ContextKeyError(f"invalid identifier {ctx.identifier!r}")
    i = 3
    while i < len(bits):
        tag = bits[i]
        if tag not in ("topic", "thread", "channel") or i + 1 >= len(bits):
            raise ContextKeyError(f"unexpected segment {bits[i:]!r} in {value!r}")
        val = bits[i + 1]
        if not _INT.match(val):
            raise ContextKeyError(f"tag {tag!r} value {val!r} must be numeric")
        if tag == "topic":
            if ctx is not None and ctx.topic is not None:
                raise ContextKeyError(f"duplicate topic tag in {value!r}")
            ctx = ContextKey(
                ctx.channel,
                ctx.scope,
                ctx.identifier,
                topic=val,
                thread=ctx.thread,
                sub_channel=ctx.sub_channel,
            )
        elif tag == "thread":
            if ctx is not None and ctx.thread is not None:
                raise ContextKeyError(f"duplicate thread tag in {value!r}")
            ctx = ContextKey(
                ctx.channel,
                ctx.scope,
                ctx.identifier,
                topic=ctx.topic,
                thread=val,
                sub_channel=ctx.sub_channel,
            )
        else:
            if ctx is not None and ctx.sub_channel is not None:
                raise ContextKeyError(f"duplicate channel tag in {value!r}")
            ctx = ContextKey(
                ctx.channel,
                ctx.scope,
                ctx.identifier,
                topic=ctx.topic,
                thread=ctx.thread,
                sub_channel=val,
            )
        i += 2
    return ctx


def build(
    channel: str,
    scope: str,
    identifier: str,
    *,
    topic: str | None = None,
    thread: str | None = None,
) -> ContextKey:
    ctx = ContextKey(channel, scope, identifier, topic, thread)
    if parse(str(ctx)) != ctx:
        raise ContextKeyError(f"context key {ctx!r} does not round-trip")
    return ctx


__all__ = ["ContextKey", "parse", "build", "CHANNELS", "SCOPES"]
