"""VIGIL CUI — keyboard-first terminal interface (Sections 0.2, 23, 26, 27).

The interface is a chat with a live vitals sidebar:

- talk in the composer and VIGIL replies asynchronously;
- ``/help``, ``/status``, ``/models``, ``/provider``, ``/approvals``,
  ``/sidebar``, ``/clear``, ``/quit`` work as slash commands;
- ``ctrl+k`` opens the command palette; ``ctrl+p``/``ctrl+m`` pick the
  provider and model; ``ctrl+b`` toggles the sidebar; ``ctrl+a`` lists
  pending HIGH/CRITICAL act approvals.

All state is loaded from the Demesne — a restarted CUI recovers the
conversation and the interior state (vitals, bindings, ticks).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from rich.markup import escape
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    Static,
)

from vigil import __version__
from vigil.common.log import get_logger
from vigil.cui.approvals import ApprovalCenter

log = get_logger("cui")

PRODUCT = "VIGIL"

MAX_CHAT_LINES = 2000


class PromptInput(Input):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Let the app-level bindings (ctrl+k palette, ctrl+a approvals) win
        # over the input's built-in editing shortcuts.
        self._bindings.key_to_bindings.pop("ctrl+a", None)
        self._bindings.key_to_bindings.pop("ctrl+k", None)


PALETTE_COMMANDS: list[tuple[str, str]] = [
 ("help", "show keybindings and slash commands"),
 ("status", "show vitals and bindings"),
  ("models", "model picker"),
  ("provider", "provider picker"),
  ("thinking", "set LLM thinking level"),
 ("approvals", "show pending approvals"),
 ("engagements", "show durable engagement state"),
 ("autonomy", "show autonomous engagement activation state"),
 ("mode", "set permission mode (policy/auto/god)"),
 ("tools", "grant or deny VIGIL tool access"),
 ("web", "open the shared localhost dashboard"),
 ("theater", "show live core telemetry"),
 ("activity", "show recent event log"),
 ("settings", "show shared operator settings"),
 ("sidebar", "toggle sidebar"),
 ("clear", "clear the chat"),
 ("quit", "leave VIGIL"),
]


def _bar(value: float, width: int = 8) -> str:
    """A compact 8-cell progress bar for the vitals sidebar."""
    value = max(0.0, min(1.0, float(value)))
    filled = int(round(value * width))
    return "█" * filled + "░" * (width - filled)


def render_headless_frame(columns: int = 80, lines: int = 24) -> list[str]:
    width = max(columns, 16)
    height = max(lines, 6)
    status = " | ".join(
        [
            PRODUCT,
            "phase=idle",
            "cortex=-/-",
            "mood=-",
            "ticks=0",
        ]
    )
    border = "═" * width
    frame = [border, status[:width].ljust(width), border]
    frame.append("ctrl+k commands · /help for help".ljust(width))
    frame.append("─" * width)
    while len(frame) < height:
        frame.append("·" * width)
    return frame[:height]


class StatusBar(Static):
    def render_state(self, state: dict[str, Any]) -> None:
        warnings = state.get("warnings") or []
        if not isinstance(warnings, (list, tuple)):
            warnings = [warnings]
        phase = state.get("phase", "idle")
        if state.get("busy"):
            phase = "thinking"
        parts = [
            PRODUCT,
            f"phase={phase}",
            f"cortex={state.get('provider', '-')}/{state.get('model', '-')}",
            f"mood={(state.get('vitals') or {}).get('mood', '-')}",
            f"ticks={state.get('ticks', 0)}",
        ]
        if state.get("permission_mode"):
            parts.append(f"perm={state.get('permission_mode')}")
        if warnings:
            parts.append(f"warnings={len(warnings)}")
        self.update(" | ".join(parts))


class HelpModal(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(id="help"):
            yield Label("VIGIL help")
            yield Static("just type — VIGIL is always listening")
            yield Static("")
            yield Static("[b]keybindings[/b]")
            yield Static("ctrl+k  command palette")
            yield Static("ctrl+p  provider picker")
            yield Static("ctrl+m  model picker")
            yield Static("ctrl+g  permission mode")
            yield Static("ctrl+b  toggle sidebar")
            yield Static("ctrl+a  pending approvals")
            yield Static("ctrl+w  open shared localhost dashboard")
            yield Static("ctrl+t/l/s  Theater / Activity / Settings")
            yield Static("escape  close / interrupt")
            yield Static("")
            yield Static("[b]slash commands[/b]")
            yield Static("/help /status /models /provider /thinking /approvals /engagements")
            yield Static("/engagement <pause|resume|cancel> <id> · /autonomy <status|pause|resume>")
            yield Static("/mode /tools /sidebar /clear /quit")
            yield Static("/web /theater /activity /settings")

    def action_dismiss_modal(self) -> None:
        self.app.pop_screen()


class CommandPalette(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    def __init__(self) -> None:
        super().__init__()
        self._filter_lock = asyncio.Lock()
        self._rows: list[tuple[ListItem, str]] = []
        self._labels: list[str] = []
        for name, description in PALETTE_COMMANDS:
            label = f"{name} — {description}"
            self._rows.append((ListItem(Static(label)), name))
            self._labels.append(label)
        self._by_item = {item: name for item, name in self._rows}
        self._visible: list[ListItem] = [item for item, _ in self._rows]

    def compose(self) -> ComposeResult:
        with Vertical(id="palette"):
            yield Label("Command palette")
            yield PromptInput(placeholder="command…", id="palette-input")
            yield ListView(*[item for item, _ in self._rows], id="palette-list")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    async def on_input_changed(self, event: Input.Changed) -> None:
        query = event.input.value.lower()
        list_view = self.query_one(ListView)
        async with self._filter_lock:
            await list_view.clear()
            self._visible = []
            for (item, key), label in zip(self._rows, self._labels, strict=True):
                if query in key.lower() or query in label.lower():
                    self._visible.append(item)
                    await list_view.append(item)
            if self._visible:
                list_view.index = 0

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._visible:
            self._invoke(self._by_item[self._visible[0]])
            return
        query = event.input.value.strip().lower()
        for name, _ in PALETTE_COMMANDS:
            if query == name:
                self._invoke(name)
                return

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        name = self._by_item.get(event.item)
        if name is not None:
            self._invoke(name)

    def _invoke(self, name: str) -> None:
        self.app.pop_screen()
        action = getattr(self.app, f"action_{name}", None)
        if action is None:
            return
        result = action()
        if asyncio.iscoroutine(result):
            with contextlib.suppress(RuntimeError):
                asyncio.create_task(result)

    def action_dismiss_modal(self) -> None:
        self.app.pop_screen()


class PickerModal(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    def __init__(
        self,
        title: str,
        options: list[tuple[str, str]],
        on_pick: Callable[[str], None],
    ) -> None:
        super().__init__()
        self._title = title
        self._on_pick = on_pick
        self._filter_lock = asyncio.Lock()
        self._rows: list[tuple[ListItem, str]] = []
        self._labels: list[str] = []
        for key, label in options:
            row = f"{key} — {label}"
            self._rows.append((ListItem(Static(row)), key))
            self._labels.append(row)
        self._by_item = {item: key for item, key in self._rows}
        self._visible: list[ListItem] = [item for item, _ in self._rows]

    def compose(self) -> ComposeResult:
        with Vertical(id="picker"):
            yield Label(self._title)
            yield PromptInput(placeholder="filter…", id="picker-input")
            yield ListView(*[item for item, _ in self._rows], id="picker-list")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    async def on_input_changed(self, event: Input.Changed) -> None:
        query = event.input.value.lower()
        list_view = self.query_one(ListView)
        async with self._filter_lock:
            await list_view.clear()
            self._visible = []
            for (item, key), label in zip(self._rows, self._labels, strict=True):
                if query in key.lower() or query in label.lower():
                    self._visible.append(item)
                    await list_view.append(item)
            if self._visible:
                list_view.index = 0

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._visible:
            self._pick(self._by_item[self._visible[0]])

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        key = self._by_item.get(event.item)
        if key is not None:
            self._pick(key)

    def _pick(self, key: str) -> None:
        self.app.pop_screen()
        self._on_pick(key)

    def action_dismiss_modal(self) -> None:
        self.app.pop_screen()


class ToolsModal(ModalScreen):
    """Multi-select picker for tool access permissions."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    def __init__(
        self,
        catalog: list[dict[str, Any]],
        enabled: set[str],
        on_apply: Callable[[list[str]], None],
    ) -> None:
        super().__init__()
        self._catalog = list(catalog)
        self._enabled = set(enabled)
        self._on_apply = on_apply

    def compose(self) -> ComposeResult:
        from vigil.executor.tools import GROUP_LABELS

        with Vertical(id="tools-modal"):
            yield Label("Tool access permissions")
            yield Static(
                "grant or deny VIGIL access to each tool — denied tools are refused outright",
                markup=False,
            )
            last_group = None
            granted = 0
            for tool in self._catalog:
                tool_type = str(tool.get("type", ""))
                group = str(tool.get("group", ""))
                if group != last_group:
                    last_group = group
                    yield Static(
                        GROUP_LABELS.get(group, group).upper(),
                        classes="tools-group-head",
                        markup=False,
                    )
                tool_id = f"tool-{tool_type}"
                label = "{label} — {description}".format(
                    label=tool.get("label", tool_type),
                    description=tool.get("description", ""),
                )
                value = tool_type in self._enabled
                if value:
                    granted += 1
                yield Checkbox(
                    label=label,
                    value=value,
                    id=tool_id,
                )
            yield Static(
                f"access granted: {granted} of {len(self._catalog)}",
                classes="tools-count",
                markup=False,
            )
            with Horizontal():
                yield Button("Apply", id="apply-tools", variant="primary")
                yield Button("Cancel", id="cancel-tools", variant="error")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "apply-tools":
            enabled = [
                str(tool.get("type", ""))
                for tool in self._catalog
                if self.query_one(f"#tool-{tool.get('type', '')}", Checkbox).value
            ]
            self.app.pop_screen()
            self._on_apply(enabled)
        elif event.button.id == "cancel-tools":
            self.app.pop_screen()

    def action_dismiss_modal(self) -> None:
        self.app.pop_screen()


