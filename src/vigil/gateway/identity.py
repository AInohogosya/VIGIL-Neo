"""Identity model (Section 18): platform users map to unified identities.

Cross-platform linking REQUIRES the completed 5-step challenge flow:
1. user claims a link from platform A
2. VIGIL issues a single-use challenge token on platform A
3. user presents the token on platform B
4. VIGIL verifies validity, freshness, single-use
5. VIGIL records the link with an audit entry; both sides notified

No code path may merge identities without a completed flow — enforced by verification.
"""

from __future__ import annotations

from typing import Any

from vigil.common.errors import GovernanceViolationError
from vigil.common.log import get_logger
from vigil.common.memorydb import MemoryStore

log = get_logger("identity")


class IdentityService:
    def __init__(self, memory: MemoryStore, notify: Any = None) -> None:
        self.memory = memory
        self.notify = notify  # callable (platform, external_id, message)

    async def claim(self, from_platform: str, external_id: str, reply_to: Any = None) -> str:
        """Step 1+2: issue a single-use challenge token on platform A."""
        token = self.memory.issue_challenge(from_platform, self._unify_id(external_id))
        if self.notify:
            await self.notify(from_platform, external_id, f"Your VIGIL link token: {token}")
        log.info("identity claim issued for %s", from_platform)
        return token

    async def verify(self, token: str, on_platform: str, external_id: str) -> str:
        """Step 3+4+5: present token on platform B, link both identities."""
        row = self.memory.verify_challenge(token)
        if row is None:
            raise GovernanceViolationError("challenge token invalid, expired, or already used")
        canonical = f"{row['from_platform']}:{row['from_external_id']}"
        identity_id = self.memory.ensure_identity(canonical)
        self.memory.ensure_identity(f"{on_platform}:{self._unify_id(external_id)}")
        self.memory.link_channel(identity_id, on_platform, self._unify_id(external_id), "")
        self.memory.audit(
            "identity:verify", "link", canonical, f"linked {on_platform}:{external_id}"
        )
        if self.notify:
            await self.notify(
                row["from_platform"],
                row["from_external_id"],
                "Identity link verified on the other side.",
            )
            await self.notify(
                on_platform, external_id, "Identity link verified. Both sides are you."
            )
        return identity_id

    def resolve(self, channel: str, external_id: str) -> str | None:
        """Resolve a platform handle to a canonical identity id (no merging)."""
        row = self.memory.identity_by_link(channel, self._unify_id(external_id))
        if row:
            return row["id"]
        canonical = f"{channel}:{self._unify_id(external_id)}"
        return self.memory.ensure_identity(canonical, "")

    @staticmethod
    def _unify_id(value: str) -> str:
        return str(value).strip().lower()
