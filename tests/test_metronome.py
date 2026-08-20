"""Metronome (Section 6), vitals (Section 7), bazaar (Section 9) tests."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import asdict

import pytest

from vigil.core.bazaar import Bazaar, Focus
from vigil.core.metronome import Metronome, compute_interval
from vigil.core.vitals import DRIVES, Vitals


class TestMetronome:
    def test_interval_formula(self):
        assert compute_interval(2.0, 60.0, 1.0) == 2.0
        assert compute_interval(2.0, 60.0, 0.0) == 60.0
        assert compute_interval(2.0, 60.0, 0.5) == 31.0
        assert compute_interval(2.0, 60.0, 1.4) == 2.0
        assert compute_interval(2.0, 60.0, -1) == 60.0

    def test_metronome_beats_fast(self):
        async def go():
            metro = Metronome(interval_min=0.001, interval_max=0.005)
            count = 0

            async def handler(tick):
                nonlocal count
                count += 1

            task = asyncio.create_task(metro.run(handler, stop_when=lambda: count >= 6))
            with contextlib.suppress(asyncio.CancelledError):
                await task
            return count, metro.beats

        count, _ = asyncio.run(go())
        assert count >= 6

    def test_tick_carries_arousal_and_pending(self):
        async def go():
            metro = Metronome(interval_min=0.0, interval_max=0.0)
            seen = {}

            async def handler(tick):
                seen.update(asdict(tick))
                raise StopMetronome

            with contextlib.suppress(StopMetronome):
                await metro.run(
                    handler, arousal_provider=lambda: 1.0, pending_events_provider=lambda: 3
                )
            return seen

        class StopMetronome(Exception):
            pass

        seen = asyncio.run(go())
        assert seen["arousal"] == 1.0
        assert seen["pending_events_count"] == 3
        assert seen["tick_id"].startswith("tick_")


class TestVitals:
    def test_defaults_set(self):
        v = Vitals()
        assert set(DRIVES) <= set(v.drives)

    def test_drift_and_integrate(self):
        v = Vitals()
        before = dict(v.drives)
        v.drift(60)
        assert v.drives["curiosity"] <= before["curiosity"]

    def test_sleep_pressure_formula(self):
        v = Vitals()
        v.fatigue = 1.0
        v.drives["curiosity"] = 0.0
        p = v.compute_sleep_pressure(loom_size=2000, time_since_sleep=24 * 3600)
        assert p == pytest.approx(1.0, abs=0.01)
        v2 = Vitals()
        assert v2.compute_sleep_pressure(0, 0) == pytest.approx(v2.fatigue * 0.5, abs=0.02)

    def test_mood_ema_and_save_load(self, demesne):
        v = Vitals()
        v.drives["craft"] = 1.0
        v.drives["curiosity"] = 1.0
        v.update_mood_ema()
        assert v.mood == "weary"
        v.save(demesne)
        loaded = Vitals.load(demesne)
        assert loaded.drives["craft"] == pytest.approx(1.0)


class TestBazaar:
    def _focus(self, title, salience, urgency=0.5, cost=0.5, alignment=0.5):
        return Focus(
            focus_id=title.lower(),
            title=title,
            salience=salience,
            drive_alignment=alignment,
            urgency=urgency,
            cost=cost,
            source="test",
        )

    def test_bid_rises_with_salience(self):
        low = self._focus("low", 0.1)
        high = self._focus("high", 0.9)
        assert high.bid > low.bid

    def test_obsession_wins(self):
        b = Bazaar()
        obsession = self._focus("obs", 0.99, urgency=1.0)
        b.set_obsession(obsession)
        picked = b.select([self._focus("normal", 0.8)])
        assert picked.focus_id == "obs"

    def test_no_candidates_returns_none(self):
        b = Bazaar()
        assert b.select([]) is None

    def test_interrupt_queues_front(self):
        b = Bazaar()
        interrupt = self._focus("interrupt", 0.9, urgency=1.0)
        normal = self._focus("normal", 0.9, urgency=0.1)
        b.interrupt(interrupt)
        b.interrupt(normal)
        picked = b.select([])
        assert picked.focus_id == "interrupt"
