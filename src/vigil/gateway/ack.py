"""Pre-task acknowledgment responder (Section 5.6.1).

Called from Sensorium.on_user_event. Decides whether to send a brief
acknowledgment, a typing indicator, or stay silent. Decision is delegated
to VIGIL's cortex LLM with a minimal prompt so VIGIL speaks in its own voice.

Unless a ``ResponseCoordinator`` is bound, the ack is a *reactive* reply and
is delivered straight away. With a coordinator, the ack is only generated and
sent if the real answer doesn't land within the timeout — so one prompt yields
one response, and no ack model call is wasted on fast answers.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from vigil.common.log import get_logger
from vigil.common.schema import SensorEvent
from vigil.gateway.adapters import Adapter, OutboundPayload

log = get_logger("gateway.ack")

USER_CHANNELS = frozenset({"cli", "cui", "web", "telegram", "discord", "whatsapp", "wechat"})

AckProvider = Callable[[], Awaitable[str]]


@dataclass
class AckConfig:
    """Per-channel acknowledgment settings."""

    enabled: dict[str, bool] = field(
        default_factory=lambda: {
            "telegram": True,
            "discord": True,
            "whatsapp": True,
            "wechat": True,
            "web": True,
            "cui": True,
            "cli": True,
        }
    )
    model_override: str | None = None

    def should_ack(self, channel: str) -> bool:
        return self.enabled.get(channel, False)


async def _ack_prompt(llm: Callable[[str, str], Awaitable[str]], event: SensorEvent, vitals: dict[str, Any]) -> str:
    """Ask the LLM for a brief ack. Returns: ack text, 'typing_only', or empty string."""
    text_preview = str(event.payload.get("text", ""))[:80]
    mood = vitals.get("mood", "neutral")
    arousal = vitals.get("arousal", 0.5)
    fatigue = vitals.get("fatigue", 0.1)
    salience = event.salience

    prompt = (
        "You are VIGIL. A user message just arrived. Decide your immediate reaction.\n"
        f"Channel: {event.channel}\n"
        f"Salience: {salience:.2f}\n"
        f"Preview: {text_preview}\n"
        f"Mood: {mood}\n"
        f"Arousal: {arousal:.2f}\n"
        f"Fatigue: {fatigue:.2f}\n\n"
        "Reply with ONE LINE:\n"
        "- A short human acknowledgment the user sees now (e.g., 'On it.', 'Hm?', 'Reading…')\n"
        "- The literal word 'typing_only' to show a typing indicator only\n"
        "- Empty string to stay silent\n\n"
        "Reason in one clause."
    )
    try:
        resp = await llm(prompt, "ack")
        resp = resp.strip()
        if resp in ("typing_only", ""):
            return resp
        return resp.splitlines()[0][:200]
    except Exception as exc:
        log.debug("ack prompt failed: %s", exc)
        return ""


async def _deliver_ack(
    adapter: Adapter,
    context_key: str,
    ack: str,
    *,
    reply_to_message_id: str = "",
) -> None:
    """Send the ack through the adapter. A reactive reply, so no restraint step."""
    if ack == "typing_only":
        if hasattr(adapter, "send_typing"):
            try:
                await adapter.send_typing(context_key)
            except Exception as exc:
                log.debug("send_typing failed on %s: %s", adapter.channel, exc)
        return
    if not ack:
        return
    try:
        options = {"reply_to_message_id": reply_to_message_id} if reply_to_message_id else {}
        await adapter.send(OutboundPayload(text=ack, context_key=context_key, options=options))
    except Exception as exc:
        log.debug("ack delivery failed on %s: %s", adapter.channel, exc)


def build_ack_responder(
    *,
    llm: Callable[[str, str], Awaitable[str]],
    vitals_provider: Callable[[], dict[str, Any]],
    adapters: dict[str, Adapter],
    config: AckConfig | None = None,
    coordinator: ResponseCoordinator | None = None,
) -> Callable[[SensorEvent], Awaitable[None]]:
    """Return a callback suitable for Sensorium.on_user_event.

    With a ``coordinator``, the ack is offered to it instead of being sent
    immediately. The coordinator holds the ack as a provisional reply and only
    generates and delivers it if the real answer doesn't arrive in time, so a
    single prompt produces a single response.
    """
    config = config or AckConfig()

    async def responder(event: SensorEvent) -> None:
        if event.source not in USER_CHANNELS:
            return
        if not config.should_ack(event.channel):
            return
        adapter = adapters.get(event.channel)
        if adapter is None:
            return

        if coordinator is not None:
            async def generate_ack() -> str:
                return await _ack_prompt(llm, event, vitals_provider())

            try:
                await coordinator.offer(
                    context_key=event.context_key,
                    reply_key=event.event_id,
                    reply_to_message_id=str(event.payload.get("message_id") or "").strip(),
                    adapter=adapter,
                    generate_ack=generate_ack,
                )
                return
            except Exception as exc:  # noqa: BLE001 - ack must never break the loop
                log.debug("coordinator offer failed; sending ack directly: %s", exc)

        ack = await _ack_prompt(llm, event, vitals_provider())
        await _deliver_ack(
            adapter,
            event.context_key,
            ack,
            reply_to_message_id=str(event.payload.get("message_id") or "").strip(),
        )

    return responder


@dataclass
class _AckSlot:
    """A provisional ack waiting for the real answer to win the race."""

    key: str
    context_key: str
    reply_to_message_id: str
    adapter: Adapter
    generate_ack: AckProvider
    timer: asyncio.Task | None = None


class ResponseCoordinator:
    """Synchronize ack and answer so one prompt produces one response.

    The ack event and the core loop's answer travel down separate async
    paths; the coordinator is the merge point. An ack is offered as a
    *provisional* reply and only generated + delivered if no real answer
    lands within ``timeout`` seconds. When an answer arrives first, the
    pending ack is retired so the user never sees two messages for one prompt
    — and the ack's model call is never even made.
    """

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout
        self._slots: dict[str, _AckSlot] = {}
        self._answered: OrderedDict[str, None] = OrderedDict()
        self._max_answered = 1024

    async def offer(
        self,
        *,
        context_key: str,
        adapter: Adapter,
        generate_ack: AckProvider,
        reply_key: str | None = None,
        reply_to_message_id: str = "",
    ) -> None:
        """Register a provisional ack; generation + delivery defer to the timeout.

        ``reply_key`` is the unique inbound event identity.  Falling back to the
        conversation key preserves compatibility with callers that do not carry
        an event ID, while preventing same-thread messages from replacing each
        other's acknowledgements.
        """
        key = str(reply_key or context_key)
        if key in self._answered:
            # An answer already went out for this individual event — stay silent.
            self._forget(key)
            return
        previous = self._slots.get(key)
        if previous is not None and previous.timer is not None:
            previous.timer.cancel()
        slot = _AckSlot(
            key=key,
            context_key=context_key,
            reply_to_message_id=str(reply_to_message_id or "").strip(),
            adapter=adapter,
            generate_ack=generate_ack,
        )
        self._slots[key] = slot
        slot.timer = asyncio.create_task(self._deliver(slot))

    def announce(self, context_key: str) -> bool:
        """Retire any pending ack for an event key (an answer is coming).

        Returns True when a provisional ack was retired.
        """
        slot = self._slots.pop(context_key, None)
        retired = slot is not None
        if slot is not None and slot.timer is not None:
            slot.timer.cancel()
        if slot is None:
            # Compatibility for callers that only know the conversation key.
            # Modern reply paths pass the event key above and therefore retire
            # exactly one acknowledgement; this branch intentionally preserves
            # the former all-pending-in-thread behavior.
            for key, candidate in list(self._slots.items()):
                if candidate.context_key != context_key:
                    continue
                self._slots.pop(key, None)
                if candidate.timer is not None:
                    candidate.timer.cancel()
                retired = True
        self._answered[context_key] = None
        while len(self._answered) > self._max_answered:
            self._answered.popitem(last=False)
        return retired

    def pending(self, context_key: str) -> bool:
        """Return whether an event key or conversation key has a pending ack.

        Event keys are authoritative for delivery.  The conversation-key lookup
        remains useful for existing health checks and callers that do not expose
        the event identity.
        """
        return context_key in self._slots or any(
            slot.context_key == context_key for slot in self._slots.values()
        )

    def _forget(self, context_key: str) -> None:
        self._answered.pop(context_key, None)
        self._slots.pop(context_key, None)

    async def _deliver(self, slot: _AckSlot) -> None:
        try:
            await asyncio.sleep(self.timeout)
        except asyncio.CancelledError:
            return
        if self._slots.pop(slot.key, None) is not slot:
            return
        try:
            ack = await slot.generate_ack()
        except Exception as exc:  # noqa: BLE001 - ack must never crash the loop
            log.debug("deferred ack generation failed on %s: %s", slot.adapter.channel, exc)
            return
        try:
            await _deliver_ack(
                slot.adapter,
                slot.context_key,
                ack,
                reply_to_message_id=slot.reply_to_message_id,
            )
        except Exception as exc:  # noqa: BLE001 - ack delivery must never crash the loop
            log.debug("deferred ack delivery failed on %s: %s", slot.adapter.channel, exc)
