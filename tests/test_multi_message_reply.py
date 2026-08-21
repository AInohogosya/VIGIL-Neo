"""Regression coverage for independent responses to same-context messages."""

from __future__ import annotations

import asyncio
import json

from test_core import _core

from vigil.core.cortex import Cortex
from vigil.core.metronome import Tick


def _focus_payload(prompt: str) -> dict:
    focus_section = prompt.split("=== FOCUS ===", 1)[1].split("===", 1)[0]
    return json.loads(focus_section.strip())["payload"]


def test_same_context_messages_keep_individual_reply_targets_and_allow_selection(demesne):
    """VIGIL can intentionally answer one of two queued messages, not both."""

    async def scenario() -> list[dict[str, str]]:
        delivered: list[dict[str, str]] = []

        async def llm(prompt, _purpose):
            payload = _focus_payload(prompt)
            text = str(payload["text"])
            if text == "読まなくて大丈夫":
                acts = [
                    {
                        "type": "withhold_reply",
                        "reason": "The message is informational and needs no reply.",
                        "params": {},
                    }
                ]
            else:
                acts = [
                    {
                        "type": "speak",
                        "reason": "Answer the direct question.",
                        "params": {"text": "こちらにだけ返信します。"},
                    }
                ]
            return json.dumps({"thought": "t", "reasoning": "r", "acts": acts})

        async def speak_sink(params):
            delivered.append(
                {
                    "text": str(params["text"]),
                    "reply_to_message_id": str(params.get("reply_to_message_id", "")),
                    "reply_key": str(params.get("reply_key", "")),
                }
            )
            return "ok"

        core = _core(demesne, llm_cortex=Cortex(llm=llm))
        core.executor._speak_sink = speak_sink
        quiet = core.sensorium.normalize(
            source="telegram",
            channel="telegram",
            context_key="telegram:user:42",
            salience=0.95,
            payload={"text": "読まなくて大丈夫", "message_id": "1001"},
        )
        question = core.sensorium.normalize(
            source="telegram",
            channel="telegram",
            context_key="telegram:user:42",
            salience=0.95,
            payload={"text": "これは返信して", "message_id": "1002"},
        )
        core.sensorium.emit(quiet)
        core.sensorium.emit(question)

        await core.handle_tick(Tick("first", "2026-08-21T00:00:00Z", 0.5, 0.0, 0))
        assert core._thought_task is not None
        await core._thought_task
        await core.handle_tick(Tick("second", "2026-08-21T00:00:01Z", 0.5, 0.0, 0))
        assert core._thought_task is not None
        await core._thought_task
        return delivered

    delivered = asyncio.run(scenario())
    assert len(delivered) == 1
    assert delivered[0]["text"] == "こちらにだけ返信します。"
    assert delivered[0]["reply_to_message_id"] == "1002"
    assert delivered[0]["reply_key"]


def test_multiple_messages_in_one_context_receive_separate_ordered_replies(demesne):
    async def scenario() -> list[dict[str, str]]:
        delivered: list[dict[str, str]] = []

        async def llm(prompt, _purpose):
            payload = _focus_payload(prompt)
            return json.dumps(
                {
                    "thought": "t",
                    "reasoning": "r",
                    "acts": [
                        {
                            "type": "speak",
                            "reason": "Reply to this event only.",
                            "params": {"text": f"返信: {payload['text']}"},
                        }
                    ],
                }
            )

        async def speak_sink(params):
            delivered.append(
                {
                    "text": str(params["text"]),
                    "reply_to_message_id": str(params.get("reply_to_message_id", "")),
                }
            )
            return "ok"

        core = _core(demesne, llm_cortex=Cortex(llm=llm))
        core.executor._speak_sink = speak_sink
        for text, message_id in (("first", "501"), ("second", "502")):
            core.sensorium.emit(
                core.sensorium.normalize(
                    source="telegram",
                    channel="telegram",
                    context_key="telegram:user:42",
                    salience=0.95,
                    payload={"text": text, "message_id": message_id},
                )
            )

        for ordinal in ("first", "second"):
            await core.handle_tick(Tick(ordinal, "2026-08-21T00:00:00Z", 0.5, 0.0, 0))
            assert core._thought_task is not None
            await core._thought_task
        return delivered

    assert asyncio.run(scenario()) == [
        {"text": "返信: first", "reply_to_message_id": "501"},
        {"text": "返信: second", "reply_to_message_id": "502"},
    ]
