"""Durable task, evidence, approval, and audit storage for specialists."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from vigil.common.naming import new_id
from vigil.specialists.models import Actor, Approval, Evidence, SpecialistResult, SpecialistTask

SCHEMA = """
CREATE TABLE IF NOT EXISTS specialist_tasks (
    task_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_roles TEXT NOT NULL,
    domain TEXT NOT NULL,
    task_type TEXT NOT NULL,
    input_json TEXT NOT NULL,
    output_json TEXT NOT NULL DEFAULT '{}',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    risk_level TEXT NOT NULL,
    status TEXT NOT NULL,
    review_required INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS specialist_tasks_tenant_created
ON specialist_tasks(tenant_id, created_at DESC);
CREATE TABLE IF NOT EXISTS specialist_evidence (
    evidence_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    excerpt TEXT NOT NULL,
    locator TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL,
    content_hash TEXT NOT NULL DEFAULT '',
    relation TEXT NOT NULL DEFAULT 'supports'
);
CREATE INDEX IF NOT EXISTS specialist_evidence_task ON specialist_evidence(task_id);
CREATE TABLE IF NOT EXISTS specialist_approvals (
    approval_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    payload_digest TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    status TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_by TEXT NOT NULL DEFAULT '',
    decision_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS specialist_approvals_tenant_status
ON specialist_approvals(tenant_id, status, created_at DESC);
CREATE TABLE IF NOT EXISTS specialist_audit (
    event_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL DEFAULT '',
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL,
    outcome TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS specialist_audit_tenant_occurred
ON specialist_audit(tenant_id, occurred_at DESC);
"""


class SpecialistStore:
    def __init__(self, db: Any) -> None:
        self.db = db
        self.db._executescript(SCHEMA)

    @staticmethod
    def now() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def digest(payload: Any) -> str:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def create_task(self, task: SpecialistTask) -> None:
        created_at = task.created_at or self.now()
        self.db.execute(
            "INSERT INTO specialist_tasks(task_id,tenant_id,actor_id,actor_roles,domain,task_type,"
            "input_json,risk_level,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                task.task_id,
                task.actor.tenant_id,
                task.actor.actor_id,
                json.dumps(list(task.actor.roles)),
                task.domain,
                task.task_type,
                json.dumps(task.input, ensure_ascii=False),
                task.risk_level,
                "running",
                created_at,
            ),
        )
        for evidence in task.evidence:
            self.db.execute(
                "INSERT INTO specialist_evidence(evidence_id,task_id,source_type,source_uri,excerpt,"
                "locator,confidence,content_hash,relation) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    evidence.evidence_id,
                    task.task_id,
                    evidence.source_type,
                    evidence.source_uri,
                    evidence.excerpt,
                    evidence.locator,
                    evidence.confidence,
                    evidence.content_hash,
                    evidence.relation,
                ),
            )

    def complete_task(self, result: SpecialistResult) -> None:
        self.db.execute(
            "UPDATE specialist_tasks SET output_json=?,warnings_json=?,status=?,review_required=?,"
            "completed_at=? WHERE task_id=?",
            (
                json.dumps(result.output, ensure_ascii=False),
                json.dumps(result.warnings, ensure_ascii=False),
                result.status,
                int(result.review_required),
                self.now(),
                result.task_id,
            ),
        )

    def fail_task(self, task_id: str, reason: str) -> None:
        self.db.execute(
            "UPDATE specialist_tasks SET warnings_json=?,status=?,completed_at=? WHERE task_id=?",
            (json.dumps([reason], ensure_ascii=False), "failed", self.now(), task_id),
        )

    def evidence_for(self, task_id: str) -> list[Evidence]:
        rows = self.db.query(
            "SELECT * FROM specialist_evidence WHERE task_id=? ORDER BY rowid ASC", (task_id,)
        )
        return [
            Evidence(
                evidence_id=str(row["evidence_id"]),
                source_type=str(row["source_type"]),
                source_uri=str(row["source_uri"]),
                excerpt=str(row["excerpt"]),
                locator=str(row["locator"]),
                confidence=float(row["confidence"]),
                content_hash=str(row["content_hash"]),
                relation=str(row["relation"]),
            )
            for row in rows
        ]

    def get_task(self, tenant_id: str, task_id: str) -> dict[str, Any] | None:
        row = self.db.query_one(
            "SELECT * FROM specialist_tasks WHERE tenant_id=? AND task_id=?", (tenant_id, task_id)
        )
        if row is None:
            return None
        item = dict(row)
        for key in ("actor_roles", "input_json", "output_json", "warnings_json"):
            item[key] = json.loads(item[key])
        item["evidence"] = [entry.to_dict() for entry in self.evidence_for(task_id)]
        return item

    def list_tasks(self, tenant_id: str, domain: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 250))
        if domain:
            rows = self.db.query(
                "SELECT * FROM specialist_tasks WHERE tenant_id=? AND domain=? "
                "ORDER BY created_at DESC LIMIT ?",
                (tenant_id, domain, safe_limit),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM specialist_tasks WHERE tenant_id=? ORDER BY created_at DESC LIMIT ?",
                (tenant_id, safe_limit),
            )
        items = []
        for row in rows:
            item = dict(row)
            for key in ("actor_roles", "input_json", "output_json", "warnings_json"):
                item[key] = json.loads(item[key])
            items.append(item)
        return items

    def create_approval(
        self, task: SpecialistTask, action_type: str, payload: dict[str, Any], ttl_seconds: int = 900
    ) -> Approval:
        created_at = self.now()
        expires_at = (datetime.now(UTC) + timedelta(seconds=max(60, ttl_seconds))).isoformat()
        approval = Approval(
            approval_id=new_id("sp_approval"),
            task_id=task.task_id,
            tenant_id=task.actor.tenant_id,
            action_type=action_type,
            payload_digest=self.digest(payload),
            requested_by=task.actor.actor_id,
            status="pending",
            expires_at=expires_at,
            created_at=created_at,
        )
        self.db.execute(
            "INSERT INTO specialist_approvals(approval_id,task_id,tenant_id,action_type,payload_digest,"
            "requested_by,status,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                approval.approval_id,
                approval.task_id,
                approval.tenant_id,
                approval.action_type,
                approval.payload_digest,
                approval.requested_by,
                approval.status,
                approval.expires_at,
                approval.created_at,
            ),
        )
        return approval

    def list_approvals(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM specialist_approvals WHERE tenant_id=? AND status='pending' "
            "ORDER BY created_at DESC",
            (tenant_id,),
        )
        return [dict(row) for row in rows]

    def decide_approval(self, tenant_id: str, approval_id: str, actor: Actor, approved: bool, reason: str) -> bool:
        row = self.db.query_one(
            "SELECT * FROM specialist_approvals WHERE tenant_id=? AND approval_id=?", (tenant_id, approval_id)
        )
        if row is None or row["status"] != "pending":
            return False
        if row["requested_by"] == actor.actor_id:
            raise ValueError("approval requester cannot approve their own action")
        if datetime.fromisoformat(str(row["expires_at"])) <= datetime.now(UTC):
            self.db.execute("UPDATE specialist_approvals SET status='expired' WHERE approval_id=?", (approval_id,))
            return False
        self.db.execute(
            "UPDATE specialist_approvals SET status=?,decided_by=?,decision_reason=? WHERE approval_id=?",
            ("approved" if approved else "rejected", actor.actor_id, reason[:2000], approval_id),
        )
        return True

    def audit(self, tenant_id: str, actor_id: str, event_type: str, outcome: str, **extra: Any) -> dict[str, Any]:
        """Persist and return a normalized event for real-time consumers."""
        event = {
            "event_id": new_id("sp_audit"),
            "task_id": str(extra.get("task_id", "")),
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "domain": str(extra.get("domain", "")),
            "event_type": event_type,
            "outcome": outcome,
            "correlation_id": str(extra.get("correlation_id") or new_id("corr")),
            "detail_json": extra.get("detail", {}),
            "occurred_at": self.now(),
        }
        self.db.execute(
            "INSERT INTO specialist_audit(event_id,task_id,tenant_id,actor_id,domain,event_type,outcome,"
            "correlation_id,detail_json,occurred_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                event["event_id"],
                event["task_id"],
                event["tenant_id"],
                event["actor_id"],
                event["domain"],
                event["event_type"],
                event["outcome"],
                event["correlation_id"],
                json.dumps(event["detail_json"], ensure_ascii=False),
                event["occurred_at"],
            ),
        )
        return event

    def recent_audit(self, tenant_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM specialist_audit WHERE tenant_id=? ORDER BY occurred_at DESC LIMIT ?",
            (tenant_id, max(1, min(int(limit), 250))),
        )
        result = []
        for row in rows:
            item = dict(row)
            item["detail_json"] = json.loads(item["detail_json"])
            result.append(item)
        return result
