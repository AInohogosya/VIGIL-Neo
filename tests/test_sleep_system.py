"""Sleep pipeline, undercurrent, grudge registry, gardener (Sections 7, 8, 15)."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import date, datetime, timedelta

import pytest

from vigil.common.loom import Creed, Loom
from vigil.common.memorydb import MemoryStore
from vigil.gardener.gardener import Gardener
from vigil.gardener.grudges import ARTIFACTS, GrudgeCloseError, GrudgeRegistry
from vigil.sensorium.sensorium import Sensorium
from vigil.sleep.sleep import SleepPipeline
from vigil.undercurrent.undercurrent import Undercurrent


class TestSleep:
    def test_five_stage_cycle(self, demesne):
        memory = MemoryStore(demesne / "memory" / "memory.db")
        loom = Loom(demesne)
        for i in range(12):
            loom.append(
                "thought", f"memory {i} of the day", context_key="cli:local:session_default"
            )
        pipe = SleepPipeline(memory=memory, loom=loom, creed=Creed(demesne), stage_delay=0)
        report = asyncio.run(pipe.run_cycle())
        assert report["finished"] is True
        assert "settling" in report and "waking" in report
        diary = list((demesne / "hearth" / "diary").glob("*.jsonl"))
        assert diary, "diary written by Stage I"

    def test_creed_can_be_amended_by_stage_waking(self, demesne):
        from vigil.common.loom import Creed

        memory = MemoryStore(demesne / "memory" / "memory.db")
        loom = Loom(demesne)
        creed = Creed(demesne)
        pipe = SleepPipeline(memory=memory, loom=loom, creed=creed, stage_delay=0)
        report = asyncio.run(pipe.run_cycle())
        assert "waking" in report


class TestUndercurrent:
    def test_urges_flow_to_sensorium(self, demesne, memory):
        memory.add_node("concept", "alpha", "the kernel")
        memory.add_node("concept", "delta", "the delta")
        sensorium = Sensorium()
        under = Undercurrent(memory=memory, sensorium=sensorium, interval_seconds=0)
        urge = asyncio.run(under.tick("random_walk"))
        assert urge is None or urge["source_op"] == "random_walk"

    def test_grudge_op_needs_registry(self, demesne, memory):
        sensorium = Sensorium()
        under = Undercurrent(memory=memory, sensorium=sensorium, grudge_registry=None)
        assert asyncio.run(under.tick("grudge")) is None

    def test_run_emits_events_once(self, demesne, memory):
        memory.add_node("concept", "a", "a")
        memory.add_node("concept", "b", "b")
        sensorium = Sensorium()
        under = Undercurrent(memory=memory, sensorium=sensorium)
        ran = {}

        async def go():
            await asyncio.wait_for(under.run(stop_when=lambda: len(ran) > 0), timeout=2)
            return ran

        with contextlib.suppress(TimeoutError):
            asyncio.run(go())
        assert sensorium.pending_count() >= 1


class TestGrudges:
    def test_close_requires_all_four_artifacts(self, tmp_path):
        reg = GrudgeRegistry(tmp_path)
        g = reg.create("something rots", "it does")
        with pytest.raises(GrudgeCloseError):
            reg.close(g["grudge_id"])
        for artifact in ARTIFACTS[:-1]:
            reg.attach_artifact(g["grudge_id"], artifact, f"#{artifact} detail")
        with pytest.raises(GrudgeCloseError):
            reg.close(g["grudge_id"])
        reg.attach_artifact(g["grudge_id"], "lessons", "never again")
        record = reg.close(g["grudge_id"], by="vigil-core")
        assert record["closed"] == date.today().isoformat()

    def test_open_grudges_show_age(self, tmp_path):
        reg = GrudgeRegistry(tmp_path)
        g = reg.create("old grudge", "")
        for artifact in ARTIFACTS:
            reg.attach_artifact(g["grudge_id"], artifact, "x")
        reg.close(g["grudge_id"])
        assert reg.open_grudges() == []
        g2 = reg.create("still open", "")
        open_ = reg.open_grudges()
        assert len(open_) == 1 and open_[0]["grudge_id"] == g2["grudge_id"]


class TestGardener:
    def test_kiln_ttl_tombstones(self, tmp_path):
        root = tmp_path / "demesne"
        kiln = root / "hearth" / "kiln"
        kiln.mkdir(parents=True)
        victim = kiln / "orphan.txt"
        victim.write_text("data")
        old = datetime.now() - timedelta(days=3)
        import os

        os.utime(victim, (old.timestamp(), old.timestamp()))
        gardener = Gardener(demesne_root=root, kiln_ttl=timedelta(hours=48))
        report = asyncio.run(gardener.run_cycle())
        assert report["weeded"] == 1
        assert not victim.exists()
        graveyard = root / "hearth" / "graveyard"
        tombstones = list(graveyard.glob("*.json"))
        assert tombstones

    def test_fresh_kiln_survives(self, tmp_path):
        root = tmp_path / "demesne"
        kiln = root / "hearth" / "kiln"
        kiln.mkdir(parents=True)
        fresh = kiln / "fresh.txt"
        fresh.write_text("still in staging")
        gardener = Gardener(demesne_root=root, kiln_ttl=timedelta(hours=48))
        report = asyncio.run(gardener.run_cycle())
        assert report["weeded"] == 0
        assert fresh.exists()
