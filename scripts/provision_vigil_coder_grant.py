from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from vigil.agent.models import ApprovalMode, DelegationGrant, Effect
from vigil.agent.store import GovernanceStore
from vigil.common.memorydb import MemoryStore

DEMESNE = Path.home() / ".local" / "share" / "vigil"
WORKSPACE = (Path.home() / "Desktop" / "VIGIL Coder").resolve()
VALIDITY_HOURS = 4


def provision() -> None:
    memory = MemoryStore(DEMESNE / "memory" / "memory.db")
    store = GovernanceStore(memory)
    now = datetime.now(UTC)
    valid_until = now + timedelta(hours=VALIDITY_HOURS)
    grants = (
        DelegationGrant(
            id="operator-vigil-coder-edit-20260821",
            owner_id="local-owner",
            capability_patterns=("builtin.edit",),
            effects=(Effect.WRITE,),
            target_scope=(f"{WORKSPACE}/*",),
            visibility="private",
            max_cost=0.0,
            max_executions=120,
            valid_from=now.isoformat(),
            valid_until=valid_until.isoformat(),
            approval_mode=ApprovalMode.AUTOMATIC,
        ),
        DelegationGrant(
            id="operator-vigil-coder-shell-20260821",
            owner_id="local-owner",
            capability_patterns=("builtin.shell",),
            effects=(Effect.WRITE,),
            target_scope=(f"workspace:{WORKSPACE}",),
            visibility="private",
            max_cost=0.0,
            max_executions=80,
            valid_from=now.isoformat(),
            valid_until=valid_until.isoformat(),
            approval_mode=ApprovalMode.AUTOMATIC,
        ),
    )
    for grant in grants:
        if store.grant(grant.id) is None:
            store.create_grant(grant)
        print(f"{grant.id}: {grant.valid_until}")


if __name__ == "__main__":
    provision()