class ApprovalsModal(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    def __init__(
        self,
        pending: list[dict[str, Any]],
        on_decide: Callable[[str, bool], None],
    ) -> None:
        super().__init__()
        self._pending = pending
        self._on_decide = on_decide

    def compose(self) -> ComposeResult:
        with Vertical(id="approvals"):
            yield Label(f"Pending approvals ({len(self._pending)})")
            yield Static(
                "VIGIL waits for your decision on these HIGH/CRITICAL acts.",
                markup=False,
            )
            for item in self._pending:
                risk = str(item.get("risk", "low"))
                act_type = str(item.get("act_type", "unknown"))
                reason = str(item.get("reason", ""))
                yield Static(f"• {act_type} [{risk}]: {reason}", markup=False)
                params = item.get("params") or {}
                if params:
                    yield Static(
                        "    " + "  ".join(f"{k}={v}" for k, v in params.items()),
                        markup=False,
                    )
            with Horizontal():
                yield Button("Approve", id="approve", variant="success")
                yield Button("Deny", id="deny", variant="error")

    def on_mount(self) -> None:
        self.query_one(Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id not in ("approve", "deny"):
            return
        self.app.pop_screen()
        for item in self._pending:
            self._on_decide(str(item.get("proposal_id", "")), event.button.id == "approve")

    def action_dismiss_modal(self) -> None:
        note = getattr(self.app, "_note_approvals_dismissed", None)
        if callable(note):
            note()
        self.app.pop_screen()


class CuiApp(App):
    TITLE = PRODUCT
    SUB_TITLE = "persistent cognitive architecture"

    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("ctrl+k", "palette", "Command palette"),
        Binding("ctrl+p", "provider_picker", "Provider picker"),
        Binding("ctrl+m", "model_picker", "Model picker"),
        Binding("ctrl+g", "mode", "Permission mode"),
        Binding("ctrl+b", "toggle_sidebar", "Toggle sidebar"),
        Binding("ctrl+a", "approvals", "Approvals"),
        Binding("ctrl+w", "web", "Open localhost"),
        Binding("ctrl+t", "theater", "Theater"),
        Binding("ctrl+l", "activity", "Activity"),
        Binding("ctrl+s", "settings", "Settings"),
        Binding("ctrl+space", "toggle_pause", "Pause or resume VIGIL"),
        Binding("escape", "dismiss", "Close / Interrupt"),
    ]

    CSS = """
    Screen { layout: vertical; }
    #statusbar { height: 1; padding: 0 1; background: $panel; color: $text; }
    #stage { height: 1fr; }
    #main { width: 1fr; height: 1fr; }
    #sidebar { display: none; width: 40; padding: 1 2; background: $panel; border: round $primary; }
    #sidebar.visible { display: block; }
    #chat { height: 1fr; padding: 0 1; border: round $primary; overflow-y: auto; }
    #composer { height: 3; }
    #tools-modal { padding: 1 2; }
    #tools-modal .tools-group-head { text-style: bold; color: $primary; margin: 1 0; }
    #tools-modal .tools-count { color: $text-muted; margin-top: 1; }
    """

    def __init__(
        self,
        *,
        runtime: Any = None,
        state_loader: Callable[[], dict[str, Any]] | None = None,
        message_loader: Callable[[], list[Any]] | None = None,
        transcript_loader: Callable[[], list[Any]] | None = None,
        approval_loader: Callable[[], list[dict[str, Any]]] | None = None,
        approval_decider: Callable[[str, bool], None] | None = None,
        poll: float = 1.0,
    ) -> None:
        super().__init__()
        self.runtime = runtime
        self._state_loader = state_loader if state_loader is not None else (lambda: {})
        self._message_loader = message_loader if message_loader is not None else (lambda: [])
        self._transcript_loader = (
            transcript_loader if transcript_loader is not None else (lambda: [])
        )
        self._approval_loader = approval_loader
        self._approval_decider = approval_decider
        self._poll_seconds = poll
        self._state: dict[str, Any] = {}
        self._chat_lines: list[tuple[str, str, str]] = []
        # Approvals auto-open on refresh; after an escape-dismiss we cool down
        # so the same pending set does not snap back instantly (the operator
        # can reopen with ctrl+a whenever ready).
        self._approvals_snapshot: tuple[str, ...] = ()
        self._approvals_dismissed_at: float = 0.0

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StatusBar(id="statusbar")
        with Horizontal(id="stage"):
            yield Static("", id="sidebar")
            with Vertical(id="main"):
                yield Static("", id="chat", markup=True)
                yield PromptInput(placeholder="talk to VIGIL…  (type /help)", id="composer")
        yield Footer()

    def on_mount(self) -> None:
        self._load_transcript()
        self._append_to_chat(
            {"kind": "system", "text": f"{PRODUCT} {__version__} — say hello, or press ctrl+k for commands"}
        )
        if self._poll_seconds > 0:
            self.set_interval(self._poll_seconds, self.refresh_status)
        self.refresh_status()
        if getattr(self.runtime, "start_loop", None) is not None:
            self.run_worker(self.runtime.start_loop(), group="core", exclusive=True)

    # --- loading -----------------------------------------------------------
    def _load_transcript(self) -> None:
        try:
            history = list(self._transcript_loader() or [])
        except Exception:  # noqa: BLE001 - a transcript failure must never block startup
            history = []
        for msg in history:
            if isinstance(msg, dict):
                self._append_to_chat(msg)

    def refresh_status(self) -> None:
        try:
            self._state = self._state_loader() or {}
        except Exception:
            self._state = {}
        with contextlib.suppress(Exception):  # noqa: BLE001 - UI refresh must never crash
            self.query_one("#statusbar", StatusBar).render_state(self._state)
        with contextlib.suppress(Exception):
            self.query_one("#sidebar", Static).update(self._render_sidebar(self._state))
        for msg in self._message_loader() or []:
            if isinstance(msg, dict):
                self._append_to_chat(msg)
        self._maybe_open_approvals()

    # --- sidebar ------------------------------------------------------------
    def _render_sidebar(self, state: dict[str, Any]) -> str:
        vitals = state.get("vitals") or {}
        lines: list[str] = ["[b]VITALS[/b]"]
        for key, label in (
            ("arousal", "arousal"),
            ("fatigue", "fatigue"),
            ("sleep_pressure", "sleep"),
        ):
            value = float(vitals.get(key, 0.0) or 0.0)
            lines.append(f"{label:<10} {_bar(value)} {value:.0%}")
        lines.append(f"{'mood':<10} {vitals.get('mood', '-')}")
        lines.append(f"{'obsession':<10} {'yes' if vitals.get('obsession_active') else 'no'}")
        lines.append("")
        lines.append("[b]BINDINGS[/b]")
        for purpose, binding in (state.get("purposes") or {}).items():
            lines.append(f"{purpose:<10} {binding}")
        lines.append("")
        lines.append("[b]SESSION[/b]")
        lines.append(f"{'ticks':<10} {state.get('ticks', 0)}")
        lines.append(f"{'loom':<10} {state.get('loom', 0)}")
        lines.append(f"{'demesne':<10} {str(state.get('demesne', '-'))}")
        if state.get("permission_mode"):
            lines.append(f"{'perm':<10} {state.get('permission_mode')}")
        lines.append("")
        lines.append("[dim]ctrl+k — commands[/dim]")
        return "\n".join(lines)

    # --- chat ---------------------------------------------------------------
    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "composer":
            return
        text = event.input.value
        event.input.value = ""
        if not text.strip():
            return
        if text.startswith("/") and self._handle_slash(text):
            return
        self._append_to_chat({"kind": "user", "text": text})
        runtime = self.runtime
        if runtime is not None and hasattr(runtime, "cui_input"):
            runtime.cui_input(text)

    def _handle_slash(self, text: str) -> bool:
        cmd = text.split()[0].lower()
        if cmd == "/help":
            self.action_help()
        elif cmd == "/status":
            self.action_status()
        elif cmd == "/pause":
            self.action_pause()
        elif cmd == "/resume":
            self.action_resume()
        elif cmd == "/models":
            self.action_model_picker()
        elif cmd == "/provider":
            self.action_provider_picker()
        elif cmd == "/thinking":
            self.action_thinking()
        elif cmd == "/approvals":
            self.action_approvals()
        elif cmd == "/engagements":
            self.action_engagements()
        elif cmd == "/engagement":
            parts = text.split(maxsplit=2)
            if len(parts) < 3:
                self._append_to_chat({"kind": "system", "text": "usage: /engagement <pause|resume|cancel> <id>"})
            else:
                self._engagement_control(parts[1].lower(), parts[2])
        elif cmd == "/autonomy":
            parts = text.split(maxsplit=1)
            self._autonomy_control(parts[1].lower() if len(parts) == 2 else "status")
        elif cmd == "/mode":
            self.action_mode()
        elif cmd == "/tools":
            self.action_tools()
        elif cmd == "/web":
            self.action_web()
        elif cmd == "/theater":
            self.action_theater()
        elif cmd == "/activity":
            self.action_activity()
        elif cmd == "/settings":
            self.action_settings()
        elif cmd == "/sidebar":
            self.action_toggle_sidebar()
        elif cmd == "/clear":
            self.action_clear()
        elif cmd == "/quit":
            self.exit()
        else:
            self._append_to_chat(
                {"kind": "system", "text": "unknown  try /help"}
            )
        return True

    def _append_to_chat(self, msg: dict[str, Any]) -> None:
        when = datetime.now().strftime("%H:%M:%S")
        kind = str(msg.get("kind", "system"))
        text = str(msg.get("text", ""))
        self._chat_lines.append((when, kind, text))
        if len(self._chat_lines) > MAX_CHAT_LINES:
            del self._chat_lines[: len(self._chat_lines) - MAX_CHAT_LINES]
        self._render_chat()

    def _render_chat(self) -> None:
        chat = self.query_one("#chat", Static)
        rendered = [self._render_line(when, kind, text) for when, kind, text in self._chat_lines]
        chat.update("\n".join(rendered))
        chat.scroll_end(animate=False)

    @staticmethod
    def _render_line(when: str, kind: str, text: str) -> str:
        esc = escape(text)
        if kind == "user":
            return f"[bold][$primary]{when} » {esc}[/$primary][/bold]"
        if kind == "vigil":
            return f"[$success]{when} VIGIL:[/$success] {esc}"
        if kind == "act":
            return f"[$warning]{when} [{esc}][/$warning]"
        return f"[$text-muted]{when} • {esc}[/$text-muted]"

    # --- approvals -----------------------------------------------------------
    def _maybe_open_approvals(self) -> None:
        if self._approval_loader is None or self._approval_decider is None:
            return
        if len(self.screen_stack) > 1:
            return
        try:
            pending = list(self._approval_loader() or [])
        except Exception:  # noqa: BLE001
            return
        if not pending:
            self._approvals_snapshot = ()
            return
        ids = tuple(sorted(str(p.get("proposal_id", "")) for p in pending))
        if ids == self._approvals_snapshot and time.monotonic() - self._approvals_dismissed_at < 30.0:
            # freshly dismissed by the operator — stay out of their way
            return
        self._approvals_snapshot = ids
        self.push_screen(ApprovalsModal(pending, self._approval_decider))

    def _set_paused(self, paused: bool) -> None:
        runtime = self.runtime
        setter = getattr(runtime, "set_paused", None) if runtime is not None else None
        if not callable(setter):
            self._append_to_chat({"kind": "system", "text": "pause control is unavailable"})
            return
        try:
            state = setter(paused)
            label = "paused" if state.get("paused") else "resumed"
            self._append_to_chat({"kind": "system", "text": f"VIGIL {label}"})
        except Exception as exc:  # noqa: BLE001
            self._append_to_chat({"kind": "system", "text": f"pause control failed: {exc}"})
        self.refresh_status()

    def action_toggle_pause(self) -> None:
        self._set_paused(not bool(self._state.get("paused", False)))

    def action_pause(self) -> None:
        self._set_paused(True)

    def action_resume(self) -> None:
        self._set_paused(False)

    def action_engagements(self) -> None:
        self._surface_report("engagement_report", "ENGAGEMENTS are unavailable")

    def _engagement_control(self, action: str, engagement_id: str) -> None:
        runtime = self.runtime
        control = getattr(runtime, "engagement_control", None) if runtime is not None else None
        if not callable(control):
            self._append_to_chat({"kind": "system", "text": "engagement control is unavailable"})
            return
        try:
            result = control(engagement_id, action)
            self._append_to_chat({"kind": "system", "text": f"engagement {result.get('id', engagement_id)} {result.get('status', action)}"})
        except Exception as exc:  # noqa: BLE001
            self._append_to_chat({"kind": "system", "text": f"engagement control failed: {exc}"})

    def action_autonomy(self) -> None:
        self._surface_report("autonomy_report", "AUTONOMY is unavailable")

    def _autonomy_control(self, action: str) -> None:
        runtime = self.runtime
        if action == "status":
            self.action_autonomy()
            return
        setter = getattr(runtime, "set_autonomy_paused", None) if runtime is not None else None
        if action not in {"pause", "resume"} or not callable(setter):
            self._append_to_chat({"kind": "system", "text": "usage: /autonomy <status|pause|resume>"})
            return
        try:
            result = setter(action == "pause")
            self._append_to_chat({"kind": "system", "text": f"autonomy {'paused' if result.get('paused') else 'resumed'}"})
        except Exception as exc:  # noqa: BLE001
            self._append_to_chat({"kind": "system", "text": f"autonomy control failed: {exc}"})

    def action_approvals(self) -> None:
        if self._approval_loader is None or self._approval_decider is None:
            return
        try:
            pending = list(self._approval_loader() or [])
        except Exception:  # noqa: BLE001
            return
        if pending:
            self.push_screen(ApprovalsModal(pending, self._approval_decider))
        else:
            self._append_to_chat({"kind": "system", "text": "no pending approvals"})

    # --- actions -------------------------------------------------------------
    def action_palette(self) -> None:
        self.push_screen(CommandPalette())

    def action_help(self) -> None:
        self.push_screen(HelpModal())

    def _surface_report(self, method: str, fallback: str) -> None:
        runtime = self.runtime
        reader = getattr(runtime, method, None)
        if not callable(reader):
            self._append_to_chat({"kind": "system", "text": fallback})
            return
        try:
            text = str(reader())
        except Exception as exc:  # noqa: BLE001 - surface errors belong in the terminal
            text = f"{fallback}: {exc}"
        self._append_to_chat({"kind": "system", "text": text})

    def action_web(self) -> None:
        runtime = self.runtime
        opener = getattr(runtime, "open_dashboard", None)
        if not callable(opener):
            self._append_to_chat({"kind": "system", "text": "localhost surface is unavailable"})
            return
        try:
            url = str(opener())
            message = f"localhost opened: {url} (shared core)"
        except Exception as exc:  # noqa: BLE001
            message = f"localhost launch failed: {exc}"
        self._append_to_chat({"kind": "system", "text": message})

    def action_theater(self) -> None:
        self._surface_report("theater_report", "THEATER is unavailable")

    def action_activity(self) -> None:
        self._surface_report("activity_report", "ACTIVITY is unavailable")

    def action_settings(self) -> None:
        self._surface_report("settings_report", "SETTINGS is unavailable")
    async def action_quit(self) -> None:
        closer = getattr(self.runtime, "close_surface", None)
        if callable(closer):
            with contextlib.suppress(Exception):
                closer()
        self.exit()

    def action_clear(self) -> None:
        self._chat_lines.clear()
        with contextlib.suppress(Exception):  # noqa: BLE001
            self.query_one("#chat", Static).update("")

    def action_status(self) -> None:
        state = self._state or {}
        vitals = state.get("vitals") or {}
        text = (
            f"cortex {state.get('provider', '-')}/{state.get('model', '-')} · "
            f"mood {vitals.get('mood', '-')} · "
            f"arousal {float(vitals.get('arousal', 0) or 0):.0%} · "
            f"fatigue {float(vitals.get('fatigue', 0) or 0):.0%} · "
            f"sleep {float(vitals.get('sleep_pressure', 0) or 0):.0%} · "
            f"{state.get('ticks', 0)} ticks"
        )
        self._append_to_chat({"kind": "system", "text": text})

    def action_provider_picker(self) -> None:
        runtime = self.runtime
        if runtime is None:
            return
        options = getattr(runtime, "provider_options", None)
        pick = getattr(runtime, "select_provider", None)
        if options is None or pick is None:
            return
        try:
            entries = self._normalize_options(options())
        except Exception:
            return
        if entries:
            self.push_screen(PickerModal("Provider picker", entries, pick))

    def action_model_picker(self) -> None:
        runtime = self.runtime
        if runtime is None:
            return
        options = getattr(runtime, "model_options", None)
        pick = getattr(runtime, "select_model", None)
        if options is None or pick is None:
            return
        self._append_to_chat({"kind": "system", "text": "fetching models…"})
        self.run_worker(
            self._fetch_and_pick(options, pick), group="picker", exclusive=True
        )

    def action_thinking(self) -> None:
        runtime = self.runtime
        if runtime is None:
            return
        options = getattr(runtime, "thinking_options", None)
        pick = getattr(runtime, "select_thinking_level", None)
        current_reader = getattr(runtime, "thinking_level", None)
        if not callable(options) or not callable(pick):
            self._append_to_chat({"kind": "system", "text": "thinking level control is unavailable"})
            return
        try:
            current = str(current_reader()) if callable(current_reader) else "?"
        except Exception:  # noqa: BLE001 - a broken reader must not block the picker
            current = "?"

        def apply(level: str) -> None:
            try:
                pick(level)
            except Exception as exc:  # noqa: BLE001 - report refusal in the chat
                self._append_to_chat({"kind": "system", "text": f"thinking level change failed: {exc}"})

        self.push_screen(PickerModal(f"LLM thinking level (current={current})", list(options()), apply))

    async def _fetch_and_pick(
        self, options: Callable[[], list[Any]], pick: Callable[[str], None]
    ) -> None:
        try:
            entries = self._normalize_options(await asyncio.to_thread(options))
        except Exception as exc:  # noqa: BLE001
            self._append_to_chat(
                {"kind": "system", "text": f"model listing failed: {exc}"}
            )
            return
        if entries:
            self.push_screen(PickerModal("Model picker", entries, pick))
        else:
            self._append_to_chat(
                {"kind": "system", "text": "no models available — check the provider key or endpoint"}
            )

    def action_mode(self) -> None:
        runtime = self.runtime
        if runtime is None:
            return
        executor = self._executor()
        if executor is None:
            self._append_to_chat({"kind": "system", "text": "no executor available"})
            return
        current = self._permission_mode(executor)
        options = [
            ("policy", "policy (default)"),
            ("auto", "auto (HIGH auto-approved)"),
            ("god", "god (all acts approved)"),
        ]

        def pick(mode: str) -> None:
            self._set_mode(mode, executor)

        self.push_screen(
            PickerModal(f"permission mode (current={current})", options, pick)
        )

    def action_tools(self) -> None:
        runtime = self.runtime
        if runtime is None:
            return
        catalog_reader = getattr(runtime, "tool_catalog", None)
        enabled_reader = getattr(runtime, "tools_enabled", None)
        applier = getattr(runtime, "set_tools", None)
        if not callable(catalog_reader) or not callable(enabled_reader) or not callable(applier):
            self._append_to_chat(
                {"kind": "system", "text": "tool access controls are unavailable"}
            )
            return
        try:
            catalog = list(catalog_reader())
            enabled = set(enabled_reader())
        except Exception as exc:  # noqa: BLE001 - a broken reader must not crash the picker
            self._append_to_chat({"kind": "system", "text": f"tool listing failed: {exc}"})
            return
        self.push_screen(ToolsModal(catalog, enabled, applier))

    def _executor(self) -> Any:
        runtime = self.runtime
        if runtime is None:
            return None
        executor = getattr(runtime, "executor", None)
        if executor is None:
            core = getattr(runtime, "core", None)
            executor = getattr(core, "executor", None) if core is not None else None
        return executor

    def _permission_mode(self, executor: Any) -> str:
        read = getattr(self.runtime, "permission_mode", None)
        if callable(read):
            try:
                return str(read())
            except Exception:  # noqa: BLE001 - a broken reader must not crash the picker
                pass
        return str(getattr(executor, "current_mode", lambda: "policy")())

    def _set_mode(self, mode: str, executor: Any) -> None:
        try:
            setter = getattr(self.runtime, "set_permission_mode", None)
            if callable(setter):
                setter(mode)
            else:
                executor.set_mode(mode)
            msg = f"permission mode set to {mode}"
        except Exception as exc:  # noqa: BLE001
            msg = f"mode change failed: {exc}"
        self._append_to_chat({"kind": "system", "text": msg})
        with contextlib.suppress(Exception):  # noqa: BLE001
            self.refresh_status()

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one("#sidebar", Static)
        if sidebar.has_class("visible"):
            sidebar.remove_class("visible")
        else:
            sidebar.add_class("visible")

    def action_dismiss(self) -> None:
        if len(self.screen_stack) > 1:
            self.pop_screen()
        else:
            self.exit()

    def _note_approvals_dismissed(self) -> None:
        """Called by the approvals modal when the operator closes it with
        escape: cool down the auto-reopen so it does not snap right back."""
        self._approvals_dismissed_at = time.monotonic()

    @staticmethod
    def _normalize_options(entries: Any) -> list[tuple[str, str]]:
        rows: list[tuple[str, str]] = []
        for entry in entries or []:
            if isinstance(entry, (tuple, list)) and len(entry) >= 2:
                rows.append((str(entry[0]), str(entry[1])))
            else:
                rows.append((str(entry), str(entry)))
        return rows


__all__ = ["ApprovalCenter", "CuiApp", "PromptInput", "render_headless_frame"]
