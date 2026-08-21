"""Event-level acknowledgement coordination regression tests."""

from __future__ import annotations

import asyncio

from vigil.gateway.ack import ResponseCoordinator
from vigil.gateway.adapters import OutboundPayload


class _RecordingAdapter:
    channel = "telegram"

    def __init__(self) -> None:
        self.payloads: list[OutboundPayload] = []

    async def send(self, payload: OutboundPayload) -> dict[str, str]:
        self.payloads.append(payload)
        return {"message_id": str(len(self.payloads))}


def test_same_context_acknowledgements_are_independent_per_event():
    async def scenario() -> list[OutboundPayload]:
        adapter = _RecordingAdapter()
        coordinator = ResponseCoordinator(timeout=0.001)

        async def first_ack() -> str:
            return "最初のメッセージを確認しました。"

        async def second_ack() -> str:
            return "二つ目のメッセージを確認しました。"

        await coordinator.offer(
            context_key="telegram:user:42",
            reply_key="evt-1",
            reply_to_message_id="101",
            adapter=adapter,
            generate_ack=first_ack,
        )
        await coordinator.offer(
            context_key="telegram:user:42",
            reply_key="evt-2",
            reply_to_message_id="102",
            adapter=adapter,
            generate_ack=second_ack,
        )
        await asyncio.sleep(0.02)
        return adapter.payloads

    payloads = asyncio.run(scenario())
    assert [payload.text for payload in payloads] == [
        "最初のメッセージを確認しました。",
        "二つ目のメッセージを確認しました。",
    ]
    assert [payload.options["reply_to_message_id"] for payload in payloads] == ["101", "102"]
