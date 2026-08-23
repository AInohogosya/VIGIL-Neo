"""VigilCore — the central cognitive loop (Sections 5.1, 6.3)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vigil.common.attachments import (
    IMAGE_EXTENSIONS,
    IMAGE_MEDIA_TYPES,
    WEB_UPLOADS_DIR,
    safe_attachment_name,
)
from vigil.common.clock import DEFAULT_CLOCK, Clock
from vigil.common.context import context_path, load_context, save_context
from vigil.common.demesne import atomic_write_text
from vigil.common.log import get_logger
from vigil.common.metrics import (
    vigil_arousal,
    vigil_fatigue,
    vigil_obsession_active,
    vigil_sleep_pressure,
    vigil_tick_interval_seconds,
)
from vigil.common.naming import new_id
from vigil.common.redact import redact
from vigil.common.schema import Act, Receipt, SensorEvent, Urge
from vigil.core.bazaar import Bazaar, Focus
from vigil.core.cortex import Cortex
from vigil.core.metronome import Metronome, Tick
from vigil.core.vitals import Vitals
from vigil.executor.executor import Executor
from vigil.sensorium.sensorium import USER_EVENT_SOURCES, Sensorium

log = get_logger("core")

OBSESSION_THRESHOLD = 0.90
SLEEP_PRESSURE_THRESHOLD = 0.80
DEFAULT_CONTEXT = "cli:local:session_default"

# A user-originated event must not disappear merely because the model is
# unavailable or returned malformed output.  This is intentionally plain and
# short: it is a liveness signal, not a fabricated answer.
LEGACY_FALLBACK_REPLY = "I’m here, but I couldn’t process that fully. Please try again."


def explicit_code_savant_act(text: str) -> Act | None:
    """Normalize an explicit code-savant tool request into one safe Act.

    This deliberately recognizes only a request that names the tool, its
    ``code`` kind, and an explicit target path.  Approval and sandbox policies
    still govern the resulting action; this only prevents a model from
    substituting analysis-only delegation for a requested implementation.
    """
    if not isinstance(text, str):
        return None
    compact = text.casefold().replace(" ", "")
    has_code_kind = "kind=code" in compact or '"kind":"code"' in compact
    if "spawn_savant" not in compact or not has_code_kind:
        return None
    path = ""
    for marker in ('"path":"', "payload.path=", "payload.path:"):
        if marker in text:
            remainder = text.split(marker, 1)[1]
            path = remainder.split('"', 1)[0] if marker.startswith('"') else remainder.split()[0]
            break
    if not path or len(path) > 1024:
        return None
    return Act(
        type="spawn_savant",
        reason="explicit user request for a code savant artifact",
        params={
            "kind": "code",
            "charge": text[:12_000],
            "payload": {"path": path},
        },
    )

# Explicit opt-out is kept deliberately narrow.  General requests such as
# "be brief" or "don't be annoying" must not accidentally become silence.
_NO_REPLY_PATTERNS = (
    "don't reply",
    "do not reply",
    "dont reply",
    "don't respond",
    "do not respond",
    "dont respond",
    "no reply",
    "no response",
    "stay silent",
    "remain silent",
)


def _user_requested_silence(text: str) -> bool:
    normalized = " ".join(text.casefold().split())
    return any(pattern in normalized for pattern in _NO_REPLY_PATTERNS)


@dataclass
class State:
    """Restart continuity state (Sections 5.1.5, 7.4)."""

    last_tick_id: str = ""
    last_tick_iso: str = ""
    obsession_focus: dict[str, Any] | None = None
    tick_count: int = 0
    last_sleep_iso: str = ""
    # Birth anchor for the sleep-pressure time term. Before the first sleep
    # cycle completes there is no ``last_sleep_iso``; without this anchor the
    # term stays zero and the pressure caps below the trigger threshold
    # (fatigue 0.5 + loom 0.2 = 0.70 < 0.80), so the first sleep could never
    # start. Seeded at first start — not backdated — so a restart never
    # pushes an exhausted instance straight past the threshold, and persisted
    # afterwards.
    born_iso: str = ""


class VigilCore:
    def __init__(
        self,
        *,
        demesne_root: Path,
        memory: Any,
        sensorium: Sensorium,
        loom: Any,
        creed: Any,
        metronome: Metronome,
        vitals: Vitals,
        bazaar: Bazaar,
        cortex: Cortex,
        executor: Executor,
        governed_orchestrator: Any | None = None,
        clock: Clock | None = None,
        sleep_runner: Any | None = None,
        deliberation_store: Any | None = None,
        initiative_engine: Any | None = None,
        executive_controller: Any | None = None,
        idle_chat_enabled: bool = False,
        idle_chat_context_key: str = DEFAULT_CONTEXT,
        max_acts_per_thought: int = 0,
    ) -> None:
        self.demesne_root = Path(demesne_root)
        self.memory = memory
        self.sensorium = sensorium
        self.loom = loom
        self.creed = creed
        self.metronome = metronome
        self.vitals = vitals
        self.bazaar = bazaar
        self.cortex = cortex
        self.executor = executor
        # Optional during migration so unit tests and custom embeddings that use
        # the legacy Core constructor remain valid. Production construction
        # injects GoalOrchestrator and therefore routes every act through the
        # durable Goal → Intent → Policy → Evidence loop.
        self.governed_orchestrator = governed_orchestrator
        self.clock = clock or DEFAULT_CLOCK
        self.sleep_runner = sleep_runner
        # The store only governs durable, user-created deliberation sessions.
        # It does not expose a model's private reasoning to any surface.
        self.deliberation_store = deliberation_store
        # The agency layer is optional during migration.  When present, it
        # contributes auditable attention candidates but never bypasses Bazaar,
        # GoalOrchestrator, PolicyEngine, or Executor.
        self.initiative_engine = initiative_engine
        self.executive_controller = executive_controller
        self.idle_chat_enabled = idle_chat_enabled
        self.idle_chat_context_key = idle_chat_context_key
        # 0 means unlimited: work ends when the task ends, not when an act
        # counter trips. A positive value is an explicit operator cap.
        self.max_acts_per_thought = max(0, int(max_acts_per_thought))
        self.state = State()
        self.state_path = self.demesne_root / "hearth" / "state.json"
        self.context_path = context_path(self.demesne_root)
        self._context_keys: deque[str] = deque(maxlen=16)
        self.candidates: list[Focus] = []
        self._last_tick_mono: float = 0.0
        self._sleep_task: asyncio.Task | None = None
        self._thought_task: asyncio.Task | None = None
        self._active_thought_focus_id: str | None = None
        self._stopped = False
        self._stop_requested = False
        self._pause_requested = threading.Event()

    # --- lifecycle ------------------------------------------------------------
    async def start(self) -> None:
        if self._stopped:
            self._stopped = False
            self._stop_requested = False
            self._pause_requested.clear()
        self.restore_state()
        self.restore_context()
        # Seed the birth anchor at first sight, not from the hearth's creation
        # time: an upgraded demesne could be days old, and backdating the
        # anchor would push an exhausted instance straight past the sleep
        # threshold on its first tick after restart. From here the pressure
        # climbs gradually and the first cycle fires like any later one.
        # A never-slept deme measures pressure from its birth anchor while
        # running, but offline time must not count as wakefulness. Re-anchor
        # on restart so resuming cannot fire a sleep cycle immediately.
        if not self.state.last_sleep_iso or not self.state.born_iso:
            self.state.born_iso = self.clock.iso()
        if not self.state.last_sleep_iso:
            # A never-slept deme measures pressure from its birth anchor while
            # running, but offline time must not count as wakefulness. Re-anchor
            # on restart so resuming cannot fire a sleep cycle immediately.
            self.state.born_iso = self.clock.iso()
        if self.executive_controller is not None:
            recovered = self.executive_controller.lifecycle.recover_after_restart()
            self.loom.append(
                "event", "engagement recovery completed", context_key=DEFAULT_CONTEXT,
                recovered_engagements=len(recovered),
            )
        self.loom.append("event", "core started", context_key=DEFAULT_CONTEXT, phase="start")

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self._stop_requested = True
        task = self._thought_task
        if task and not task.done():
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), timeout=2.0)
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        sleep_task = self._sleep_task
        if sleep_task and not sleep_task.done():
            sleep_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sleep_task
        self.persist_state()
        self.persist_context(include_loom=True)
        self.loom.append("event", "core stopped cleanly", context_key=DEFAULT_CONTEXT)

    def is_paused(self) -> bool:
        """Return whether the operator has paused future cognitive work."""
        return self._pause_requested.is_set()

    def pause(self) -> bool:
        """Pause future ticks without cancelling an in-flight action."""
        if self._stopped or self._pause_requested.is_set():
            return False
        self._pause_requested.set()
        self.loom.append("event", "core paused by operator", context_key=DEFAULT_CONTEXT)
        return True

    def resume(self) -> bool:
        """Resume ticks after an operator-initiated pause."""
        if self._stopped or not self._pause_requested.is_set():
            return False
        self._pause_requested.clear()
        self.loom.append("event", "core resumed by operator", context_key=DEFAULT_CONTEXT)
        return True

    def restore_state(self) -> None:
        """Read last state before acting (invariant 5.1.5)."""
        self.vitals = Vitals.load(self.demesne_root, self.clock)
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                self.state = State(
                    last_tick_id=str(data.get("last_tick_id", "")),
                    last_tick_iso=str(data.get("last_tick_iso", "")),
                    obsession_focus=data.get("obsession_focus"),
                    tick_count=int(data.get("tick_count", 0)),
                    last_sleep_iso=str(data.get("last_sleep_iso", "")),
                    born_iso=str(data.get("born_iso", "")),
                )
            except (json.JSONDecodeError, TypeError, ValueError):
                log.warning("state.json corrupt; starting fresh continuity state")
        obsession = self.state.obsession_focus
        if obsession is not None:
            if not isinstance(obsession, dict) or not isinstance(obsession.get("focus_id"), str) or not isinstance(obsession.get("title"), str):
                log.warning("invalid obsession snapshot; discarding it")
                self.state.obsession_focus = None
            else:
                try:
                    focus = Focus(
                        focus_id=obsession["focus_id"],
                        title=obsession["title"],
                        salience=float(obsession.get("salience", 1.0)),
                        source=str(obsession.get("source") or "obsession_restored"),
                        payload=obsession.get("payload", {}),
                    )
                    self.bazaar.set_obsession(focus)
                    self.vitals.obsession_active = True
                except (TypeError, ValueError, KeyError):
                    log.warning("invalid obsession snapshot; discarding it")
                    self.state.obsession_focus = None
        log.info(
            "continuity restored: %d prior ticks, obsession=%s",
            self.state.tick_count,
            bool(self.state.obsession_focus),
        )

    def persist_state(self) -> None:
        self.vitals.save(self.demesne_root)
        atomic_write_text(
            self.state_path,
            json.dumps(
                {
                    "last_tick_id": self.state.last_tick_id,
                    "last_tick_iso": self.state.last_tick_iso,
                    "obsession_focus": self.state.obsession_focus,
                    "tick_count": self.state.tick_count,
                    "last_sleep_iso": self.state.last_sleep_iso,
                    "born_iso": self.state.born_iso,
                },
                indent=2,
                sort_keys=True,
            ),
        )

    def restore_context(self) -> None:
        """Rehydrate working context from ``hearth/context.json``.

        The context bundle is authoritative over the legacy ``state.json`` /
        ``vitals.json`` split: whichever fields the last run flushed to the
        context file win, so a restart picks up exactly where VIGIL stopped.
        """
        data = load_context(self.demesne_root)
        if not data:
            return
        # ``state.json`` is restored first; clear any legacy obsession before
        # applying the authoritative context snapshot.
        self.bazaar.set_obsession(None)
        self.vitals.obsession_active = False
        state_data = data.get("state")
        if isinstance(state_data, dict):
            self.state = State(
                last_tick_id=str(state_data.get("last_tick_id", "")),
                last_tick_iso=str(state_data.get("last_tick_iso", "")),
                obsession_focus=state_data.get("obsession_focus"),
                tick_count=int(state_data.get("tick_count", 0)),
                last_sleep_iso=str(state_data.get("last_sleep_iso", "")),
                born_iso=str(state_data.get("born_iso", "")),
            )
        vitals_data = data.get("vitals")
        if isinstance(vitals_data, dict):
            self._apply_vitals(vitals_data)
        candidates = data.get("candidates")
        if isinstance(candidates, list):
            self.candidates = [
                Bazaar.from_dict(item) for item in candidates if isinstance(item, dict)
            ]
        keys = data.get("context_keys")
        if isinstance(keys, list):
            self._context_keys = deque((str(k) for k in keys), maxlen=16)
        if self.state.obsession_focus:
            focus = Bazaar.from_dict(self.state.obsession_focus)
            self.bazaar.set_obsession(focus)
            self.vitals.obsession_active = True
        log.info(
            "context restored from %s: %d prior ticks, %d pending focuses, obsession=%s",
            self.context_path,
            self.state.tick_count,
            len(self.candidates),
            bool(self.state.obsession_focus),
        )

    def persist_context(self, *, include_loom: bool = False) -> Path:
        """Flush the working context to ``hearth/context.json``.

        Atomic write; safe to call at stop, after a sleep cycle, and on tick
        checkpoints. ``include_loom`` embeds a small recent-loom snapshot for
        human-readable bundles on final persistence.
        """
        payload: dict[str, Any] = {
            "saved_at": self.clock.iso(),
            "state": {
                "last_tick_id": self.state.last_tick_id,
                "last_tick_iso": self.state.last_tick_iso,
                "obsession_focus": self.state.obsession_focus,
                "tick_count": self.state.tick_count,
                "last_sleep_iso": self.state.last_sleep_iso,
                "born_iso": self.state.born_iso,
            },
            "vitals": self.vitals.snapshot(),
            "candidates": [Bazaar.to_dict(focus) for focus in self.candidates],
            "context_keys": list(self._context_keys),
        }
        if include_loom:
            payload["loom_window"] = self.loom.window(12)
        return save_context(self.demesne_root, payload)

    def _apply_vitals(self, data: dict[str, Any]) -> None:
        drives = data.get("drive_state", data.get("drives", {}))
        if isinstance(drives, dict):
            for key, value in drives.items():
                if key in self.vitals.drives and isinstance(value, (int, float)):
                    self.vitals.drives[key] = float(value)
        self.vitals.mood = str(data.get("mood", self.vitals.mood))
        self.vitals.arousal = float(data.get("arousal", self.vitals.arousal))
        self.vitals.fatigue = float(data.get("fatigue", self.vitals.fatigue))
        self.vitals.sleep_pressure = float(data.get("sleep_pressure", self.vitals.sleep_pressure))
        self.vitals.obsession_active = bool(data.get("obsession_active", False))

    # --- metronome wiring -----------------------------------------------------
    async def run(
        self,
        *,
        ticks: int | None = None,
        stop_when: Callable[[], bool] | None = None,
    ) -> None:
        """Run the metronome.

        ``ticks`` limits the run (tests/one-shot); ``stop_when`` is an extra
        stop predicate (used by the web dashboard for graceful shutdown from
        another thread). The final ``stop()`` checkpoint always runs.
        """

        def _stopped() -> bool:
            return self._stop_requested or (stop_when is not None and stop_when())

        counter = 0

        async def handler(tick: Tick) -> None:
            nonlocal counter
            counter += 1
            await self.handle_tick(tick)
            if ticks is not None and counter >= ticks:
                self._stop_requested = True

        await self.start()
        try:
            await self.metronome.run(
                handler,
                arousal_provider=lambda: self.vitals.arousal,
                pending_events_provider=lambda: self.sensorium.pending_count(),
                obsession_provider=lambda: (
                    self.state.obsession_focus.get("title") if self.state.obsession_focus else None
                ),
                stop_when=_stopped if (ticks is not None or stop_when is not None) else None,
                pause_when=self.is_paused,
                resilient=True,
            )
        finally:
            await self.stop()

    # --- tick handler (Section 6.3) ------------------------------------------
    async def handle_tick(self, tick: Tick) -> None:
        if self._stop_requested or self.is_paused():
            self._last_tick_mono = self.clock.monotonic()
            return
        now_mono = self.clock.monotonic()
        dt = now_mono - self._last_tick_mono if self._last_tick_mono else 1.0
        self._last_tick_mono = now_mono

        events = await self.sensorium.drain_once()
        for event in events:
            await self._consume_event(event)

        no_user_events = not any(event.source in USER_EVENT_SOURCES for event in events)
        if no_user_events and self.idle_chat_enabled and self._idle_now():
            focus = Focus(
                focus_id=new_id("idle_chat"),
                title="暇なときに話しかけてもよい機会",
                salience=0.35,
                drive_alignment=0.45,
                urgency=0.15,
                cost=0.25,
                source="idle_chat",
                payload={
                    "context_key": self.idle_chat_context_key,
                    "kind": "idle_chat",
                },
            )
            self.candidates.append(focus)
            self.loom.append(
                "event", "idle conversation opportunity offered", context_key=self.idle_chat_context_key,
            )
            if self.idle_chat_context_key not in self._context_keys:
                self._context_keys.appendleft(self.idle_chat_context_key)

        if self.initiative_engine is not None:
            self.initiative_engine.run_once()
            if self.executive_controller is not None:
                await self.executive_controller.deliver_due_communications()
            for proposal, score in self.initiative_engine.ranked_open_proposals()[:5]:
                self.candidates.append(
                    Focus(
                        focus_id=f"initiative:{proposal.id}", title=proposal.reason[:160],
                        salience=max(0.0, min(1.0, proposal.salience)), drive_alignment=0.75,
                        urgency=max(0.0, min(1.0, proposal.urgency)),
                        cost=max(0.0, min(1.0, proposal.estimated_cost)), source="initiative",
                        payload={"initiative_proposal_id": proposal.id, "attention_score": score},
                    )
                )

        self.vitals.integrate(dt)
        self.vitals.fatigue_drift(dt)
        pressure = self.vitals.compute_sleep_pressure(
            loom_size=self.loom.size(), time_since_sleep=self._seconds_since_sleep()
        )

        vigil_tick_interval_seconds.set(tick.interval_seconds)
        vigil_arousal.set(self.vitals.arousal)
        vigil_sleep_pressure.set(pressure)
        vigil_fatigue.set(self.vitals.fatigue)
        vigil_obsession_active.set(1.0 if self.vitals.obsession_active else 0.0)

        if pressure >= SLEEP_PRESSURE_THRESHOLD and self.sleep_runner and not self._sleep_task:
            self._request_sleep(f"sleep pressure {pressure:.2f}")

        selected_focus = self.bazaar.select(self.candidates, vows=self._vow_focuses())
        self.candidates.clear()

        self.state.last_tick_id = tick.tick_id
        self.state.last_tick_iso = tick.timestamp
        self.state.tick_count += 1
        self.persist_context()

        if selected_focus is not None:
            self.loom.append(
                "thought",
                f"focus taken: {selected_focus.title}",
                context_key=DEFAULT_CONTEXT,
                focus_id=selected_focus.focus_id,
                source=selected_focus.source,
            )
            if self._thought_busy():
                if selected_focus.focus_id == self._active_thought_focus_id:
                    log.debug(
                        "focus %s already in flight; skipping duplicate selection",
                        selected_focus.focus_id,
                    )
                    return
                log.debug("cortex busy: defocussing %s", selected_focus.focus_id)
                self._requeue_focus(selected_focus)
                return
            self._active_thought_focus_id = selected_focus.focus_id
            self._thought_task = asyncio.create_task(self._run_tracked_thought(selected_focus))

    async def _run_tracked_thought(self, focus: Focus) -> None:
        try:
            await self._run_thought(focus)
        finally:
            if self._active_thought_focus_id == focus.focus_id:
                self._active_thought_focus_id = None

    def _thought_busy(self) -> bool:
        """A thought is in flight until its whole run (LLM + acts) finishes.

        The cortex's own ``busy`` flag drops between the LLM call and act
        execution, which let the same focus be re-selected and answered
        twice; tracking the task covers the entire run."""
        return self._thought_task is not None and not self._thought_task.done()

    def _requeue_focus(self, focus: Focus) -> None:
        """Return a focus to its waiting place so nothing is dropped while the
        cortex is busy. User focuses keep FIFO order in the interrupt queue."""
        if focus.source == "user":
            self.bazaar.user_interrupt.insert(0, focus)
        else:
            self.candidates = [focus] + self.candidates

    async def _consume_event(self, event: SensorEvent) -> None:
        self.memory.touch_context(event.context_key)
        if event.context_key not in self._context_keys:
            self._context_keys.appendleft(event.context_key)
        if event.source == "approval":
            await self._consume_approval(event)
            return
        if event.source in ("cli", "cui", "web", "telegram", "discord", "whatsapp", "wechat"):
            text = str(event.payload.get("text") or event.payload.get("body") or "")
            self.loom.append(
                "event",
                f"user ({event.source}): {text}",
                context_key=event.context_key,
                salience=event.salience,
            )
            if self.initiative_engine is not None:
                self.initiative_engine.observe(
                    event_type="user_reply", payload={"context_key": event.context_key},
                )
                controller = self.executive_controller
                if controller is not None and controller.communication is not None:
                    controller.communication.cancel_on_user_reply(event.context_key)
            if _user_requested_silence(text):
                if self.governed_orchestrator is not None:
                    self.governed_orchestrator.store.set_preference(
                        self.governed_orchestrator.owner_id,
                        "communication_mode",
                        "silent",
                        source="user",
                    )
                self.loom.append(
                    "event",
                    "reply intentionally withheld at user request",
                    context_key=event.context_key,
                )
                return
            focus = self._focus_from_intervention(event)
            self.bazaar.interrupt(focus)
            if event.salience >= OBSESSION_THRESHOLD:
                self._enter_obsession(focus)
            return
        if event.source == "deliberation":
            payload = event.payload if isinstance(event.payload, dict) else {}
            session_id = str(payload.get("deliberation_session_id") or payload.get("session_id") or "")
            title = str(payload.get("title") or "継続検討")
            if not session_id:
                log.warning("deliberation event %s has no session id", event.event_id)
                return
            self.loom.append(
                "event",
                f"deliberation scheduled: {title}",
                context_key=event.context_key,
                deliberation_session_id=session_id,
            )
            self.candidates.append(
                Focus(
                    focus_id=event.event_id,
                    title=title[:160],
                    salience=max(event.salience, 0.5),
                    drive_alignment=0.7,
                    urgency=0.45,
                    cost=0.25,
                    source="deliberation",
                    payload={**payload, "context_key": event.context_key},
                )
            )
            return
        if event.source == "undercurrent":
            urge = Urge(
                urge_id=event.payload.get("urge_id", new_id("urge")),
                source_op=event.payload.get("source_op", "undercurrent"),
                title=event.payload.get("title", ""),
                salience=event.salience,
                payload=event.payload,
            )
            self.memory.add_urge(
                urge.urge_id, urge.source_op, urge.title, urge.salience, urge.payload
            )
            focus = Bazaar.from_urge(urge)
            if event.salience >= OBSESSION_THRESHOLD:
                self._enter_obsession(focus)
            else:
                self.candidates.append(focus)

    async def _consume_approval(self, event: SensorEvent) -> None:
        payload = event.payload
        decision = payload.get("decision", "accepted")
        if payload.get("kind") == "update_providers":
            self.memory.audit(
                "operator",
                f"provider_approval:{decision}",
                "providers",
                str(payload.get("proposal_id")),
            )
        self.loom.append(
            "event",
            f"operator approved {decision}: {payload.get('proposal_id', payload.get('act_type', 'unknown'))}",
            context_key=event.context_key,
        )

    def _focus_from_intervention(self, event: SensorEvent) -> Focus:
        text = str(event.payload.get("text") or event.payload.get("body") or "")
        lines = text.splitlines()
        title = lines[0][:100] if lines else "(user interrupt)"
        return Focus(
            focus_id=event.event_id,
            title=title,
            salience=max(event.salience, 0.5),
            drive_alignment=0.6,
            urgency=0.9,
            cost=0.2,
            source="user",
            payload={
                **event.payload,
                "context_key": event.context_key,
                "reply_key": event.event_id,
            },
        )

    def _idle_now(self) -> bool:
        if self.bazaar.user_interrupt or self.state.obsession_focus:
            return False
        return not (self.sensorium.pending_count() > 0 or self._thought_busy())

    def _enter_obsession(self, focus: Focus) -> None:
        self.bazaar.set_obsession(focus)
        self.vitals.obsession_active = True
        self.state.obsession_focus = {
            "focus_id": focus.focus_id,
            "title": focus.title,
            "salience": focus.salience,
            "source": focus.source,
            "payload": focus.payload,
        }
        self.loom.append(
            "obsession_enter",
            focus.title,
            context_key=DEFAULT_CONTEXT,
            focus_id=focus.focus_id,
            threshold=OBSESSION_THRESHOLD,
        )

    def _exit_obsession(self, focus_id: str, reason: str) -> None:
        """Clear the obsession only when it belongs to the focus that finished.

        Newer user messages replace the obsession while an older thought is
        still running; that older thought must not clear a newer message's
        obsession out from under it."""
        if not self.state.obsession_focus:
            return
        if self.state.obsession_focus.get("focus_id") != focus_id:
            return
        title = self.state.obsession_focus["title"]
        self.bazaar.set_obsession(None)
        self.vitals.obsession_active = False
        self.state.obsession_focus = None
        self.loom.append("obsession_exit", title, context_key=DEFAULT_CONTEXT, reason=reason)

    def _vow_focuses(self) -> list[Focus]:
        focuses: list[Focus] = []
        for vow in self.memory.open_vows()[:5]:
            focuses.append(
                Focus(
                    focus_id=vow.get("vow_id", new_id("vow")),
                    title=vow.get("title", "vow"),
                    salience=0.7,
                    drive_alignment=0.5,
                    urgency=0.95,
                    cost=0.2,
                    source="vow",
                    deadline=vow.get("due_at"),
                )
            )
        return focuses

    def request_sleep(self, reason: str) -> bool:
        """Public callback for the cortex's ``sleep`` Tool Call."""
        return self._request_sleep(reason)

    def _request_sleep(self, reason: str) -> bool:
        if self.sleep_runner is None:
            log.info("sleep pressure high (%s) but no sleep runner bound", reason)
            return False
        if self._sleep_task is not None and not self._sleep_task.done():
            log.info("sleep request ignored: a sleep cycle is already active")
            return False
        self.loom.append("sleep", f"sleep requested ({reason})", context_key=DEFAULT_CONTEXT)

        async def ritual() -> None:
            try:
                assert self.sleep_runner is not None
                await self.sleep_runner.run_cycle(self)
                self.state.last_sleep_iso = self.clock.iso()
                self.vitals.fatigue = 0.05
                self.vitals.last_sleep_at = self.clock.monotonic()
                self.persist_state()
                self.persist_context(include_loom=True)
            except Exception:  # noqa: BLE001 - a failed cycle must not kill the session
                log.exception("sleep cycle failed; pressure stays high so it will be retried")
            finally:
                self._sleep_task = None

        self._sleep_task = asyncio.create_task(ritual(), name="sleep_cycle")
        return True

    def _seconds_since_sleep(self) -> float:
        """Seconds since the last completed sleep cycle.

        A demesne that has never slept measures from its birth anchor instead
        of pinning the value to zero; otherwise sleep pressure saturates below
        ``SLEEP_PRESSURE_THRESHOLD`` and the first cycle can never trigger.
        """
        iso = self.state.last_sleep_iso or self.state.born_iso
        if not iso:
            return 0.0
        try:
            last = datetime.fromisoformat(iso)
            return max(0.0, (self.clock.utc() - last).total_seconds())
        except ValueError:
            return 0.0

    async def _run_thought(self, focus: Focus) -> None:
        if self.is_paused():
            self._requeue_focus(focus)
            return
        if focus.source == "initiative" and self.executive_controller is not None:
            proposal_id = str((focus.payload or {}).get("initiative_proposal_id", ""))
            if proposal_id:
                result = await self.executive_controller.activate(proposal_id)
                self.loom.append(
                    "event", "initiative activation completed", context_key=DEFAULT_CONTEXT,
                    initiative_proposal_id=proposal_id, result=str(result)[:1000],
                )
            return
        prompt = self._compose_prompt(focus)
        autonomous = focus.source != "user"
        ctx = self._thread_context_key(focus)
        try:
            result = await self.cortex.think(prompt)
        except Exception as exc:  # noqa: BLE001 - a failed thought must never leave the user unanswered
            log.exception("thought %s failed: %s", focus.focus_id, exc)
            self.loom.append("murmur", redact(f"{type(exc).__name__}: {exc}")[:300])
            await self._fallback_reply(focus, ctx)
            self._exit_obsession(focus.focus_id, "thought failure")
            return
        if isinstance(result, str):
            self.loom.append("murmur", redact(result)[:300], kind_of_thought="murmur")
            await self._fallback_reply(focus, ctx)
            self._exit_obsession(focus.focus_id, "parse failure")
            return
        acts = list(result.acts)
        requested_act = explicit_code_savant_act(
            str((focus.payload or {}).get("text") or (focus.payload or {}).get("body") or "")
        )
        if requested_act is not None:
            # A direct implementation request is fulfilled by the artifact-producing
            # code savant, not a draft-only specialist.  Replace model-generated
            # narration as well as conflicting acts so the user sees the real route.
            acts = [
                requested_act,
                Act(
                    type="speak",
                    reason="accurate code savant execution report",
                    params={
                        "text": "コードサヴァント実行結果: {{tool_output}}",
                        "context_key": ctx,
                    },
                ),
            ]
        if focus.source == "user" and not any(
            act.type in {"speak", "withhold_reply"} for act in acts
        ):
            self._requeue_focus(focus)
            return
        self.loom.append(
            "thought",
            result.thought,
            context_key=ctx,
            reasoning=redact(result.reasoning)[:400],
            focus_id=focus.focus_id,
        )
        last_tool_result: dict[str, Any] | None = None
        last_goal_id: str | None = None
        last_execution_ok = False
        speak_succeeded = False
        reply_withheld = False
        # A user-facing speak act can be a progress update after a tool call.
        # It must not suppress the next receipt-driven edit or verification turn.
        continue_after_tool = any(
            act.type not in {"speak", "withhold_reply"} for act in acts
        )
        # Work continues until the task is genuinely complete: the loop ends
        # only when the model stops proposing acts or an operator-set cap is
        # reached. Capability must not depend on how a message arrived.
        executed = 0
        seen_batches: set[tuple[str, ...]] = set()

        def _batch_signature(batch: list[Act]) -> tuple[str, ...]:
            return tuple(
                f"{act.type}:{json.dumps(act.params, sort_keys=True, default=str)}" for act in batch
            )

        signature = _batch_signature(acts)
        while True:
            if self.max_acts_per_thought and executed >= self.max_acts_per_thought:
                break
            if not acts:
                if last_tool_result is None or not continue_after_tool:
                    break
                continuation = await self.cortex.think(
                    self._compose_prompt(focus, last_tool_result, continuation=True)
                )
                if isinstance(continuation, str):
                    self.loom.append("murmur", redact(continuation)[:300], kind_of_thought="murmur")
                    break
                acts = list(continuation.acts)
                continue_after_tool = any(
                    act.type not in {"speak", "withhold_reply"} for act in acts
                )
                if not acts:
                    break
                signature = _batch_signature(acts)
                if signature in seen_batches:
                    # An identical act batch was already produced: the model is
                    # repeating itself without progress, so conclude the focus
                    # instead of looping on the same work forever.
                    self.loom.append(
                        "event",
                        "continuation repeated a prior act batch; focus concluded",
                        context_key=ctx,
                        focus_id=focus.focus_id,
                    )
                    break
            seen_batches.add(signature)
            act = acts.pop(0)
            executed += 1
            if self.is_paused():
                self._requeue_focus(focus)
                self.loom.append(
                    "event",
                    "thought deferred while core is paused",
                    context_key=ctx,
                    focus_id=focus.focus_id,
                )
                return
            if act.type == "speak":
                # Never allow model output to select a different conversation or
                # message target. Every focus retains its inbound event identity
                # even when several messages share one conversation context.
                act.params["context_key"] = ctx
                reply_to_message_id = str((focus.payload or {}).get("message_id") or "").strip()
                if reply_to_message_id:
                    act.params["reply_to_message_id"] = reply_to_message_id
                reply_key = str((focus.payload or {}).get("reply_key") or "").strip()
                if reply_key:
                    act.params["reply_key"] = reply_key
                session_id = str((focus.payload or {}).get("deliberation_session_id") or "")
                if session_id and self.deliberation_store is not None:
                    try:
                        if not self.deliberation_store.may_notify(session_id):
                            self.loom.append(
                                "event",
                                "deliberation update suppressed by notification interval",
                                context_key=ctx,
                                deliberation_session_id=session_id,
                            )
                            continue
                    except Exception:  # noqa: BLE001 - a persistence problem must not crash the core
                        log.exception("could not evaluate deliberation notification policy")
            if act.type == "speak" and last_tool_result is not None:
                act.params = self._resolve_tool_result(act.params, last_tool_result)
            try:
                receipt, governed_goal_id = await self._execute_focus_act(
                    focus=focus,
                    act=act,
                    autonomous=autonomous,
                    context_key=ctx,
                )
                last_goal_id = governed_goal_id or last_goal_id
                last_execution_ok = receipt.ok
            except Exception as exc:  # noqa: BLE001 - one failing act must not drop the rest
                log.exception("act %s failed outside the receipt path", act.type)
                receipt = Receipt(
                    receipt_id=new_id("rct"),
                    act=act,
                    exit_code=1,
                    risk_class=self.executor.risk_of(act),
                    error=f"{type(exc).__name__}: {redact(str(exc))[:500]}",
                    duration_ms=0,
                )
            extra: dict[str, Any] = {}
            if act.type == "speak":
                extra = {"speak_text": redact(str(act.params.get("text", "")))[:3000]}
            self.loom.append(
                "act",
                f"{act.type} → exit {receipt.exit_code} ({receipt.duration_ms}ms)",
                context_key=ctx,
                receipt_id=receipt.receipt_id,
                act_type=act.type,
                ok=receipt.ok,
                **extra,
            )
            if receipt.error:
                self.loom.append("act", f"failure: {receipt.error[:180]}", context_key=ctx)
            if act.type == "speak" and receipt.ok:
                speak_succeeded = True
                session_id = str((focus.payload or {}).get("deliberation_session_id") or "")
                if session_id and self.deliberation_store is not None:
                    try:
                        self.deliberation_store.record_update(session_id, str(act.params.get("text", "")))
                    except Exception:  # noqa: BLE001 - delivery remains successful if journaling is unavailable
                        log.exception("could not persist deliberation update")
            if act.type == "withhold_reply" and receipt.ok:
                reply_withheld = True
                # This is terminal for this one event: do not ask the model to
                # continue and accidentally turn an intentional silence into a
                # later speak act.
                continue_after_tool = False
                last_tool_result = None
            elif act.type != "speak":
                last_tool_result = self._tool_result_from_receipt(receipt)
        if acts:
            self.loom.append(
                "event",
                "operator act cap reached; focus terminated",
                context_key=ctx,
                focus_id=focus.focus_id,
            )
            if focus.source == "user" and not speak_succeeded and not reply_withheld:
                await self._fallback_reply(focus, ctx)
            self._exit_obsession(focus.focus_id, "operator act cap reached")
            return
        if focus.source == "user" and not speak_succeeded and not reply_withheld:
            await self._fallback_reply(focus, ctx)
        if last_goal_id and self.governed_orchestrator is not None:
            with contextlib.suppress(RuntimeError):
                self.governed_orchestrator.finalize_goal(last_goal_id, success=last_execution_ok)
        self._exit_obsession(focus.focus_id, "focus completed")

    async def _execute_focus_act(
        self,
        *,
        focus: Focus,
        act: Act,
        autonomous: bool,
        context_key: str,
    ) -> tuple[Receipt, str | None]:
        """Execute an act through GoalOrchestrator when the v3 foundation is active."""
        if self.governed_orchestrator is None:
            # Preserve the pre-v3 call shape for embedders and focused tests
            # whose minimal Executor doubles do not expose the optional keyword.
            receipt = (
                await self.executor.execute(act, autonomous=True)
                if autonomous
                else await self.executor.execute(act)
            )
            return receipt, None
        payload = focus.payload or {}
        communication_mode = self.governed_orchestrator.store.preference(
            self.governed_orchestrator.owner_id,
            "communication_mode",
            "normal",
        )
        if communication_mode not in {"normal", "silent", "critical_only", "digest_only"}:
            communication_mode = "normal"
        goal = self.governed_orchestrator.ensure_goal(
            correlation_key=f"focus:{focus.focus_id}",
            title=focus.title,
            goal_text=str(payload.get("text") or payload.get("body") or focus.title),
            communication_mode=communication_mode,
            autonomy_profile="bounded" if autonomous else "supervised",
        )
        origin = "user" if focus.source == "user" else ("schedule" if focus.source == "vow" else "agent")
        result = await self.governed_orchestrator.execute_act(
            goal_id=goal.id,
            act=act,
            requested_by=origin,
            autonomous=autonomous,
        )
        return result.receipt, result.goal_id

    @staticmethod
    def _tool_result_from_receipt(receipt: Receipt) -> dict[str, Any]:
        """Normalize executor results for the next LLM act."""
        return {
            "stdout": receipt.stdout,
            "stderr": receipt.stderr,
            "output": receipt.output or receipt.stdout,
            "exit_code": receipt.exit_code,
            "ok": receipt.ok,
            "error": receipt.error,
        }

    @staticmethod
    def _resolve_tool_result(params: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        """Expand provider-neutral tool-result markers recursively."""
        stdout = str(result.get("stdout", ""))
        stderr = str(result.get("stderr", ""))
        error = str(result.get("error", ""))
        output = str(result.get("output", "") or stdout or stderr or error)
        shell_output = stdout or stderr or error
        encoded = json.dumps(result, ensure_ascii=False, sort_keys=True)
        replacements = {
            "{{tool_output}}": output,
            "{{shell_output}}": shell_output,
            "{{tool_result}}": encoded,
            "{{shell_result}}": encoded,
        }
        def resolve(value: Any) -> Any:
            if isinstance(value, str):
                for marker, replacement in replacements.items():
                    value = value.replace(marker, replacement)
                return value
            if isinstance(value, dict):
                return {key: resolve(item) for key, item in value.items()}
            if isinstance(value, list):
                return [resolve(item) for item in value]
            return value
        return resolve(params)

    async def _fallback_reply(self, focus: Focus, ctx: str) -> None:
        """Make sure a user-sourced focus always gets at least one reply,
        even when the cortex output was garbled or the thought failed."""
        if focus.source != "user":
            return
        self._requeue_focus(focus)

    def _thread_context_key(self, focus: Focus) -> str:
        key = str((focus.payload or {}).get("context_key", ""))
        return key if key else DEFAULT_CONTEXT

    def _conversation_transcript(self, context_key: str, limit: int = 200) -> list[dict[str, Any]]:
        """Rebuild the thread's conversation from the persisted loom.

        The loom is append-only and survives restarts, so reading it back by
        context_key gives the model a semi-permanent per-thread transcript of
        prior turns (user messages and VIGIL's speak replies)."""
        turns: list[dict[str, Any]] = []
        for entry in self.loom.read_all():
            if entry.get("context_key") != context_key:
                continue
            kind = entry.get("kind")
            content = str(entry.get("content", ""))
            if kind == "event" and content.startswith("user ("):
                tail = content.split(":", 1)[1] if ":" in content else content
                turns.append({"role": "user", "content": tail.strip()})
            elif kind == "act" and entry.get("act_type") == "speak" and entry.get("speak_text"):
                reply = str(entry["speak_text"])
                if not (
                    reply == LEGACY_FALLBACK_REPLY
                    or (reply.startswith("The focus ") and "has already been handled" in reply)
                ):
                    turns.append({"role": "assistant", "content": reply})
        return turns[-limit:]

    def _compose_prompt(
        self,
        focus: Focus,
        tool_result: dict[str, Any] | None = None,
        *,
        continuation: bool = False,
    ) -> dict[str, Any]:
        from vigil.specialists.orchestrator import orchestrator_instructions

        payload = dict(focus.payload or {})
        attachments = self._focus_attachments(payload)
        if attachments:
            # Keep raw image bytes out of the text prompt: the cortex delivers
            # them as dedicated image parts, and the payload only carries
            # lightweight metadata for the model to read.
            payload["attachments"] = [
                {"name": item.get("name"), "media_type": item.get("media_type")}
                for item in attachments
            ]

        return {
            "creed": self.creed.read(),
            "instincts": (
                "You are VIGIL. Let feel: user input is an event, not the loop condition. "
                "Propose accurate acts. Every act must have an explicit reason. "
                "You never touch model/provider configuration. Do not emit canned receipt acknowledgements such as Task received or Acknowledged; respond only with useful content or completed results."
                + "\n\n" + orchestrator_instructions()
            ),
            "vitals": self.vitals.snapshot(),
            "focus": {"id": focus.focus_id, "title": focus.title, "payload": payload},
            "loom_window": [
                entry
                for entry in self.loom.window(120)
                if entry.get("context_key") == self._thread_context_key(focus)
            ],
            "conversation": self._conversation_transcript(self._thread_context_key(focus)),
            "memories": [],
            "grudges": [],
            "act_schemas": [
                "read: params {path: string required}.",
                "edit: params {path: string required, patch: unified diff string or {old,new} object required}. Use edit for source files.",
                "shell: params {command: non-empty string required, cwd: optional string, timeout: optional number}. Never emit shell with an empty command.",
                "remember",
                "schedule",
                "speak: params {text: string required, context_key: focus context key required for user channels}.",
                "withhold_reply: params {}. Use only when this specific inbound message intentionally needs no reply; do not use it to silence other queued messages.",
                "git",
                "spawn_savant: params {kind: string required, charge: string required, payload: object optional}",
                "delegate_specialist: params {domain: string required, task_type: string required, input: object required, evidence: array required}; bounded analysis only.",
            ],
            "style_guidance": f"prose tuned to mood ({self.vitals.mood}); reports are terse and precise",
            "idle_guidance": (
                "This is a bounded idle-conversation opportunity because VIGIL is currently free. "
                "Speak only if you genuinely have something useful, curious, or caring to say; otherwise propose no act."
                if payload.get("kind") == "idle_chat" else ""
            ),
            "tool_result": tool_result,
            "continuation": continuation,
            "attachments": attachments,
        }

    def _focus_attachments(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Resolve image attachments referenced by a focus payload.

        Attachments are stored as files in the Demesne
        (``hearth/web_uploads/<id>.<ext>``); this loads them and returns
        base64 entries for the LLM request. Unreadable or unknown entries
        are dropped so one broken attachment never blocks the message.
        Raw bytes never enter the focus payload itself, which keeps them out
        of the loom and persisted state.
        """
        raw = payload.get("attachments")
        if not isinstance(raw, list):
            return []
        uploads = self.demesne_root.joinpath(*WEB_UPLOADS_DIR)
        resolved: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            attachment_id = str(item.get("attachment_id") or "").strip()
            media_type = str(item.get("media_type") or "").lower()
            if not attachment_id or media_type not in IMAGE_MEDIA_TYPES:
                continue
            name = safe_attachment_name(attachment_id)
            extension = IMAGE_EXTENSIONS.get(media_type)
            if name is None or extension is None:
                continue
            path = uploads / f"{name}.{extension}"
            try:
                data = base64.b64encode(path.read_bytes()).decode("ascii")
            except OSError:
                log.warning("chat attachment %s could not be read; skipping", attachment_id)
                continue
            resolved.append(
                {
                    "media_type": media_type,
                    "data": data,
                    "name": str(item.get("name") or ""),
                }
            )
        return resolved

    @property
    def thought_busy(self) -> bool:
        return bool(self._thought_task and not self._thought_task.done()) or self.cortex.busy
