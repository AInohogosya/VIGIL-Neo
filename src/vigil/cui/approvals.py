"""Thread-safe approval bridge between the core loop and the CUI thread.

HIGH and CRITICAL acts are refused by the policy gate unless an operator
consents through a named channel. This module carries that consent from the
Textual UI thread to the core loop thread without coupling the two event
loops: the core thread blocks on a threading.Event until the operator
decides in the interface.
"""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import Any

from vigil.common.naming import new_id

REDACTED_PARAMS = frozenset({"patch", "command", "stdout", "output", "text"})


@dataclass
class PendingApproval:
    proposal_id: str
    act_type: str
    reason: str
    risk: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ApprovalCenter:
    """Collects HIGH/CRITICAL act approvals for operator decisions in the CUI.

    ``await_decision`` runs in the core loop thread and blocks until the UI
    thread resolves the proposal with ``decide``. Both directions are
    thread-safe; timeouts are not applied — the core simply waits, exactly as
    ``vigil run`` waits on ``typer.confirm``.
    """

    def __init__(self) -> None:
        self._pending: dict[str, PendingApproval] = {}
        self._events: dict[str, threading.Event] = {}
        self._decisions: dict[str, bool] = {}
        self._lock = threading.Lock()

    def await_decision(self, act: Any, risk: str) -> bool:
        """Block until the operator decides. Returns True to approve."""
        proposal_id = new_id("approval")
        params = dict(getattr(act, "params", {}) or {})
        for key in REDACTED_PARAMS:
            params.pop(key, None)
        pending = PendingApproval(
            proposal_id=proposal_id,
            act_type=str(getattr(act, "type", "unknown")),
            reason=str(getattr(act, "reason", "") or "")[:300],
            risk=risk,
            params={k: str(v)[:120] for k, v in params.items()},
        )
        event = threading.Event()
        with self._lock:
            self._pending[proposal_id] = pending
            self._events[proposal_id] = event
        try:
            event.wait()
            with self._lock:
                return self._decisions.pop(proposal_id, False)
        finally:
            with self._lock:
                self._pending.pop(proposal_id, None)
                self._events.pop(proposal_id, None)
                self._decisions.pop(proposal_id, None)

    def pending(self) -> list[dict[str, Any]]:
        """Snapshot of proposals awaiting a decision (UI thread)."""
        with self._lock:
            return [p.to_dict() for p in self._pending.values()]

    def decide(self, proposal_id: str, ok: bool) -> bool:
        """Resolve a pending proposal (UI thread). Returns False if stale."""
        with self._lock:
            event = self._events.get(proposal_id)
            if event is None:
                return False
            self._decisions[proposal_id] = ok
            event.set()
        return True

    def clear(self) -> None:
        """Wake every waiter with a deny; used on shutdown."""
        with self._lock:
            for event in self._events.values():
                event.set()
            self._pending.clear()
            self._events.clear()
            self._decisions.clear()
