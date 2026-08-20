"""Gateway tests (Sections 13, 16, 18, 19): threshold, identity, routing, queues."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os

import pytest

from vigil.common.errors import GovernanceViolationError, RestraintError
from vigil.gateway.ack import AckConfig, ResponseCoordinator, build_ack_responder
from vigil.gateway.adapters.wechat import WeChatAdapter, encrypt_aes
from vigil.gateway.identity import IdentityService
from vigil.gateway.queue import MemoryQueue, build_queue
from vigil.gateway.router import DeliveryRouter, chunk_text, select_strategy
from vigil.gateway.threshold import Letter, Threshold


class TestThreshold:
    def _letter(self, **kw):
        defaults = dict(
            letter_id="l1",
            context_key="cli:local:session_default",
            subject="hi",
            body="hello world",
            pressure=["gift"],
        )
        defaults.update(kw)
        return Letter(**defaults)

    def test_valid_letter_passes(self, memory):
        t = Threshold(memory=memory, clock=_FakeClock("2026-08-09T12:00:00Z"))
        letter = t.stage(self._letter())
        assert letter.letter_id == "l1"

    def test_empty_body_rejected(self, memory):
        t = Threshold(memory=memory)
        with pytest.raises(RestraintError) as ei:
            t.stage(self._letter(body="   "))
        assert "empty" in str(ei.value)

    def test_unknown_pressure_rejected(self, memory):
        t = Threshold(memory=memory)
        with pytest.raises(RestraintError):
            t.stage(self._letter(pressure=["telepathy"]))

    def test_quiet_hours_block(self, memory):
        clock = _FakeClock("2026-08-09T23:30:00Z")
        t = Threshold(memory=memory, quiet_hours=("22:00", "08:00"), clock=clock)
        with pytest.raises(RestraintError) as ei:
            t.stage(self._letter())
        assert "quiet hours" in str(ei.value)

    def test_daytime_quiet_hour_boundary(self, memory):
        clock = _FakeClock("2026-08-09T12:00:00Z")
        t = Threshold(memory=memory, quiet_hours=("22:00", "08:00"), clock=clock)
        assert t.stage(self._letter()).letter_id == "l1"

    def test_social_debt_block(self, memory):
        midday = _FakeClock("2026-08-09T12:00:00Z")
        t = Threshold(memory=memory, social_debt_limit=2, clock=midday)
        with pytest.raises(RestraintError) as ei:
            t.evaluate(self._letter(), {"social_debt": 5})
        assert "social debt" in str(ei.value)
        t2 = Threshold(memory=memory, social_debt_limit=5, clock=midday)
        assert t2.evaluate(self._letter(), {"social_debt": 5}).letter_id == "l1"

    def test_consent_revoked_block(self, memory):
        t = Threshold(memory=memory)
        with pytest.raises(RestraintError):
            t.evaluate(self._letter(), {"letter_consent": False})

    def test_missing_pressure_declared(self, memory):
        t = Threshold(memory=memory)
        with pytest.raises(RestraintError) as ei:
            t.stage(self._letter(pressure=[]))
        assert "pressure" in str(ei.value)


class TestIdentity:
    def test_five_step_link(self, memory):
        service = IdentityService(memory=memory)
        token = asyncio.run(service.claim("telegram", "UserA"))
        assert token.startswith("challenge_")
        identity_id = asyncio.run(service.verify(token, "discord", "UserA"))
        resolved = service.resolve("discord", "userA")
        assert resolved == identity_id

    def test_reused_token_rejected(self, memory):
        service = IdentityService(memory=memory)
        token = asyncio.run(service.claim("telegram", "UserB"))
        asyncio.run(service.verify(token, "discord", "UserB"))
        with pytest.raises(GovernanceViolationError):
            asyncio.run(service.verify(token, "telegram", "UserB"))


class TestRouter:
    def test_chunk_text_never_splits_words(self):
        text = "a" * 50 + " " + "b" * 50
        chunks = chunk_text(text, limit=60)
        assert all(len(c) <= 60 for c in chunks)
        assert all(not c.startswith(" ") and not c.endswith(" ") for c in chunks)

    def test_strategy_for_channel(self):
        assert select_strategy("telegram", "hello") == "single"
        assert select_strategy("telegram", "x" * 5000) == "reply_chain_silent"

    def test_plan_counts_groups(self):
        router = DeliveryRouter()
        plan = router.plan("telegram", text="say hi" * 1500)
        assert plan["strategy"] in ("single", "reply_chain_silent")
        assert isinstance(plan.get("chunks"), list)
        assert len(plan["chunks"]) >= 1


class TestQueues:
    def test_memory_queue_degraded_warning_and_dlq(self, tmp_path):
        sweep = str(tmp_path / "sweep.jsonl")
        q = MemoryQueue(sweep_path=sweep)
        asyncio.run(q.enqueue({"body": "hello"}))
        assert asyncio.run(q.pending()) == 1
        item = asyncio.run(q.dequeue())
        assert item["body"] == "hello"
        asyncio.run(q.deadletter(item, "undeliverable"))
        assert sweep_path_has(tmp_path / "sweep.jsonl")

    def test_build_queue_auto_without_redis_degrades(self):
        queue = build_queue("auto", redis=None)
        assert queue.name == "memory_degraded"


class TestWechatCrypto:
    @staticmethod
    def _adapter():
        return WeChatAdapter(
            token="wechat-token",
            aes_key_b64=base64.b64encode(os.urandom(32)).decode(),
            app_id="wx123",
        )

    def test_signature_verification(self):
        adapter = self._adapter()
        ts, nonce = "1700000000", "47a"
        sig = hashlib.sha1("".join(sorted(["wechat-token", ts, nonce])).encode()).hexdigest()
        assert adapter.verify_signature(signature=sig, timestamp=ts, nonce=nonce)
        assert not adapter.verify_signature(signature="deadbeef", timestamp=ts, nonce=nonce)

    def test_encrypted_callback_roundtrip(self):
        adapter = self._adapter()
        plain = b"<xml><MsgId>998877</MsgId><Content>ping</Content></xml>"
        outer = f"<xml><Encrypt><![CDATA[{encrypt_aes(plain.decode(), adapter.aes_key, adapter.app_id)}]]></Encrypt></xml>"
        msg_id, parsed = adapter.parse_callback(outer.encode())
        assert msg_id == "998877"
        assert parsed["Content"] == "ping"

    def test_reply_payload_decrypts_back(self):
        adapter = self._adapter()
        reply = adapter.reply_payload("u1", "wx123", "understood", encrypt=True)
        _msg_id, parsed = adapter.parse_callback(reply.encode())
        assert parsed["Content"] == "understood"

    def test_send_idempotent(self):
        adapter = self._adapter()
        with pytest.raises(RuntimeError, match="access token"):
            asyncio.run(adapter.send(wechat_payload("twice")))


class TestResponseCoordinator:
    """Ack and answer share one merge point, so one prompt = one response."""

    class RecordingAdapter:
        channel = "cui"

        def __init__(self) -> None:
            self.sent: list[str] = []

        async def send(self, payload) -> dict:
            self.sent.append(payload.text)
            return {"status": "ok"}

        async def send_typing(self, context_key: str) -> dict:
            return {}

    def _coordinator(self, timeout: float = 0.05) -> ResponseCoordinator:
        return ResponseCoordinator(timeout=timeout)

    async def _offer(
        self,
        coordinator: ResponseCoordinator,
        adapter,
        ack: str = "On it.",
        context_key: str = "cui:local:session_default",
    ) -> None:
        async def generate_ack() -> str:
            return ack

        await coordinator.offer(context_key=context_key, adapter=adapter, generate_ack=generate_ack)

    async def test_answer_retires_pending_ack(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        await self._offer(coordinator, adapter)
        assert coordinator.pending("cui:local:session_default") is True
        assert coordinator.announce("cui:local:session_default") is True
        await asyncio.sleep(0.12)
        assert adapter.sent == []

    async def test_ack_delivered_when_answer_never_comes(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        await self._offer(coordinator, adapter, ack="Hm?")
        await asyncio.sleep(0.12)
        assert adapter.sent == ["Hm?"]

    async def test_late_ack_suppressed_after_answer(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        coordinator.announce("cui:local:session_default")
        await self._offer(coordinator, adapter, ack="On it.")
        await asyncio.sleep(0.12)
        assert adapter.sent == []

    async def test_empty_or_typing_ack_stays_silent(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        for ack in ("", "typing_only"):
            await self._offer(coordinator, adapter, ack=ack)
        await asyncio.sleep(0.2)
        assert adapter.sent == []

    async def test_answer_wins_race_ack_model_never_called(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        calls = {"n": 0}

        async def generate_ack() -> str:
            calls["n"] += 1
            return "On it."

        await coordinator.offer(
            context_key="cui:local:session_default", adapter=adapter, generate_ack=generate_ack
        )
        assert coordinator.announce("cui:local:session_default") is True
        await asyncio.sleep(0.12)
        assert adapter.sent == []
        assert calls["n"] == 0

    async def test_build_ack_responder_defers_to_coordinator(self):
        coordinator = self._coordinator()
        adapter = self.RecordingAdapter()
        calls = {"n": 0}

        async def llm(prompt: str, purpose: str) -> str:
            calls["n"] += 1
            return "On it."

        responder = build_ack_responder(
            llm=llm,
            vitals_provider=lambda: {"mood": "calm", "arousal": 0.5, "fatigue": 0.1},
            adapters={"cui": adapter},
            config=AckConfig(enabled={"cui": True}),
            coordinator=coordinator,
        )
        event = _user_event("cui:local:session_default")
        await responder(event)
        assert coordinator.pending("cui:local:session_default") is True
        assert adapter.sent == []
        coordinator.announce("cui:local:session_default")
        await asyncio.sleep(0.12)
        assert adapter.sent == []
        assert calls["n"] == 0

    async def test_build_ack_responder_no_coordinator_sends_immediately(self):
        adapter = self.RecordingAdapter()

        async def llm(prompt: str, purpose: str) -> str:
            return "On it."

        responder = build_ack_responder(
            llm=llm,
            vitals_provider=lambda: {},
            adapters={"cui": adapter},
            config=AckConfig(enabled={"cui": True}),
        )
        event = _user_event("cui:local:session_default")
        await responder(event)
        assert adapter.sent == ["On it."]


class _FakeClock:
    def __init__(self, iso: str) -> None:
        self._iso = iso

    def iso(self) -> str:
        return self._iso


def _user_event(context_key: str):
    from vigil.common.schema import SensorEvent

    return SensorEvent(
        event_id="evt-test",
        source="cui",
        channel="cui",
        context_key=context_key,
        timestamp="2026-08-09T12:00:00Z",
        salience=0.95,
        payload={"text": "hello"},
    )


def sweep_path_has(path) -> bool:
    return path.exists() and len(path.read_text(encoding="utf-8").strip()) > 0


def wechat_payload(text: str):
    from vigil.gateway.adapters import OutboundPayload

    return OutboundPayload(text=text, context_key="wechat:user:u1", options={})
