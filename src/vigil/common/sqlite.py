"""SQLite storage: WAL mode, busy-timeout, a dedicated writer connection with
serialized writes and a separate reader connection (Sections 12, 20).

SQLite handles identities, audit logs, context registries, CUI sessions plus the
memory graph (nodes, edges, beliefs, urges, deeds). Redis Streams handle
high-write queues; SQLite never does. Writes take the same internal lock, so no
'database is locked' storms can occur under concurrent load.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('concept','fact','event','person','code_entity')),
    name TEXT NOT NULL,
    content TEXT NOT NULL,
    salience REAL NOT NULL DEFAULT 0.5,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    properties TEXT
);

CREATE TABLE IF NOT EXISTS edges (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target TEXT NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('causes','improves','contradicts','belongs_to')),
    weight REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS beliefs (
    id TEXT PRIMARY KEY,
    claim TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5,
    evidence TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'memory',
    salience REAL NOT NULL DEFAULT 0.5,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS urges (
    id TEXT PRIMARY KEY,
    urge_id TEXT NOT NULL UNIQUE,
    source_op TEXT NOT NULL,
    title TEXT NOT NULL,
    salience REAL NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deeds (
    id TEXT PRIMARY KEY,
    deed_id TEXT NOT NULL UNIQUE,
    act_type TEXT NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    receipt_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS identities (
    id TEXT PRIMARY KEY,
    canonical TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_links (
    identity_id TEXT NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    external_id TEXT NOT NULL,
    context_key TEXT NOT NULL,
    linked_at TEXT NOT NULL,
    PRIMARY KEY (channel, external_id)
);

CREATE TABLE IF NOT EXISTS challenge_tokens (
    token TEXT PRIMARY KEY,
    from_platform TEXT NOT NULL,
    from_external_id TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS context_registry (
    context_key TEXT PRIMARY KEY,
    last_seen TEXT NOT NULL,
    attributes TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS cui_sessions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL UNIQUE,
    context_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_active TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS letters (
    id TEXT PRIMARY KEY,
    letter_id TEXT NOT NULL UNIQUE,
    context_key TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    pressure TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    delivered_at TEXT
);

CREATE TABLE IF NOT EXISTS vows (
    id TEXT PRIMARY KEY,
    vow_id TEXT NOT NULL UNIQUE,
    context_key TEXT NOT NULL,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL UNIQUE,
    suggested_by TEXT NOT NULL,
    reason TEXT NOT NULL,
    current_model TEXT NOT NULL,
    proposed_model TEXT NOT NULL,
    purpose TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_approval',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS dreams (
    id TEXT PRIMARY KEY,
    dream_id TEXT NOT NULL UNIQUE,
    grammar TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS receipts (
    receipt_id TEXT PRIMARY KEY,
    act_type TEXT NOT NULL,
    risk_class TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    exit_code INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scd_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- VIGIL v3 governed-agent foundation.  These tables are append-oriented and
-- coexist with the legacy memory graph so upgrading an existing Demesne never
-- rewrites prior records.
CREATE TABLE IF NOT EXISTS governance_goals (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL,
    goal TEXT NOT NULL,
    success_criteria TEXT NOT NULL,
    non_goals TEXT NOT NULL DEFAULT '[]',
    constraints TEXT NOT NULL DEFAULT '[]',
    autonomy_profile TEXT NOT NULL,
    communication_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    budget_reservation REAL NOT NULL DEFAULT 0,
    memory_scope_id TEXT NOT NULL,
    active_plan_id TEXT,
    trace_id TEXT NOT NULL,
    correlation_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_goals_status_idx ON governance_goals(status, updated_at);

CREATE TABLE IF NOT EXISTS governance_world_states (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    evidence_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    UNIQUE(goal_session_id, version)
);

CREATE TABLE IF NOT EXISTS governance_plans (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(goal_session_id, version)
);
CREATE TABLE IF NOT EXISTS governance_plan_nodes (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES governance_plans(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE(plan_id, ordinal)
);

CREATE TABLE IF NOT EXISTS governance_capabilities (
    id TEXT NOT NULL,
    version TEXT NOT NULL,
    manifest TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (id, version)
);

CREATE TABLE IF NOT EXISTS governance_grants (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    grant_payload TEXT NOT NULL,
    execution_count INTEGER NOT NULL DEFAULT 0,
    spent_cost REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS governance_intents (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    plan_node_id TEXT NOT NULL REFERENCES governance_plan_nodes(id) ON DELETE RESTRICT,
    capability_id TEXT NOT NULL,
    capability_version TEXT NOT NULL,
    effect TEXT NOT NULL,
    target TEXT NOT NULL,
    parameter_digest TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    grant_ref TEXT,
    required_evidence_ids TEXT NOT NULL DEFAULT '[]',
    requested_by TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    data_class TEXT NOT NULL,
    approval_id TEXT,
    created_at TEXT NOT NULL,
    engagement_id TEXT REFERENCES governance_engagements(id) ON DELETE SET NULL,
    initiative_proposal_id TEXT REFERENCES governance_initiative_proposals(id) ON DELETE SET NULL,
    wake_condition_id TEXT REFERENCES governance_wake_conditions(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'created'
);
CREATE INDEX IF NOT EXISTS governance_intents_goal_idx ON governance_intents(goal_session_id, created_at);

CREATE TABLE IF NOT EXISTS governance_policy_decisions (
    id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL REFERENCES governance_intents(id) ON DELETE CASCADE,
    decision TEXT NOT NULL,
    reason_codes TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    required_approvals TEXT NOT NULL DEFAULT '[]',
    allowed_at TEXT,
    decided_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_policy_intent_idx ON governance_policy_decisions(intent_id, decided_at DESC);

CREATE TABLE IF NOT EXISTS governance_tool_runs (
    id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL REFERENCES governance_intents(id) ON DELETE CASCADE,
    capability_id TEXT NOT NULL,
    capability_version TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL,
    input_digest TEXT NOT NULL,
    output_digest TEXT NOT NULL,
    environment TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    exit_code INTEGER,
    error_digest TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS governance_tool_runs_idempotency_idx ON governance_tool_runs(idempotency_key);

CREATE TABLE IF NOT EXISTS governance_artifacts (
    id TEXT PRIMARY KEY,
    tool_run_id TEXT NOT NULL REFERENCES governance_tool_runs(id) ON DELETE CASCADE,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    locator TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS governance_evaluations (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    plan_node_id TEXT NOT NULL REFERENCES governance_plan_nodes(id) ON DELETE RESTRICT,
    verdict TEXT NOT NULL,
    criteria_results TEXT NOT NULL,
    evidence_ids TEXT NOT NULL,
    evaluator TEXT NOT NULL,
    confidence REAL NOT NULL,
    recommended_recovery TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS governance_evidence_links (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    trace_id TEXT NOT NULL,
    claim_type TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_evidence_claim_idx ON governance_evidence_links(claim_type, claim_id);

CREATE TABLE IF NOT EXISTS governance_memory_proposals (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    content TEXT NOT NULL,
    provenance_ids TEXT NOT NULL,
    confidence TEXT NOT NULL,
    data_class TEXT NOT NULL,
    expires_at TEXT,
    supersedes_id TEXT,
    conflict_strategy TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS governance_improvement_proposals (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL,
    change_payload TEXT NOT NULL,
    evidence_ids TEXT NOT NULL,
    test_plan TEXT NOT NULL,
    rollout TEXT NOT NULL,
    status TEXT NOT NULL,
    approval_id TEXT,
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS governance_events (
    event_id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    trace_id TEXT NOT NULL,
    goal_session_id TEXT,
    occurred_at TEXT NOT NULL,
    producer TEXT NOT NULL,
    payload TEXT NOT NULL,
    delivery_status TEXT NOT NULL DEFAULT 'pending',
    delivered_at TEXT
);
CREATE INDEX IF NOT EXISTS governance_events_pending_idx ON governance_events(delivery_status, occurred_at);

CREATE TABLE IF NOT EXISTS governance_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    dedup_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TEXT NOT NULL,
    last_error TEXT,
    created_at TEXT NOT NULL,
    leased_at TEXT,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS governance_jobs_ready_idx ON governance_jobs(status, available_at);

CREATE TABLE IF NOT EXISTS governance_circuit_breakers (
    scope TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    reason TEXT NOT NULL,
    opened_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS governance_preferences (
    owner_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, key)
);

-- Human-cadence agency.  These tables store explicit operational state only:
-- engagements, evidence, bounded plans, wake conditions and user-owned
-- contracts.  They introduce no automatic grants or policy bypasses.
CREATE TABLE IF NOT EXISTS governance_engagements (
    id TEXT PRIMARY KEY,
    goal_session_id TEXT NOT NULL REFERENCES governance_goals(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL,
    desired_outcome TEXT NOT NULL,
    completion_criteria TEXT NOT NULL,
    origin TEXT NOT NULL,
    authorized_scope TEXT NOT NULL,
    budget TEXT NOT NULL,
    status TEXT NOT NULL,
    plan_revision INTEGER NOT NULL DEFAULT 0,
    active_step_id TEXT,
    unresolved_questions TEXT NOT NULL DEFAULT '[]',
    dependencies TEXT NOT NULL DEFAULT '[]',
    communication_mode TEXT NOT NULL DEFAULT 'responses_only',
    last_meaningful_progress_at TEXT NOT NULL,
    final_disposition TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_engagements_status_idx
    ON governance_engagements(status, updated_at);
CREATE INDEX IF NOT EXISTS governance_engagements_goal_idx
    ON governance_engagements(goal_session_id);

CREATE TABLE IF NOT EXISTS governance_engagement_steps (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    ordinal INTEGER NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    result_evidence_ids TEXT NOT NULL DEFAULT '[]',
    result_summary TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    completed_at TEXT,
    UNIQUE(engagement_id, revision, ordinal)
);
CREATE INDEX IF NOT EXISTS governance_engagement_steps_state_idx
    ON governance_engagement_steps(engagement_id, revision, status, ordinal);

CREATE TABLE IF NOT EXISTS governance_engagement_observations (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    claim TEXT NOT NULL,
    evidence_ids TEXT NOT NULL,
    confidence TEXT NOT NULL,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_engagement_observations_idx
    ON governance_engagement_observations(engagement_id, observed_at);

CREATE TABLE IF NOT EXISTS governance_wake_conditions (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    not_before TEXT,
    dedup_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    satisfied_at TEXT
);
CREATE INDEX IF NOT EXISTS governance_wake_conditions_ready_idx
    ON governance_wake_conditions(status, not_before, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS governance_wake_conditions_dedup_idx
    ON governance_wake_conditions(engagement_id, dedup_key)
    WHERE dedup_key <> '' AND status = 'active';

CREATE TABLE IF NOT EXISTS governance_initiative_proposals (
    id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    source TEXT NOT NULL,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    salience REAL NOT NULL,
    urgency REAL NOT NULL,
    estimated_cost REAL NOT NULL,
    recommended_mode TEXT NOT NULL,
    evidence_ids TEXT NOT NULL,
    wake_condition_id TEXT REFERENCES governance_wake_conditions(id) ON DELETE SET NULL,
    status TEXT NOT NULL,
    expires_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_initiatives_open_idx
    ON governance_initiative_proposals(status, urgency DESC, salience DESC, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS governance_initiatives_dedup_idx
    ON governance_initiative_proposals(engagement_id, source, COALESCE(wake_condition_id, ''))
    WHERE status = 'open';

CREATE TABLE IF NOT EXISTS governance_attention_leases (
    engagement_id TEXT PRIMARY KEY REFERENCES governance_engagements(id) ON DELETE CASCADE,
    holder_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    acquired_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_attention_leases_expiry_idx
    ON governance_attention_leases(expires_at);

CREATE TABLE IF NOT EXISTS governance_resource_budgets (
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    limit_value REAL NOT NULL,
    consumed_value REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (engagement_id, kind)
);

CREATE TABLE IF NOT EXISTS governance_verification_evaluations (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    claim TEXT NOT NULL,
    status TEXT NOT NULL,
    checks TEXT NOT NULL,
    evidence_ids TEXT NOT NULL,
    remaining_uncertainty TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_verification_engagement_idx
    ON governance_verification_evaluations(engagement_id, created_at DESC);

CREATE TABLE IF NOT EXISTS governance_communication_contracts (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    recipient_scope TEXT NOT NULL,
    initiative TEXT NOT NULL,
    quiet_hours_start TEXT NOT NULL,
    quiet_hours_end TEXT NOT NULL,
    timezone TEXT NOT NULL,
    minimum_update_interval_minutes INTEGER NOT NULL,
    follow_up_limit INTEGER NOT NULL,
    urgent_bypass INTEGER NOT NULL DEFAULT 0,
    allowed_content TEXT NOT NULL,
    requires_approval TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_communication_contracts_owner_idx
    ON governance_communication_contracts(owner_id, enabled, updated_at DESC);

CREATE TABLE IF NOT EXISTS governance_communication_obligations (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    contract_id TEXT NOT NULL REFERENCES governance_communication_contracts(id) ON DELETE RESTRICT,
    communication_class TEXT NOT NULL,
    context_key TEXT NOT NULL,
    content_digest TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    initiative_proposal_id TEXT REFERENCES governance_initiative_proposals(id) ON DELETE SET NULL,
    due_at TEXT,
    follow_up_of TEXT,
    follow_up_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    delivery_idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS governance_communication_obligations_idx
    ON governance_communication_obligations(engagement_id, status, due_at);

CREATE TABLE IF NOT EXISTS governance_coding_manifests (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES governance_engagements(id) ON DELETE CASCADE,
    workspace_root TEXT NOT NULL,
    repository_identity TEXT NOT NULL,
    branch TEXT NOT NULL,
    permitted_paths TEXT NOT NULL,
    prohibited_paths TEXT NOT NULL DEFAULT '[]',
    commands TEXT NOT NULL DEFAULT '{}',
    allow_commits INTEGER NOT NULL DEFAULT 0,
    allow_dependency_changes INTEGER NOT NULL DEFAULT 0,
    max_changed_files INTEGER NOT NULL,
    max_diff_lines INTEGER NOT NULL,
    allow_network INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS governance_coding_manifests_engagement_idx
    ON governance_coding_manifests(engagement_id, created_at DESC);
"""


