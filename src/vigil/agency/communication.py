"""Communication Steward for governed, low-noise proactive messaging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from vigil.agency.models import (
    CommunicationClass,
    CommunicationContract,
    CommunicationObligation,
    ObligationStatus,
)
from vigil.agency.store import AgencyStore
from vigil.agent.models import new_domain_id, stable_digest


class CommunicationSteward:
    """Creates message obligations; it never sends directly to a channel."""

    def __init__(self, *, store: AgencyStore, enabled: bool = False) -> None:
        self.store = store
        self.enabled = enabled

    def propose(
        self,
        *,
        engagement_id: str,
        contract_id: str,
        communication_class: CommunicationClass,
        context_key: str,
        text: str,
        urgent: bool = False,
        due_at: str | None = None,
        follow_up_of: str | None = None,
        initiative_proposal_id: str | None = None,
    ) -> CommunicationObligation | None:
        """Return a durable obligation only when silence is not safer.

        The created record uses a stable content digest/idempotency key.  Calling
        this method repeatedly with the same meaningful update is intentionally
        idempotent and cannot create message spam.
        """
        if not self.enabled or self.store.autonomy_paused("local-owner") or not text.strip():
            return None
        contract = self.store.communication_contract(contract_id)
        if contract is None or not self._allows(contract, communication_class, urgent):
            return None
        if self._in_quiet_hours(contract) and not (urgent and contract.urgent_bypass):
            due_at = due_at or self._end_of_quiet_hours(contract)
        if self._recent_duplicate(contract, engagement_id, communication_class, text):
            return None
        if follow_up_of is not None:
            existing = self.store.obligations(engagement_id)
            count = sum(
                1 for item in existing
                if item.follow_up_of == follow_up_of and item.status in {ObligationStatus.PENDING, ObligationStatus.SENT}
            )
            if count >= contract.follow_up_limit:
                return None
        content_digest = stable_digest({"class": communication_class.value, "text": text.strip()})
        key = stable_digest(
            {
                "engagement_id": engagement_id, "contract_id": contract.id,
                "context_key": context_key, "content": content_digest, "follow_up_of": follow_up_of,
            }
        )
        obligation = CommunicationObligation(
            id=new_domain_id("cob"), engagement_id=engagement_id, contract_id=contract.id,
            communication_class=communication_class, context_key=context_key, content_digest=content_digest,
            content=text.strip(), initiative_proposal_id=initiative_proposal_id,
            due_at=due_at, follow_up_of=follow_up_of,
            follow_up_count=1 if follow_up_of else 0, delivery_idempotency_key=key,
        )
        return self.store.create_communication_obligation(obligation)

    def can_deliver(self, obligation: CommunicationObligation, *, urgent: bool = False) -> bool:
        contract = self.store.communication_contract(obligation.contract_id)
        if contract is None or obligation.status is not ObligationStatus.PENDING:
            return False
        if obligation.due_at:
            try:
                due = datetime.fromisoformat(obligation.due_at.replace("Z", "+00:00"))
            except ValueError:
                return False
            if due > datetime.now(UTC):
                return False
        return self._allows(contract, obligation.communication_class, urgent) and (
            not self._in_quiet_hours(contract) or (urgent and contract.urgent_bypass)
        )

    def record_delivery(self, obligation_id: str, *, delivered: bool | None) -> None:
        # An unknown transport outcome must remain unknown.  It must never be
        # converted into a failed delivery that is safe to resend.
        status = (
            ObligationStatus.SENT if delivered is True
            else ObligationStatus.OUTCOME_UNKNOWN if delivered is None
            else ObligationStatus.PENDING
        )
        self.store.set_obligation_status(obligation_id, status)

    def cancel_on_user_reply(self, context_key: str) -> int:
        return self.store.cancel_followups_for_context(context_key)

    @staticmethod
    def _allows(contract: CommunicationContract, cls: CommunicationClass, urgent: bool) -> bool:
        if not contract.enabled or contract.initiative == "silent":
            return False
        if cls.value not in contract.allowed_content:
            return False
        if contract.initiative == "responses_only" and cls not in {
            CommunicationClass.DIRECT_RESPONSE, CommunicationClass.BLOCKING_QUESTION
        }:
            return False
        return not (
            contract.initiative == "milestones_and_blockers"
            and cls in {CommunicationClass.OPTIONAL_SUGGESTION, CommunicationClass.FOLLOW_UP}
            and not urgent
        )

    @staticmethod
    def _in_quiet_hours(contract: CommunicationContract) -> bool:
        try:
            local = datetime.now(ZoneInfo(contract.timezone))
        except Exception:  # noqa: BLE001 - an invalid operator timezone fails closed
            return True
        current = local.hour * 60 + local.minute
        start_h, start_m = (int(value) for value in contract.quiet_hours_start.split(":"))
        end_h, end_m = (int(value) for value in contract.quiet_hours_end.split(":"))
        start, end = start_h * 60 + start_m, end_h * 60 + end_m
        if start == end:
            return False
        return start <= current < end if start < end else current >= start or current < end

    @staticmethod
    def _end_of_quiet_hours(contract: CommunicationContract) -> str:
        zone = ZoneInfo(contract.timezone)
        local = datetime.now(zone)
        hour, minute = (int(value) for value in contract.quiet_hours_end.split(":"))
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        return target.astimezone(UTC).isoformat()

    def _recent_duplicate(
        self,
        contract: CommunicationContract,
        engagement_id: str,
        communication_class: CommunicationClass,
        text: str,
    ) -> bool:
        digest = stable_digest({"class": communication_class.value, "text": text.strip()})
        now = datetime.now(UTC)
        for obligation in self.store.obligations(engagement_id):
            if obligation.contract_id != contract.id or obligation.content_digest != digest:
                continue
            if obligation.status in {ObligationStatus.PENDING, ObligationStatus.OUTCOME_UNKNOWN}:
                return True
            if obligation.sent_at:
                try:
                    sent_at = datetime.fromisoformat(obligation.sent_at.replace("Z", "+00:00"))
                except ValueError:
                    return True
                if sent_at + timedelta(minutes=contract.minimum_update_interval_minutes) > now:
                    return True
        return False
