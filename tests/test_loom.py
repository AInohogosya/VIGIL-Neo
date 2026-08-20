"""Loom and Creed tests (Sections 3, 12)."""

from __future__ import annotations

import json

import pytest

from vigil.common.demesne import AppendOnlyGuard
from vigil.common.errors import AppendOnlyViolationError
from vigil.common.loom import Creed


class TestLoomAppendOnly:
    def test_append_and_read(self, demesne, loom):
        entry = loom.append("thought", "first thought", context_key="cli:local:session_default")
        entries = loom.read_all()
        assert entries[-1]["content"] == "first thought"
        assert entry["kind"] == "thought"

    def test_unknown_kind_rejected(self, loom):
        with pytest.raises(ValueError):
            loom.append("not_a_kind", "x")

    def test_mutation_rejected(self, demesne, loom):
        loom.append("event", "history")
        guard = AppendOnlyGuard(demesne)
        with pytest.raises(AppendOnlyViolationError):
            guard.check_mutation(demesne / "hearth" / "loom" / "loom.jsonl")

    def test_window_is_tail(self, loom):
        for i in range(30):
            loom.append("event", f"line {i}")
        assert [e["content"] for e in loom.window(3)] == ["line 27", "line 28", "line 29"]

    def test_dreams_append_only_file(self, demesne, loom):
        loom.append_dream("episode", "episode one")
        loom.append_dream("episode", "episode two")
        dreams = loom.read_dreams()
        assert [d["content"] for d in dreams] == ["episode one", "episode two"]

    def test_redaction_at_write(self, demesne, loom):
        from vigil.common.redact import redactor

        secret = "loom-leak-secret-77"
        redactor().register_secret(secret)
        loom.append("event", f"token {secret} in entry")
        raw = (demesne / "hearth" / "loom" / "loom.jsonl").read_text(encoding="utf-8")
        assert secret not in raw
        assert "[REDACTED]" in raw


class TestCreed:
    def test_default_creed(self, demesne):
        creed = Creed(demesne)
        assert "append-only" in creed.read()

    def test_amend_via_sleep_stage_v(self, demesne):
        creed = Creed(demesne)
        new_text = creed.read() + "\n11. Test amendment."
        creed.amend(new_text, story="stage five revelation", actor="sleep:stage_v")
        assert "11. Test amendment." in creed.read()

    def test_amend_via_operator(self, demesne):
        creed = Creed(demesne)
        creed.amend(
            creed.read() + "\n11. Operator note.",
            story="operator channel note",
            actor="operator:cli",
        )
        assert "Operator note." in creed.read()

    def test_amend_rejects_arbitrary_actor(self, demesne):
        creed = Creed(demesne)
        with pytest.raises((PermissionError, ValueError)):
            creed.amend(creed.read() + "\nx", story="rough channel", actor="cortex")

    def test_amend_audited_in_amendments_dir(self, demesne):
        creed = Creed(demesne)
        before = list((demesne / "hearth" / "amendments").glob("*.json"))
        creed.amend(
            creed.read() + "\n11. Audited.", story="operator channel note", actor="operator:cli"
        )
        after = list((demesne / "hearth" / "amendments").glob("*.json"))
        assert len(after) == len(before) + 1
        record = json.loads(after[-1].read_text(encoding="utf-8"))
        assert record["actor"] == "operator:cli"