class SqliteStore:
    """Sync SQLite store with a dedicated writer connection and reader connection."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._write_conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._write_conn.row_factory = sqlite3.Row
        self._read_conn = sqlite3.connect(
            f"file:{self.path}?mode=ro", uri=True, check_same_thread=False
        )
        self._read_conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._executescript(SCHEMA)
        self._migrate_schema()

    def _migrate_schema(self) -> None:
        """Apply small, idempotent compatibility migrations for durable data.

        ``CREATE TABLE IF NOT EXISTS`` never reconciles a table that already
        exists. Older VIGIL databases may therefore lack receipt status while
        other installations require it. Keep the column in the canonical
        schema and add it when opening an older database.
        """
        with self.transaction() as conn:
            columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(receipts)").fetchall()
            }
            if "status" not in columns:
                conn.execute(
                    "ALTER TABLE receipts "
                    "ADD COLUMN status TEXT NOT NULL DEFAULT 'completed'"
                )
            intent_columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(governance_intents)").fetchall()
            }
            for column, ddl in (
                ("engagement_id", "TEXT"),
                ("initiative_proposal_id", "TEXT"),
                ("wake_condition_id", "TEXT"),
            ):
                if column not in intent_columns:
                    conn.execute(f"ALTER TABLE governance_intents ADD COLUMN {column} {ddl}")
            obligation_columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(governance_communication_obligations)").fetchall()
            }
            if "content" not in obligation_columns:
                conn.execute("ALTER TABLE governance_communication_obligations ADD COLUMN content TEXT NOT NULL DEFAULT ''")
            if "initiative_proposal_id" not in obligation_columns:
                conn.execute("ALTER TABLE governance_communication_obligations ADD COLUMN initiative_proposal_id TEXT")

    def _executescript(self, script: str) -> None:
        with self._lock:
            self._write_conn.executescript(script)
            self._write_conn.commit()

    @contextmanager
    def transaction(self):
        with self._lock:
            try:
                yield self._write_conn
                self._write_conn.commit()
            except Exception:
                self._write_conn.rollback()
                raise

    def execute(self, sql: str, params: tuple | dict = ()) -> int:
        with self.transaction() as conn:
            cur = conn.execute(sql, params)
            return cur.lastrowid or 0

    def executemany(self, sql: str, seq: list[tuple]) -> None:
        with self.transaction() as conn:
            conn.executemany(sql, seq)

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._read_conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._write_conn.close()
            self._read_conn.close()

    @classmethod
    def open(cls, path: Path) -> SqliteStore:
        return cls(path)
