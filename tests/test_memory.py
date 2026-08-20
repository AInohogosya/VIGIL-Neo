"""MemoryStore tests (Section 3/14): graph, urges, deeds, receipts, identity."""

from __future__ import annotations

from vigil.common.memorydb import MemoryStore


class TestGraph:
    def test_node_edge_search(self, memory):
        a = memory.add_node("concept", "quantum", "cats")
        b = memory.add_node("fact", "schrodinger", "thought experiment")
        memory.add_edge(a, b, "improves")
        assert memory.get_node(a)["name"] == "quantum"
        hits = memory.search_nodes("quantum")
        assert any(n["id"] == a for n in hits)

    def test_random_walk_hops(self, memory):
        ids = [memory.add_node("concept", f"node{i}", f"label {i}") for i in range(8)]
        for prev, nxt in zip(ids, ids[1:], strict=False):
            memory.add_edge(prev, nxt, "improves")
        walk = memory.random_walk(hops=5, start=ids[0])
        assert 2 <= len(walk) <= 6
        assert walk[0]["name"] == "node0"


class TestUrgesAndDeeds:
    def test_urge_lifecycle(self, memory):
        memory.add_urge("urge-1", "random_walk", "walk the nodes", 0.6, {"a": 1})
        assert len(memory.open_urges()) >= 1
        memory.set_urge_status("urge-1", "consumed")
        assert all(u["urge_id"] != "urge-1" for u in memory.open_urges())

    def test_deed_lifecycle(self, memory):
        memory.add_deed("deed-1", "shell", {"command": "echo"})
        memory.set_deed_status("deed-1", "running")
        memory.set_deed_status("deed-1", "done", "receipt-1")
        rows = memory.db.query("SELECT * FROM deeds WHERE deed_id = 'deed-1'")
        assert rows[0]["receipt_id"] == "receipt-1"
        assert rows[0]["status"] == "done"


class TestReceipts:
    def test_add_receipt_and_redaction(self, memory):
        from vigil.common.redact import redactor

        secret = "stdout-leak-pplxl"
        redactor().register_secret(secret)
        memory.add_receipt(
            {
                "receipt_id": "r1",
                "act": {"type": "shell"},
                "risk_class": "LOW",
                "exit_code": 0,
                "stderr": secret,
            }
        )
        row = memory.db.query_one("SELECT * FROM receipts WHERE receipt_id = 'r1'")
        assert secret not in row["summary"]
        assert row["status"] == "completed"


class TestIdentities:
    def test_challenge_single_use(self, memory):
        token = memory.issue_challenge("telegram", "user-1", ttl_seconds=900)
        row1 = memory.verify_challenge(token)
        assert row1 is not None
        row2 = memory.verify_challenge(token)
        assert row2 is None

    def test_challenge_expired(self, memory):
        token = memory.issue_challenge("telegram", "user-2", ttl_seconds=0)
        assert memory.verify_challenge(token) is None

    def test_identity_links(self, memory):
        ident = memory.ensure_identity("telegram:u1")
        memory.link_channel(ident, "discord", "u1", "")
        assert memory.identity_by_link("discord", "u1")["id"] == ident

    def test_audit_recorded(self, memory):
        memory.audit("operator", "approve", "providers", "prop-1")
        rows = memory.recent_audit(5)
        assert any(r["action"] == "approve" and r["entity"] == "providers" for r in rows)


class TestContextsLettersVows:
    def test_context_touch_update(self, memory):
        memory.touch_context("cli:local:session_default")
        assert memory.context_exists("cli:local:session_default")

    def test_letters_and_vows(self, memory):
        memory.create_letter("l1", "cli:local:session_default", "subj", "body", ["gift"])
        memory.create_vow("v1", "cli:local:session_default", "finish tests", "2099-01-01T00:00:00Z")
        assert memory.letters_in_window("2020-01-01T00:00:00Z")
        vows = memory.open_vows()
        assert any(v["vow_id"] == "v1" for v in vows)

    def test_proposal_created_and_fetched(self, memory):
        memory.create_proposal(
            {
                "proposal_id": "prop-1",
                "suggested_by": "cortex",
                "reason": "benchmark the swap",
                "current_model": "deepseek-v3",
                "proposed_model": "deepseek-v4",
                "purpose": "test",
                "status": "pending_approval",
            }
        )
        rows = memory.db.query("SELECT * FROM proposals WHERE proposal_id = 'prop-1'")
        assert rows[0]["status"] == "pending_approval"

    def test_add_receipt_works_with_legacy_status_schema(self, tmp_path):
        """Existing databases that require receipt status remain writable."""
        import sqlite3

        db_path = tmp_path / "legacy.db"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "CREATE TABLE receipts ("
                "receipt_id TEXT PRIMARY KEY, act_type TEXT NOT NULL, "
                "risk_class TEXT NOT NULL, status TEXT NOT NULL, "
                "exit_code INTEGER, summary TEXT NOT NULL DEFAULT '', "
                "duration_ms INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)"
            )
        legacy = MemoryStore(db_path)
        legacy.add_receipt(
            {
                "receipt_id": "legacy-r1",
                "act": {"type": "speak"},
                "risk_class": "LOW",
                "exit_code": 0,
            }
        )
        row = legacy.db.query_one(
            "SELECT status FROM receipts WHERE receipt_id = 'legacy-r1'"
        )
        assert row == {"status": "completed"}
