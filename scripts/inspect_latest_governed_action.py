from __future__ import annotations

from pathlib import Path

from vigil.common.memorydb import MemoryStore


def main() -> None:
    demesne = Path.home() / ".local" / "share" / "vigil"
    memory = MemoryStore(demesne / "memory" / "memory.db")
    rows = memory.db.query(
        """
        SELECT
            i.id AS intent_id,
            i.capability_id,
            i.effect,
            i.target,
            i.grant_ref,
            i.created_at,
            p.decision,
            p.reason_codes,
            p.required_approvals,
            r.status AS run_status,
            r.exit_code
        FROM governance_intents AS i
        LEFT JOIN governance_policy_decisions AS p ON p.intent_id = i.id
        LEFT JOIN governance_tool_runs AS r ON r.intent_id = i.id
        WHERE i.capability_id IN ('builtin.shell', 'builtin.edit')
        ORDER BY i.created_at DESC
        LIMIT 5
        """
    )
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
