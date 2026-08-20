"""Typed operations over the memory graph and registry tables (Sections 12, 18, 20)."""

from __future__ import annotations

import json
import math
import random
from datetime import timedelta
from pathlib import Path
from typing import Any

from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.naming import new_id
from vigil.common.redact import redact
from vigil.common.sqlite import SqliteStore

NODE_KINDS = ("concept", "fact", "event", "person", "code_entity")
EDGE_KINDS = ("causes", "improves", "contradicts", "belongs_to")


class MemoryStore:
    def __init__(self, db_path: Path, clock: Clock | None = None) -> None:
        self.db = SqliteStore(db_path)
        self.clock = clock or DEFAULT_CLOCK

    # --- graph ------------------------------------------------------------
    def add_node(
        self,
        kind: str,
        name: str,
        content: str = "",
        salience: float = 0.5,
        properties: dict | None = None,
    ) -> str:
        if kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {kind!r}")
        node_id = new_id(f"mem_{kind}", 6)
        now = self.clock.iso()
        self.db.execute(
            "INSERT INTO nodes (id, kind, name, content, salience, created_at, updated_at, properties) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                node_id,
                kind,
                name,
                content,
                max(0.0, min(1.0, salience)),
                now,
                now,
                json.dumps(properties or {}),
            ),
        )
        return node_id

    def add_edge(self, source: str, target: str, kind: str, weight: float = 1.0) -> str:
        if kind not in EDGE_KINDS:
            raise ValueError(f"unknown edge kind {kind!r}")
        edge_id = new_id("edge", 6)
        self.db.execute(
            "INSERT INTO edges (id, source, target, kind, weight, created_at) VALUES (?,?,?,?,?,?)",
            (edge_id, source, target, kind, max(0.0, weight), self.clock.iso()),
        )
        return edge_id

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM nodes WHERE id = ?", (node_id,))

    def neighbors(self, node_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT n.* FROM edges e JOIN nodes n ON (e.target = n.id OR e.source = n.id) "
            "WHERE (e.source = ? OR e.target = ?) AND n.id != ?",
            (node_id, node_id, node_id),
        )
        return rows

    def random_node(self) -> dict[str, Any] | None:
        rows = self.db.query("SELECT * FROM nodes ORDER BY RANDOM() LIMIT 1")
        return rows[0] if rows else None

    def random_walk(self, hops: int = 5, start: str | None = None) -> list[dict[str, Any]]:
        """4–6 hop random-walk memory retrieval for the undercurrent (Section 8.1)."""
        current = start or (self.random_node() or {}).get("id")
        if not current:
            return []
        visited: list[dict[str, Any]] = []
        node = self.get_node(current)
        for _ in range(max(4, hops)):
            if node is None:
                break
            visited.append(node)
            nbrs = self.neighbors(node["id"])
            if not nbrs:
                break
            node = random.choice(nbrs)
        return visited

    def search_nodes(self, term: str, limit: int = 20) -> list[dict[str, Any]]:
        like = f"%{term}%"
        return self.db.query(
            "SELECT * FROM nodes WHERE name LIKE ? OR content LIKE ? ORDER BY salience DESC LIMIT ?",
            (like, like, limit),
        )

    def decay_salience(self, decay_rate: float = 0.02) -> int:
        """Sleep Stage III salience decay: S(t+1) = max(0.01, S(t) · e^(−decay)).

        Only one multiplicative decay per cycle — a full decay must never
        clobber the whole graph down to 1%.
        """
        factor = math.exp(-decay_rate)
        if factor >= 1.0:
            return 0
        return self.db.execute(
            "UPDATE nodes SET salience = MAX(0.01, salience * ?), updated_at = ? "
            "WHERE salience > 0.01",
            (factor, self.clock.iso()),
        )

    # --- beliefs / urges / deeds ------------------------------------------
    def add_belief(
        self, claim: str, confidence: float = 0.5, evidence: str = "", source: str = "memory"
    ) -> str:
        belief_id = new_id("belief", 6)
        self.db.execute(
            "INSERT INTO beliefs (id, claim, confidence, evidence, source, salience, created_at) VALUES (?,?,?,?,?,?,?)",
            (
                belief_id,
                claim,
                max(0.0, min(1.0, confidence)),
                evidence,
                source,
                0.5,
                self.clock.iso(),
            ),
        )
        return belief_id

    def add_urge(
        self, urge_id: str, source_op: str, title: str, salience: float, payload: dict
    ) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO urges (id, urge_id, source_op, title, salience, payload, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                new_id("urge", 6),
                urge_id,
                source_op,
                title,
                salience,
                json.dumps(payload),
                "open",
                self.clock.iso(),
            ),
        )

    def set_urge_status(self, urge_id: str, status: str) -> None:
        self.db.execute("UPDATE urges SET status = ? WHERE urge_id = ?", (status, urge_id))

    def open_urges(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM urges WHERE status = 'open' ORDER BY salience DESC")

    def add_deed(self, deed_id: str, act_type: str, params: dict) -> None:
        self.db.execute(
            "INSERT INTO deeds (id, deed_id, act_type, params, status, created_at) VALUES (?,?,?,?,?,?)",
            (new_id("deed", 6), deed_id, act_type, json.dumps(params), "pending", self.clock.iso()),
        )

    def set_deed_status(self, deed_id: str, status: str, receipt_id: str | None = None) -> None:
        if receipt_id:
            self.db.execute(
                "UPDATE deeds SET status = ?, receipt_id = ? WHERE deed_id = ?",
                (status, receipt_id, deed_id),
            )
        else:
            self.db.execute("UPDATE deeds SET status = ? WHERE deed_id = ?", (status, deed_id))

    def add_receipt(self, receipt: dict) -> None:
        exit_code = receipt.get("exit_code")
        status = "completed" if exit_code in (0, None) and not receipt.get("error") else "failed"
        self.db.execute(
            "INSERT OR REPLACE INTO receipts "
            "(receipt_id, act_type, risk_class, status, exit_code, summary, duration_ms, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                receipt["receipt_id"],
                receipt["act"]["type"],
                receipt.get("risk_class", "LOW"),
                status,
                exit_code,
                redact(receipt.get("stderr") or "")[:200],
                receipt.get("duration_ms", 0),
                self.clock.iso(),
            ),
        )

    # --- identities (Section 18) -------------------------------------------
    def ensure_identity(self, canonical: str, display_name: str = "") -> str:
        row = self.db.query_one("SELECT id FROM identities WHERE canonical = ?", (canonical,))
        if row:
            return row["id"]
        identity_id = new_id("ident", 6)
        self.db.execute(
            "INSERT INTO identities (id, canonical, display_name, created_at) VALUES (?,?,?,?)",
            (identity_id, canonical, display_name, self.clock.iso()),
        )
        return identity_id

    def link_channel(
        self, identity_id: str, channel: str, external_id: str, context_key: str
    ) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO channel_links (identity_id, channel, external_id, context_key, linked_at) "
            "VALUES (?,?,?,?,?)",
            (identity_id, channel, external_id, context_key, self.clock.iso()),
        )

    def identity_by_link(self, channel: str, external_id: str) -> dict[str, Any] | None:
        return self.db.query_one(
            "SELECT i.* FROM identities i JOIN channel_links c ON c.identity_id = i.id "
            "WHERE c.channel = ? AND c.external_id = ?",
            (channel, external_id),
        )

    def issue_challenge(
        self, from_platform: str, from_external_id: str, ttl_seconds: int = 900
    ) -> str:
        token = new_id("challenge", 8)
        now = self.clock.utc()
        self.db.execute(
            "INSERT INTO challenge_tokens (token, from_platform, from_external_id, issued_at, expires_at) "
            "VALUES (?,?,?,?,?)",
            (
                token,
                from_platform,
                from_external_id,
                now.isoformat(),
                (now + timedelta(seconds=ttl_seconds)).isoformat(),
            ),
        )
        return token

    def verify_challenge(self, token: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM challenge_tokens WHERE token = ?", (token,))
        if not row or row["used_at"] is not None:
            return None
        from datetime import datetime

        try:
            expires = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            return None
        if expires < self.clock.utc():
            return None
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE challenge_tokens SET used_at = ? WHERE token = ? AND used_at IS NULL AND expires_at >= ?",
                (self.clock.iso(), token, self.clock.iso()),
            )
            if cursor.rowcount != 1:
                return None
        return row

    # --- audit (Section 22) -------------------------------------------------
    def audit(self, actor: str, action: str, entity: str, detail: str = "") -> None:
        self.db.execute(
            "INSERT INTO audit_log (timestamp, actor, action, entity, detail) VALUES (?,?,?,?,?)",
            (self.clock.iso(), actor, action, entity, detail),
        )

    def recent_audit(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))

    # --- context registry / cui sessions ------------------------------------
    def touch_context(self, context_key: str, attributes: dict | None = None) -> None:
        self.db.execute(
            "INSERT INTO context_registry (context_key, last_seen, attributes) VALUES (?,?,?) "
            "ON CONFLICT(context_key) DO UPDATE SET last_seen = excluded.last_seen, "
            "attributes = excluded.attributes",
            (context_key, self.clock.iso(), json.dumps(attributes or {})),
        )

    def context_exists(self, context_key: str) -> bool:
        return (
            self.db.query_one(
                "SELECT 1 AS x FROM context_registry WHERE context_key = ?", (context_key,)
            )
            is not None
        )

    def create_cui_session(self, session_id: str, context_key: str) -> None:
        now = self.clock.iso()
        self.db.execute(
            "INSERT OR REPLACE INTO cui_sessions (id, session_id, context_key, created_at, last_active, status) "
            "VALUES (?,?,?,?,?,?)",
            (new_id("sess", 6), session_id, context_key, now, now, "open"),
        )

    def touch_cui_session(self, session_id: str) -> None:
        self.db.execute(
            "UPDATE cui_sessions SET last_active = ? WHERE session_id = ?",
            (self.clock.iso(), session_id),
        )

    # --- letters & vows -----------------------------------------------------
    def create_letter(
        self, letter_id: str, context_key: str, subject: str, body: str, pressure: list[str]
    ) -> None:
        self.db.execute(
            "INSERT INTO letters (id, letter_id, context_key, subject, body, pressure, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                new_id("letter", 6),
                letter_id,
                context_key,
                subject,
                body,
                json.dumps(pressure),
                "draft",
                self.clock.iso(),
            ),
        )

    def letter_by_id(self, letter_id: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM letters WHERE letter_id = ?", (letter_id,))

    def set_letter_status(self, letter_id: str, status: str, attempts: int | None = None) -> None:
        if attempts is not None:
            self.db.execute(
                "UPDATE letters SET status = ?, attempts = ? WHERE letter_id = ?",
                (status, attempts, letter_id),
            )
        else:
            self.db.execute(
                "UPDATE letters SET status = ? WHERE letter_id = ?", (status, letter_id)
            )

    def letters_in_window(self, since_iso: str) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT * FROM letters WHERE COALESCE(delivered_at, created_at) >= ?", (since_iso,)
        )

    def deliver_letter(self, letter_id: str, at_iso: str | None = None) -> None:
        self.db.execute(
            "UPDATE letters SET status = 'delivered', delivered_at = ? WHERE letter_id = ?",
            (at_iso or self.clock.iso(), letter_id),
        )

    def create_vow(self, vow_id: str, context_key: str, title: str, due_at: str) -> None:
        self.db.execute(
            "INSERT INTO vows (id, vow_id, context_key, title, due_at, status, created_at) VALUES (?,?,?,?,?,?,?)",
            (new_id("vow", 6), vow_id, context_key, title, due_at, "open", self.clock.iso()),
        )

    def open_vows(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM vows WHERE status = 'open'")

    # --- proposals (Section 22) ----------------------------------------------
    def create_proposal(self, proposal: dict) -> None:
        self.db.execute(
            "INSERT INTO proposals (id, proposal_id, suggested_by, reason, current_model, proposed_model, "
            "purpose, status, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                new_id("prop", 6),
                proposal["proposal_id"],
                proposal["suggested_by"],
                proposal["reason"],
                proposal["current_model"],
                proposal["proposed_model"],
                proposal["purpose"],
                proposal["status"],
                self.clock.iso(),
            ),
        )

    def proposals_by_status(self, status: str = "pending_approval") -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT * FROM proposals WHERE status = ? ORDER BY created_at", (status,)
        )

    def resolve_proposal(self, proposal_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE proposals SET status = ?, resolved_at = ? WHERE proposal_id = ?",
            (status, self.clock.iso(), proposal_id),
        )

    # --- dreams ---------------------------------------------------------------
    def add_dream(self, dream_id: str, grammar: str, content: str) -> None:
        self.db.execute(
            "INSERT INTO dreams (id, dream_id, grammar, content, created_at) VALUES (?,?,?,?,?)",
            (new_id("dream", 6), dream_id, grammar, content, self.clock.iso()),
        )
