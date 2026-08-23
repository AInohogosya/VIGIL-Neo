"""WebRuntime — the runtime and operator API behind the localhost dashboard.

This module assembles a full VIGIL core runtime (reusing the exact assembly
the CUI uses), then wires lightweight observers that translate live core
activity into ``ActivityHub`` events for the dashboard:

- ``registry.complete`` is wrapped so every LLM call becomes an
  ``llm.start`` / ``llm.end`` event (purpose, provider, model, duration).
- Phase observers around the tick stages (sensing, vitals, bazaar,
  thinking, executing, persisting) drive the visual phase strip.
- The sensorium drain is observed for per-channel inbound activity.
- The sleep pipeline is observed for dreaming overlays.
- HIGH/CRITICAL act approvals flow through an ``ApprovalCenter`` shared
  with the HTTP thread.

The ``web`` channel is a real channel (``web:local:session_default``), so
anything the CUI can do — chat, bindings, approvals, transcripts — the web
UI can do too, with consent channel ``web`` recorded in the audit.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import os
import threading
from typing import Any
from uuid import uuid4

import yaml

from vigil.common.attachments import (
    IMAGE_EXTENSIONS,
    MAX_ATTACHMENT_BYTES,
    MAX_CHAT_ATTACHMENTS,
    MAX_TOTAL_ATTACHMENT_BYTES,
    WEB_UPLOADS_DIR,
    normalize_data_url,
)
from vigil.common.config import (
    DEFAULTS,
    MAX_DISPLAY_NAME_CHARS,
    Config,
    validate_config_data,
    validate_governance,
)
from vigil.common.log import get_logger
from vigil.providers.registry import (
    supports_completion,
    supports_vision_live,
    supports_vision_sync,
)
from vigil.web.chat_history import WebChatHistory
from vigil.web.hub import ActivityHub

log = get_logger("web.runtime")


class ConfigStaleError(RuntimeError):
    """A config save was based on an older revision; applying it would
    silently revert newer operator decisions, so it is refused (HTTP 409)."""


WEB_CONTEXT = "web:local:session_default"
NON_COMPLETION_MODEL_TOKENS = (
    "embed",
    "rerank",
    "retriever",
    "reward",
    "safety",
    "guard",
    "detector",
    "parse",
    "clip",
    "vision",
    "-vl",
    "video",
    "speech",
    "translate",
    "bge",
)
MAX_WEB_CHAT_CHARS = 8_000
MAX_WEB_MESSAGE_ID_CHARS = 128


def _mint_vigil_message_id() -> str:
    """Stable identity for a VIGIL reply so dashboards can deduplicate it."""
    return f"vigil-{uuid4().hex}"


# Gateway for handling inbound webhooks
_gateway_instance: Any = None


def get_gateway() -> Any:
    global _gateway_instance
    return _gateway_instance


def set_gateway(gateway: Any) -> None:
    global _gateway_instance
    _gateway_instance = gateway


def _telegram_allowlist(cfg: Config) -> set[str]:
    """Optional chat-id allowlist from config or the environment."""
    raw = str(
        cfg.get("telegram", "allowed_chats", default="")
        or os.environ.get("VIGIL_TELEGRAM_CHATS", "")
    )
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    return ids


def _whatsapp_allowlist(cfg: Config) -> set[str]:
    """Optional phone-number allowlist from config or the environment."""
    raw = str(
        cfg.get("whatsapp", "allowed_numbers", default="")
        or os.environ.get("VIGIL_WHATSAPP_NUMBERS", "")
    )
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    return ids


def _discord_allowlist(cfg: Config) -> set[str]:
    """Optional guild/channel allowlist from config or the environment."""
    raw = str(
        cfg.get("discord", "allowed_channels", default="")
        or os.environ.get("VIGIL_DISCORD_CHANNELS", "")
    )
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    return ids


def _wechat_allowlist(cfg: Config) -> set[str]:
    """Optional user allowlist from config or the environment."""
    raw = str(
        cfg.get("wechat", "allowed_users", default="")
        or os.environ.get("VIGIL_WECHAT_USERS", "")
    )
    ids = {part.strip() for part in raw.split(",") if part.strip()}
    return ids


# Secret fields surfaced by the Settings tab. Values never leave the box:
# only presence is reported back to the browser. The LLM entries carry
# provider metadata so they still render as provider rows when the
# ai-provider-kit bridge is unavailable (e.g. no Node.js on this device).
SECRET_FIELDS: list[dict[str, Any]] = [
    {
        "key": "openai:api_key",
        "label": "OpenAI API key",
        "secret": True,
        "provider": "openai",
        "providerName": "OpenAI",
        "envVar": "OPENAI_API_KEY",
    },
    {
        "key": "anthropic:api_key",
        "label": "Anthropic API key",
        "secret": True,
        "provider": "anthropic",
        "providerName": "Anthropic",
        "envVar": "ANTHROPIC_API_KEY",
    },
    {
        "key": "nim:api_key",
        "label": "NIM API key (optional)",
        "secret": True,
        "provider": "nvidia-nim",
        "providerName": "NVIDIA NIM",
        "envVar": "NVIDIA_API_KEY",
    },
    {"key": "telegram:api_key", "label": "Telegram bot token", "secret": True},
    {"key": "whatsapp:access_token", "label": "WhatsApp access token", "secret": True},
    {"key": "whatsapp:app_secret", "label": "WhatsApp app secret", "secret": True},
    {"key": "whatsapp:phone_number_id", "label": "WhatsApp phone-number ID", "secret": False},
    {"key": "discord:api_key", "label": "Discord bot token", "secret": True},
    {"key": "discord:public_key", "label": "Discord interaction public key", "secret": True},
    {"key": "wechat:api_key", "label": "WeChat token", "secret": True},
    {"key": "wechat:access_token", "label": "WeChat API access token", "secret": True},
    {"key": "wechat:aes_key_b64", "label": "WeChat EncodingAESKey (base64)", "secret": True},
    {"key": "wechat:app_id", "label": "WeChat app ID", "secret": False},
]

_SECRET_TAGS = ("api_key", "token", "secret", "password", "aes_key")

_LANG_LABELS = {
    "en": "English",
    "zh": "中文",
    "ja": "日本語",
}

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        # chat
        "chat_placeholder": "talk to VIGIL…",
        "chat_sub": "talk to VIGIL through the dashboard",
        "chat_channel": "web channel",
        "send": "send",
        "sent_vigil": "sent to VIGIL",
        # approvals / consent
        "approval_title": "consent needed",
        "approve": "approve",
        "deny": "deny",
        "approval_toast": "VIGIL needs your approval for this action",
        "approvals_more": "+ {n} more awaiting consent",
        # sleep
        "sleep_text": "VIGIL is dreaming…",
        "sleep_click_wake": "waiting for VIGIL to wake",
        "sleep_cycle_done": "cycle complete",
        "sleep_stage_label": "stage:",
        "sleep_settling": "settling",
        "sleep_sifting": "sifting",
        "sleep_consolidation": "consolidation",
        "sleep_rem": "rem",
        "sleep_waking": "waking",
        # tabs
        "tab_theater": "Theater",
        "tab_chat": "Chat",
        "tab_vitals": "Vitals",
        "tab_activity": "Activity",
        "tab_settings": "Settings",
        # topbar
        "brand_tag": "console",
        "phase_idle": "idle",
        # connection
        "conn_live": "live",
        "conn_dead": "disconnected",
        "conn_retry": "retry now",
        "conn_banner": "connection to VIGIL lost — retrying…",
        "session_invalid_banner": "dashboard session is no longer valid — run start.sh again and reopen the URL it prints",
        "lang_en": "English",
        "lang_zh": "中文",
        "lang_ja": "日本語",
        # glosses (hover explanations for jargon)
        "g_language": "language",
        "g_theme_toggle": "toggle light / dark theme",
        "g_accent": "theme color",
        "g_close": "close",
        "g_stage_bg": "stage background",
        "g_quick": "session summary",
        "g_pending": "pending approvals",
        "g_sense": "scan channels for incoming messages",
        "g_vitals": "update internal state — mood, arousal, drives",
        "g_bazaar": "choose the tools and tasks for this beat",
        "g_think": "the cortex decides the next move",
        "g_act": "run the chosen acts (shell, speech, letters…)",
        "g_persist": "write experience into the loom (long-term memory)",
        "g_loom": "long-term memory store",
        "g_binding": "the model that runs the core loop",
        "g_drives": "internal priorities guiding behavior",
        "g_obsession": "persistent focus on an open thread",
        "g_metronome": "seconds between loop beats",
        # stage readout / stream
        "stage_loading": "waiting for status…",
        "next_beat": "next beat in",
        "ticks_word": "ticks",
        "no_events": "no events yet",
        "no_minds": "no active minds",
        "tick_collapse": "+{n} ticks",
        "quick_summary": "session summary",
        "approvals_label": "approvals",
        "sum_sandbox_none": "no overrides",
        "sum_metro": "{min}–{max}s",
        "sum_ack": "ack {v}s",
        "sum_retries": "{n} retries",
        # composer / yaml
        "composer_hint": "Enter to send · Shift+Enter for a new line",
        "attach_image": "attach image",
        "attach_unavailable": "the current model cannot read images",
        "image_too_large": "choose an image smaller than 5 MB",
        "too_many_images": "at most 4 images per message",
        "bad_image_type": "png, jpeg, webp, or gif images only",
        "yaml_warn": "Editing raw YAML overwrites the fields above. Secret values are redacted here — saving will erase them. Use the settings above unless you know exactly what you're doing.",
        "yaml_reload": "discard edits & reload",
        "adv_hint": "raw config — only for settings not covered above",
        "yaml_confirm_discard": "Discard your unsaved changes and reload the config?",
        # pipeline stages
        "stage_sense": "sense",
        "stage_vitals": "vitals",
        "stage_bazaar": "bazaar",
        "stage_think": "think",
        "stage_act": "act",
        "stage_persist": "persist",
        "hint_watching": "watching the loop…",
        "hint_thinking": "the cortex is thinking…",
        "hint_executing": "executing acts…",
        # stage backgrounds
        "bg_default": "default",
        "bg_abstract": "abstract",
        # theme color
        "accent_title": "theme color",
        "accent_custom": "custom…",
        "accent_reset": "reset to default",
        # theater panels
        "pan_channels": "channels",
        "chip_quiet": "all quiet",
        "pan_minds": "active minds",
        "busy_agents": "agents active — see below",
        "pan_stream": "stream",
        "mind_processing": "processing",
        "mind_running": "running",
        "mind_done": "done ✓",
        "mind_failed": "failed ✗",
        # chat quick panel
        "qp_title": "settings & permissions",
        "qp_pending": "pending",
        "perm_mode_label": "permission mode",
        "perm_mode_hint": "applies on click",
        "mode_policy": "policy",
        "mode_auto": "auto",
        "mode_god": "god",
        "sandbox_label": "sandbox",
        "no_network": "no network",
        "destructive": "destructive",
        "chaining": "chaining",
        "ws_escape": "ws escape",
        "apply_permissions": "apply permissions",
        "behavior_label": "behavior",
        "metro_min": "metronome min (s)",
"metro_max": "metronome max (s)",
    "retries_label": "cortex parse retries",
"ack_timeout": "ack timeout (s)",
    "apply_behavior": "apply behavior",
        "open_settings": "open full settings…",
        # vitals
        "lab_mood": "mood",
        "lab_arousal": "arousal",
        "lab_fatigue": "fatigue",
        "lab_sleep": "sleep",
        "lab_ticks": "ticks",
        "lab_loom": "loom",
        "lab_cortex": "cortex",
        "mood_hollow": "hollow",
        "mood_brooding": "brooding",
        "mood_weary": "weary",
        "mood_curious": "curious",
        "mood_focused": "focused",
        "mood_exalted": "exalted",
        "core_label": "core",
        "kv_phase": "phase",
        "kv_binding": "cortex binding",
        "kv_ticks": "ticks",
        "kv_loom": "loom entries",
        "kv_obsession": "obsession",
        "obsession_no": "no",
        "obsession_yes": "yes ✧",
        "obsession_active": "✧ obsession active",
        "drives_label": "drives",
        "vital_bars": "vital bars",
        "tick_interval": "tick interval",
        "interval_word": "interval",
        "note_arousal": "metronome beats faster when arousal is high",
        "note_fatigue": "recovers after a sleep cycle",
        "note_sleep": "at 80% VIGIL will fall asleep and dream",
        "note_interval": "seconds between metronome beats",
        # activity
        "filter_all": "all",
        "filter_channel": "channels",
        "filter_llm": "llm",
        "filter_act": "acts",
        "filter_speak": "speech",
        "filter_sleep": "sleep",
        "filter_tick": "ticks",
        "clear": "clear",
        "events_count": "events",
        "act_channel": "channel event",
        "act_llm": "llm call",
        "act_llm_end": "llm call done",
        "act_act": "act",
        "act_speak": "speech",
        "act_sleep": "sleep",
        "act_phase": "phase change",
        "act_tick": "tick",
        # activity descriptions — where, what & context (human-readable log)
        "act_phase_sense": "sensing — scanning channels for new messages",
        "act_phase_vitals": "vitals — updating mood, arousal, drives",
        "act_phase_bazaar": "bazaar — choosing tools & tasks for this beat",
        "act_phase_think": "thinking — deciding what to do next",
        "act_phase_exec": "executing",
        "act_phase_persist": "persisting — writing experience to long-term memory",
        "act_phase_idle": "idle — watching the loop",
        "beat_next": "next beat in {s}s",
        "beat_pending": "{n} event(s) waiting",
        "llm_ask": "asking {model} to {purpose}",
        "llm_done": "{purpose} replied in {s}s",
        "llm_failed": "{purpose} FAILED after {s}s",
        "prompt_given": "context given to VIGIL",
        "inbound_msg": "inbound message on {channel}",
        "replied_to": "reply sent on {channel}",
        "act_ok": "act {type} [{risk}] succeeded in {s}s",
        "act_bad": "act {type} [{risk}] FAILED — exit code {code}",
        "reason_label": "reason",
        "sleep_fell": "fell asleep",
        "sleep_lbl": "sleep stage",
        "sleep_finished": "woke up — sleep cycle complete",
        # settings
        "api_keys": "provider API keys",
        "lock_keys": "stored in OS keyring / encrypted vault — never in config",
        "messaging": "messaging apps",
        "tg_label": "Telegram allowed chat IDs (comma-separated, empty = everyone)",
        "wa_label": "WhatsApp allowed phone numbers (comma-separated, empty = everyone)",
        "dc_label": "Discord allowed channel IDs (comma-separated, empty = everyone)",
        "wc_label": "WeChat allowed user IDs (comma-separated, empty = everyone)",
        "save_allowlist": "save allowlist",
        "stored": "stored",
        "missing": "missing",
        "set_value": "set value…",
        "save": "save",
        "delete": "delete",
        "secret_backend": "secret backend:",
        "lock_session": "applies to the running session after save",
        "quiet_start": "quiet hours start",
        "quiet_end": "quiet hours end",
        "max_letters": "max daily letters",
        "social_debt": "social debt limit",
        "nim_url": "NIM base URL",
        "ack_per_channel": "pre-task acknowledgments per channel",
        "apply_behavior_settings": "apply behavior settings",
        "permissions_title": "permissions",
        "lock_live": "applies immediately — changes affect the live session",
        "sandbox_overrides": "sandbox overrides",
        "deny_network": "deny network",
        "allow_destructive": "allow destructive commands",
        "allow_chaining": "allow command chaining (&&, ||, ;)",
        "allow_escape": "allow workspace escape",
        "timeout_seconds": "timeout (seconds)",
        "advanced_config": "advanced configuration",
        "lock_redacted": "full config.yaml, redacted on read",
        "save_yaml": "save config.yaml",
        # branding (localhost display name)
        "nav_branding": "Product name",
        "nav_branding_hint": "Rename the display",
        "section_branding": "07 / BRANDING",
        "branding_title": "Product display name",
        "branding_subtitle": "Change the product name shown across this dashboard. Applies to the localhost UI only.",
        "branding_label": "display name",
        "branding_save": "save name",
        "branding_reset": "reset to VIGIL",
        "branding_saved": "display name saved ✓",
        "branding_failed": "could not save the display name ✗",
        "branding_note": "Stored in config.yaml under branding.display_name. The CUI and other surfaces keep the built-in name.",
        # status feedback
        "applying": "applying…",
        "saving": "saving…",
        "saved_ok": "saved ✓",
        "failed": "failed ✗",
        "no_config": "no config loaded ✗",
        "mode_applied": "mode → {mode} ✓",
        "config_refused": "config refused:",
        # welcome (kept for compatibility)
        "welcome_title": "Welcome to VIGIL",
        "welcome_body": "Start by entering your API key in the Settings tab, then send a message in the Chat tab.",
        "welcome_cta": "go to settings",
    },
    "zh": {
        # chat
        "chat_placeholder": "和 VIGIL 对话…",
        "chat_sub": "通过仪表盘与 VIGIL 对话",
        "chat_channel": "web 频道",
        "send": "发送",
        "sent_vigil": "已发送给 VIGIL",
        # approvals / consent
        "approval_title": "需要确认",
        "approve": "同意",
        "deny": "拒绝",
        "approval_toast": "VIGIL 需要您批准此操作",
        "approvals_more": "还有 {n} 项待确认",
        # sleep
        "sleep_text": "VIGIL 正在做梦…",
        "sleep_click_wake": "waiting for VIGIL to wake",
        "sleep_cycle_done": "睡眠周期完成",
        "sleep_stage_label": "阶段:",
        "sleep_settling": "安定中",
        "sleep_sifting": "筛选中",
        "sleep_consolidation": "整合中",
        "sleep_rem": "快速眼动",
        "sleep_waking": "醒来",
        # tabs
        "tab_theater": "剧场",
        "tab_chat": "对话",
        "tab_vitals": "状态",
        "tab_activity": "活动",
        "tab_settings": "设置",
        # topbar
        "brand_tag": "控制台",
        "phase_idle": "空闲",
        # connection
        "conn_live": "在线",
        "conn_dead": "已断开",
        "conn_retry": "立即重连",
        "conn_banner": "与 VIGIL 的连接已断开 — 正在重连…",
        "session_invalid_banner": "仪表板会话已失效 — 请重新运行 start.sh 并打开其输出的网址",
        "lang_en": "English",
        "lang_zh": "中文",
        "lang_ja": "日本語",
        # glosses
        "g_language": "语言",
        "g_theme_toggle": "切换明 / 暗主题",
        "g_accent": "主题颜色",
        "g_close": "关闭",
        "g_stage_bg": "舞台背景",
        "g_quick": "会话摘要",
        "g_pending": "待确认",
        "g_sense": "扫描频道，接收新消息",
        "g_vitals": "更新内部状态 — 情绪、活跃度、驱动力",
        "g_bazaar": "为这一拍选择工具与任务",
        "g_think": "皮层决定下一步行动",
        "g_act": "执行所选操作（shell、语音、信件…）",
        "g_persist": "将经验写入记忆库（长期记忆）",
        "g_loom": "长期记忆库",
        "g_binding": "驱动核心循环的模型",
        "g_drives": "引导行为的内部优先级",
        "g_obsession": "对未解线索的持续专注",
        "g_metronome": "循环拍之间的秒数",
        # stage readout / stream
        "stage_loading": "等待状态…",
        "next_beat": "下一拍",
        "ticks_word": "个节拍",
        "no_events": "暂无事件",
        "no_minds": "暂无活跃心智",
        "tick_collapse": "+{n} 个节拍",
        "quick_summary": "会话摘要",
        "approvals_label": "待确认",
        "sum_sandbox_none": "无覆盖",
        "sum_metro": "{min}–{max} 秒",
        "sum_ack": "确认 {v} 秒",
        "sum_retries": "{n} 次重试",
        # composer / yaml
        "composer_hint": "Enter 发送 · Shift+Enter 换行",
        "attach_image": "附加图片",
        "attach_unavailable": "当前模型不支持读取图片",
        "image_too_large": "请选择小于 5 MB 的图片",
        "too_many_images": "每条消息最多 4 张图片",
        "bad_image_type": "仅支持 png、jpeg、webp 或 gif 图片",
        "yaml_warn": "编辑原始 YAML 会覆盖上方字段。密钥在此处已脱敏 — 保存将抹除它们。除非您清楚自己在做什么，请使用上方设置。",
        "yaml_reload": "放弃修改并重新加载",
        "adv_hint": "原始配置 — 仅用于上方未覆盖的设置",
        "yaml_confirm_discard": "放弃未保存的修改并重新加载配置？",
        # pipeline stages
        "stage_sense": "感知",
        "stage_vitals": "状态",
        "stage_bazaar": "调度",
        "stage_think": "思考",
        "stage_act": "执行",
        "stage_persist": "存储",
        "hint_watching": "观察循环中…",
        "hint_thinking": "皮层正在思考…",
        "hint_executing": "正在执行操作…",
        # stage backgrounds
        "bg_default": "默认",
        "bg_abstract": "\u62bd\u8c61\u753b",
        # theme color
        "accent_title": "主题颜色",
        "accent_custom": "自定义…",
        "accent_reset": "恢复默认",
        # theater panels
        "pan_channels": "频道",
        "chip_quiet": "一切安静",
        "pan_minds": "活跃心智",
        "busy_agents": "代理正在工作 — 见下方",
        "pan_stream": "事件流",
        "mind_processing": "处理中",
        "mind_running": "运行中",
        "mind_done": "完成 ✓",
        "mind_failed": "失败 ✗",
        # chat quick panel
        "qp_title": "设置与权限",
        "qp_pending": "待处理",
        "perm_mode_label": "权限模式",
        "perm_mode_hint": "点击后生效",
        "mode_policy": "策略",
        "mode_auto": "自动",
        "mode_god": "上帝",
        "sandbox_label": "沙箱",
        "no_network": "禁用网络",
        "destructive": "破坏性",
        "chaining": "命令链",
        "ws_escape": "工作区逃逸",
        "apply_permissions": "应用权限",
        "behavior_label": "行为",
        "metro_min": "节拍器最小（秒）",
        "metro_max": "节拍器最大（秒）",
"ack_timeout": "确认超时（秒）",
    "retries_label": "皮层解析重试次数",
    "apply_behavior": "应用行为",
        "open_settings": "打开完整设置…",
        # vitals
        "lab_mood": "状态",
        "lab_arousal": "活跃度",
        "lab_fatigue": "疲劳",
        "lab_sleep": "睡意",
        "lab_ticks": "节拍",
        "lab_loom": "记忆",
        "lab_cortex": "皮层",
        "mood_hollow": "空洞",
        "mood_brooding": "沉思",
        "mood_weary": "疲惫",
        "mood_curious": "好奇",
        "mood_focused": "专注",
        "mood_exalted": "振奋",
        "core_label": "核心",
        "kv_phase": "阶段",
        "kv_binding": "皮层绑定",
        "kv_ticks": "节拍",
        "kv_loom": "记忆条目",
        "kv_obsession": "执念",
        "obsession_no": "否",
        "obsession_yes": "是 ✧",
        "obsession_active": "✧ 专注激活",
        "drives_label": "驱动力",
        "vital_bars": "生命条",
        "tick_interval": "节拍间隔",
        "interval_word": "间隔",
        "note_arousal": "活跃度高时节拍更快",
        "note_fatigue": "睡眠周期后恢复",
        "note_sleep": "达到 80% 时 VIGIL 将入睡做梦",
        "note_interval": "节拍器跳动间隔（秒）",
        # activity
        "filter_all": "全部",
        "filter_channel": "频道",
        "filter_llm": "大模型",
        "filter_act": "操作",
        "filter_speak": "语音",
        "filter_sleep": "睡眠",
        "filter_tick": "节拍",
        "clear": "清除",
        "events_count": "条事件",
        "act_channel": "频道事件",
        "act_llm": "大模型调用",
        "act_llm_end": "大模型调用完成",
        "act_act": "操作",
        "act_speak": "语音输出",
        "act_sleep": "睡眠",
        "act_phase": "阶段切换",
        "act_tick": "节拍",
        # activity descriptions — where, what & context (human-readable log)
        "act_phase_sense": "感知 — 扫描频道中的新消息",
        "act_phase_vitals": "状态 — 更新情绪、活跃度、驱动力",
        "act_phase_bazaar": "调度 — 为本拍选择工具与任务",
        "act_phase_think": "思考 — 决定下一步行动",
        "act_phase_exec": "执行",
        "act_phase_persist": "存储 — 将经验写入长期记忆",
        "act_phase_idle": "空闲 — 观察循环",
        "beat_next": "下一拍 {s}s",
        "beat_pending": "{n} 条事件待处理",
        "llm_ask": "调用 {model} 进行 {purpose}",
        "llm_done": "{purpose} 回复耗时 {s}s",
        "llm_failed": "{purpose} 失败，耗时 {s}s",
        "prompt_given": "提供给 VIGIL 的上下文",
        "inbound_msg": "来自 {channel} 的入站消息",
        "replied_to": "已在 {channel} 回复",
        "act_ok": "操作 {type} [{risk}] 成功，耗时 {s}s",
        "act_bad": "操作 {type} [{risk}] 失败 — 退出码 {code}",
        "reason_label": "原因",
        "sleep_fell": "入睡",
        "sleep_lbl": "睡眠阶段",
        "sleep_finished": "醒来 — 睡眠周期完成",
        # settings
        "api_keys": "提供商 API 密钥",
        "lock_keys": "存储在系统钥匙串 / 加密保险库 — 绝不写入配置",
        "messaging": "消息应用",
        "tg_label": "Telegram 允许的聊天 ID（逗号分隔，留空为所有人）",
        "wa_label": "WhatsApp 允许的电话号码（逗号分隔，留空为所有人）",
        "dc_label": "Discord 允许的频道 ID（逗号分隔，留空为所有人）",
        "wc_label": "WeChat 允许的用户 ID（逗号分隔，留空为所有人）",
        "save_allowlist": "保存白名单",
        "stored": "已存储",
        "missing": "缺失",
        "set_value": "设置值…",
        "save": "保存",
        "delete": "删除",
        "secret_backend": "密钥后端：",
        "lock_session": "保存后应用于当前会话",
        "quiet_start": "安静时段开始",
        "quiet_end": "安静时段结束",
        "max_letters": "每日信件上限",
        "social_debt": "社交负债上限",
        "nim_url": "NIM 基础 URL",
        "ack_per_channel": "每个频道的任务前确认",
        "apply_behavior_settings": "应用行为设置",
        "permissions_title": "权限",
        "lock_live": "立即生效 — 影响当前会话",
        "sandbox_overrides": "沙箱覆盖",
        "deny_network": "禁用网络",
        "allow_destructive": "允许破坏性命令",
        "allow_chaining": "允许命令链（&&、||、;）",
        "allow_escape": "允许工作区逃逸",
        "timeout_seconds": "超时（秒）",
        "advanced_config": "高级配置",
        "lock_redacted": "完整 config.yaml，读取时脱敏",
        "save_yaml": "保存 config.yaml",
        # branding (localhost display name)
        "nav_branding": "产品名称",
        "nav_branding_hint": "更改显示名称",
        "section_branding": "07 / 品牌",
        "branding_title": "产品显示名称",
        "branding_subtitle": "更改此控制台中显示的产品名称。仅对本地主机界面生效。",
        "branding_label": "显示名称",
        "branding_save": "保存名称",
        "branding_reset": "重置为 VIGIL",
        "branding_saved": "显示名称已保存 ✓",
        "branding_failed": "无法保存显示名称 ✗",
        "branding_note": "保存在 config.yaml 的 branding.display_name 下。CUI 及其他界面保留内置名称。",
        # status feedback
        "applying": "应用…",
        "saving": "保存中…",
        "saved_ok": "已保存 ✓",
        "failed": "失败 ✗",
        "no_config": "未加载配置 ✗",
        "mode_applied": "模式 → {mode} ✓",
        "config_refused": "配置被拒绝：",
        # welcome (kept for compatibility)
        "welcome_title": "欢迎使用 VIGIL",
        "welcome_body": "先在「设置」页输入 API 密钥，再到「对话」页发送消息。",
        "welcome_cta": "前往设置",
    },
    "ja": {
        # chat
        "chat_placeholder": "VIGILに話しかける…",
        "chat_sub": "ダッシュボードから VIGIL に話しかけられます",
        "chat_channel": "web チャンネル",
        "send": "送信",
        "sent_vigil": "VIGILに送信しました",
        # approvals / consent
        "approval_title": "同意が必要です",
        "approve": "承認",
        "deny": "拒否",
        "approval_toast": "VIGILがこの操作を実行するには同意が必要です",
        "approvals_more": "他 {n} 件が同意待ち",
        # sleep
        "sleep_text": "VIGIL は夢を見ています…",
        "sleep_click_wake": "waiting for VIGIL to wake",
        "sleep_cycle_done": "サイクル完了",
        "sleep_stage_label": "ステージ:",
        "sleep_settling": "沈静中",
        "sleep_sifting": "選別中",
        "sleep_consolidation": "統合中",
        "sleep_rem": "レム睡眠",
        "sleep_waking": "起床",
        # tabs
        "tab_theater": "シアター",
        "tab_chat": "チャット",
        "tab_vitals": "状態",
        "tab_activity": "アクティビティ",
        "tab_settings": "設定",
        # topbar
        "brand_tag": "コンソール",
        "phase_idle": "待機中",
        # connection
        "conn_live": "ライブ",
        "conn_dead": "切断",
        "conn_retry": "今すぐ再接続",
        "conn_banner": "VIGIL への接続が切断されました — 再接続中…",
        "session_invalid_banner": "ダッシュボードのセッションが無効です — start.sh をもう一度実行し、表示されたURLを開き直してください",
        "lang_en": "English",
        "lang_zh": "中文",
        "lang_ja": "日本語",
        # glosses
        "g_language": "言語",
        "g_theme_toggle": "ライト / ダークテーマ切替",
        "g_accent": "テーマカラー",
        "g_close": "閉じる",
        "g_stage_bg": "ステージ背景",
        "g_quick": "セッション概要",
        "g_pending": "承認待ち",
        "g_sense": "チャンネルをスキャンして受信メッセージを取得",
        "g_vitals": "内部状態を更新 — 気分、覚醒度、ドライブ",
        "g_bazaar": "この拍のツールとタスクを選択",
        "g_think": "皮質が次の行動を決定",
        "g_act": "選択したアクションを実行（シェル、スピーチ、手紙…）",
        "g_persist": "経験を記憶庫（長期記憶）に書き込む",
        "g_loom": "長期記憶ストア",
        "g_binding": "コアループを動かすモデル",
        "g_drives": "行動を導く内部優先度",
        "g_obsession": "未解決スレッドへの持続的集中",
        "g_metronome": "ループ拍の間隔（秒）",
        # stage readout / stream
        "stage_loading": "ステータス待機中…",
        "next_beat": "次の拍",
        "ticks_word": "ティック",
        "no_events": "イベントはまだありません",
        "no_minds": "アクティブなマインドはありません",
        "tick_collapse": "+{n} ティック",
        "quick_summary": "セッション概要",
        "approvals_label": "承認待ち",
        "sum_sandbox_none": "上書きなし",
        "sum_metro": "{min}–{max}秒",
        "sum_ack": "確認 {v}秒",
        "sum_retries": "{n} 回リトライ",
        # composer / yaml
        "composer_hint": "Enter で送信 · Shift+Enter で改行",
        "attach_image": "画像を添付",
        "attach_unavailable": "現在のモデルは画像を読み取れません",
        "image_too_large": "5 MB 未満の画像を選択してください",
        "too_many_images": "1 件のメッセージに添付できる画像は最大 4 枚です",
        "bad_image_type": "png・jpeg・webp・gif の画像のみ添付できます",
        "yaml_warn": "生の YAML を編集すると上記のフィールドが上書きされます。シークレットはここでは秘匿化されており — 保存すると消去されます。上記の設定を優先してください。",
        "yaml_reload": "編集を破棄して再読込",
        "adv_hint": "生設定 — 上記でカバーされない項目のみ",
        "yaml_confirm_discard": "未保存の変更を破棄して設定を再読み込みしますか？",
        # pipeline stages
        "stage_sense": "検知",
        "stage_vitals": "状態",
        "stage_bazaar": "調整",
        "stage_think": "思考",
        "stage_act": "実行",
        "stage_persist": "永続",
        "hint_watching": "ループを監視中…",
        "hint_thinking": "皮質が思考中…",
        "hint_executing": "アクションを実行中…",
        # stage backgrounds
        "bg_default": "デフォルト",
        "bg_abstract": "\u62bd\u8c61\u753b",
        # theme color
        "accent_title": "テーマカラー",
        "accent_custom": "カスタム…",
        "accent_reset": "デフォルトに戻す",
        # theater panels
        "pan_channels": "チャンネル",
        "chip_quiet": "静穏",
        "pan_minds": "アクティブマインド",
        "busy_agents": "エージェント稼働中 — 下をご覧ください",
        "pan_stream": "ストリーム",
        "mind_processing": "処理中",
        "mind_running": "実行中",
        "mind_done": "完了 ✓",
        "mind_failed": "失敗 ✗",
        # chat quick panel
        "qp_title": "設定と権限",
        "qp_pending": "保留中",
        "perm_mode_label": "権限モード",
        "perm_mode_hint": "クリックで適用",
        "mode_policy": "ポリシー",
        "mode_auto": "自動",
        "mode_god": "ゴッド",
        "sandbox_label": "サンドボックス",
        "no_network": "ネットワーク無効",
        "destructive": "破壊的",
        "chaining": "連結",
        "ws_escape": "ワークスペース逸脱",
        "apply_permissions": "権限を適用",
        "behavior_label": "動作",
        "metro_min": "メトロノーム最小（秒）",
        "metro_max": "メトロノーム最大（秒）",
"ack_timeout": "確認タイムアウト（秒）",
  "retries_label": "皮質解析リトライ回数",
  "apply_behavior": "動作を適用",
        "open_settings": "全設定を開く…",
        # vitals
        "lab_mood": "気分",
        "lab_arousal": "覚醒度",
        "lab_fatigue": "疲労",
        "lab_sleep": "睡眠圧",
        "lab_ticks": "ティック",
        "lab_loom": "記憶",
        "lab_cortex": "皮質",
        "mood_hollow": "虚ろ",
        "mood_brooding": "沈思",
        "mood_weary": "疲弊",
        "mood_curious": "好奇心",
        "mood_focused": "集中",
        "mood_exalted": "高揚",
        "core_label": "コア",
        "kv_phase": "フェーズ",
        "kv_binding": "皮質バインド",
        "kv_ticks": "ティック",
        "kv_loom": "記憶エントリ",
        "kv_obsession": "執念",
        "obsession_no": "いいえ",
        "obsession_yes": "はい ✧",
        "obsession_active": "✧ 執念アクティブ",
        "drives_label": "ドライブ",
        "vital_bars": "バイタルバー",
        "tick_interval": "ティック間隔",
        "interval_word": "間隔",
        "note_arousal": "覚醒度が高いとメトロノームが速くなります",
        "note_fatigue": "睡眠サイクル後に回復します",
        "note_sleep": "80% で VIGIL は眠り、夢を見ます",
        "note_interval": "メトロノームの拍の間隔（秒）",
        # activity
        "filter_all": "すべて",
        "filter_channel": "チャンネル",
        "filter_llm": "LLM",
        "filter_act": "アクション",
        "filter_speak": "スピーチ",
        "filter_sleep": "スリープ",
        "filter_tick": "ティック",
        "clear": "消去",
        "events_count": "件",
        "act_channel": "チャンネルイベント",
        "act_llm": "LLM呼び出し",
        "act_llm_end": "LLM呼び出し完了",
        "act_act": "アクション",
        "act_speak": "スピーチ出力",
        "act_sleep": "スリープ",
        "act_phase": "フェーズ変更",
        "act_tick": "ティック",
        # activity descriptions — where, what & context (human-readable log)
        "act_phase_sense": "検知 — チャンネルの新着メッセージを確認中",
        "act_phase_vitals": "状態 — 気分・覚醒度・ドライブを更新中",
        "act_phase_bazaar": "調整 — この拍のツールとタスクを選択中",
        "act_phase_think": "思考 — 次の行動を決定中",
        "act_phase_exec": "実行",
        "act_phase_persist": "永続 — 経験を長期記憶に書き込み中",
        "act_phase_idle": "待機中 — ループを監視中",
        "beat_next": "次の拍 {s}s",
        "beat_pending": "{n} 件のイベント待機中",
        "llm_ask": "{model} に {purpose} を依頼",
        "llm_done": "{purpose} の応答 {s}s",
        "llm_failed": "{purpose} が失敗（{s}s）",
        "prompt_given": "VIGIL に渡したコンテキスト",
        "inbound_msg": "{channel} からの受信メッセージ",
        "replied_to": "{channel} に返信",
        "act_ok": "アクション {type} [{risk}] 成功（{s}s）",
        "act_bad": "アクション {type} [{risk}] 失敗 — 終了コード {code}",
        "reason_label": "理由",
        "sleep_fell": "就眠",
        "sleep_lbl": "睡眠ステージ",
        "sleep_finished": "起床 — 睡眠サイクル完了",
        # settings
        "api_keys": "プロバイダ API キー",
        "lock_keys": "OS キーチェーン / 暗号化ボールトに保存 — 設定には書かれません",
        "messaging": "メッセージアプリ",
        "tg_label": "Telegram 許可チャット ID（カンマ区切り、空欄 = 全員）",
        "wa_label": "WhatsApp 許可電話番号（カンマ区切り、空欄 = 全員）",
        "dc_label": "Discord 許可チャネル ID（カンマ区切り、空欄 = 全員）",
        "wc_label": "WeChat 許可ユーザー ID（カンマ区切り、空欄 = 全員）",
        "save_allowlist": "許可リストを保存",
        "stored": "保存済み",
        "missing": "未設定",
        "set_value": "値を設定…",
        "save": "保存",
        "delete": "削除",
        "secret_backend": "シークレットバックエンド:",
        "lock_session": "保存後、実行中のセッションに適用",
        "quiet_start": "静音時間 開始",
        "quiet_end": "静音時間 終了",
        "max_letters": "1日あたりの手紙上限",
        "social_debt": "ソーシャル借金上限",
        "nim_url": "NIM ベースURL",
        "ack_per_channel": "チャンネルごとのタスク前確認",
        "apply_behavior_settings": "動作設定を適用",
        "permissions_title": "権限",
        "lock_live": "即時適用 — 稼働中のセッションに影響",
        "sandbox_overrides": "サンドボックス上書き",
        "deny_network": "ネットワーク拒否",
        "allow_destructive": "破壊的コマンドを許可",
        "allow_chaining": "コマンド連結を許可（&&、||、;）",
        "allow_escape": "ワークスペース逸脱を許可",
        "timeout_seconds": "タイムアウト（秒）",
        "advanced_config": "詳細設定",
        "lock_redacted": "完全な config.yaml（読み出し時に秘匿化）",
        "save_yaml": "config.yaml を保存",
        # branding (localhost display name)
        "nav_branding": "製品名",
        "nav_branding_hint": "表示名を変更",
        "section_branding": "07 / ブランディング",
        "branding_title": "製品の表示名",
        "branding_subtitle": "このダッシュボード全体で表示される製品名を変更します。ローカルホスト画面のみに適用されます。",
        "branding_label": "表示名",
        "branding_save": "名前を保存",
        "branding_reset": "VIGIL に戻す",
        "branding_saved": "表示名を保存しました ✓",
        "branding_failed": "表示名を保存できませんでした ✗",
        "branding_note": "config.yaml の branding.display_name に保存されます。CUI など他の画面では組み込み名が使われます。",
        # status feedback
        "applying": "適用中…",
        "saving": "保存中…",
        "saved_ok": "保存しました ✓",
        "failed": "失敗 ✗",
        "no_config": "設定が読み込まれていません ✗",
        "mode_applied": "モード → {mode} ✓",
        "config_refused": "設定が拒否されました:",
        # welcome (kept for compatibility)
        "welcome_title": "VIGILへようこそ",
        "welcome_body": "まず「設定」タブで API キーを入力し、「チャット」タブでメッセージを送信してください。",
        "welcome_cta": "設定を開く",
    },
}


class WebRuntime:
    """Everything the dashboard can ask VIGIL to do.

    The core loop runs in a background thread with its own event loop, so all
    hub mutations and every read of live state must be thread-safe — the hub
    is; the rest are short reads of atomic values, matching what the CUI
    already does from its worker threads.
    """

    def __init__(
        self,
        cfg: Config,
        *,
        lang: str = "en",
        approvals: Any | None = None,
        secrets: Any | None = None,
    ) -> None:
        from vigil.cui.approvals import ApprovalCenter

        self._cfg = cfg
        self._lang = lang
        self._approvals = approvals if approvals is not None else ApprovalCenter()
        self._hub = ActivityHub()
        self._runtime: Any = None
        self._core: Any = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = threading.Event()
        self._chat_history = WebChatHistory(cfg.demesne_root)
        self._messages = self._chat_history.messages()
        self._busy = False
        self._secrets = secrets
        self._telegram_adapter: Any = None
        self._telegram_speak_sink: Any = None
        self._telegram_allowed: Any = None
        self._telegram_bot: Any = None
        self._whatsapp_adapter: Any = None
        self._discord_adapter: Any = None
        self._wechat_adapter: Any = None
        self._discord_gateway: Any = None
        self._whatsapp_allowed: Any = None
        self._discord_allowed: Any = None
        self._wechat_allowed: Any = None
        self._gateway: Any = None
        self._specialists: Any = None
        self._workarea_manager: Any = None
        # Bumped on every persisted config write.  The dashboard sends the
        # revision it based its edits on; a mismatch means another writer
        # (another tab, the CUI, a restart) changed settings underneath the
        # form, and the save is refused instead of silently reverting them.
        self._config_rev = 0
        self._config_lock = threading.Lock()

    @classmethod
    def from_existing(
        cls,
        cfg: Config,
        core_runtime: Any,
        *,
        bridge: Any | None = None,
        lang: str = "en",
    ) -> WebRuntime:
        """Expose an already-running CUI core through the dashboard.

        Unlike ``start()``, this attaches the dashboard to a supplied runtime
        and never starts a second cognitive loop. Both surfaces therefore share
        one sensorium, loom, registry, approvals, and permission state.
        """
        approvals = getattr(bridge, "approval_center", None) if bridge is not None else None
        instance = cls(
            cfg,
            lang=lang,
            approvals=approvals,
            secrets=getattr(core_runtime, "store", None),
        )
        instance._runtime = core_runtime
        instance._core = core_runtime.core
        instance._configure_specialists()
        instance._wire_observers()
        subscribe = getattr(bridge, "add_speak_listener", None)
        if callable(subscribe):
            subscribe(instance.deliver_speak)
        return instance

    # --- lifecycle ------------------------------------------------------------
    def start(self) -> None:
        """Assemble the runtime (if needed), wire observers, boot the loop."""
        if self._thread is not None and self._thread.is_alive():
            return
        from vigil.cli import _build_core_runtime
        from vigil.executor.executor import Approval
        from vigil.gateway.adapters.discord import DiscordAdapter
        from vigil.gateway.adapters.telegram import TelegramAdapter
        from vigil.gateway.adapters.wechat import WeChatAdapter
        from vigil.gateway.adapters.whatsapp import WhatsAppAdapter
        from vigil.gateway.gateway import Gateway
        from vigil.gateway.router import DeliveryRouter
        from vigil.gateway.threshold import Threshold
        from vigil.providers.secrets import SecretStore

        cfg = self._cfg

        # Check for tokens
        store = SecretStore.detect(cfg.demesne_root / "vault")

        from vigil.gateway.readiness import channel_readiness

        readiness = channel_readiness(cfg, store)
        telegram_token = (store.get("telegram:api_key") or "").strip()
        telegram_configured = readiness["telegram"]["active"]
        telegram_allowed = readiness["telegram"]["allowed"] if telegram_configured else None

        whatsapp_token = (store.get("whatsapp:access_token") or "").strip()
        whatsapp_phone_id = (store.get("whatsapp:phone_number_id") or "").strip()
        whatsapp_configured = readiness["whatsapp"]["active"]
        whatsapp_allowed = readiness["whatsapp"]["allowed"] if whatsapp_configured else None

        discord_token = (store.get("discord:api_key") or "").strip()
        discord_configured = readiness["discord"]["active"]
        discord_allowed = readiness["discord"]["allowed"] if discord_configured else None

        wechat_token = (store.get("wechat:api_key") or "").strip()
        wechat_access_token = (store.get("wechat:access_token") or "").strip()
        wechat_aes_key = (store.get("wechat:aes_key_b64") or "").strip()
        wechat_app_id = (store.get("wechat:app_id") or "").strip()
        wechat_configured = readiness["wechat"]["active"]
        wechat_allowed = readiness["wechat"]["allowed"] if wechat_configured else None

        # Save allowlists
        self._telegram_allowed = telegram_allowed
        self._whatsapp_allowed = whatsapp_allowed
        self._discord_allowed = discord_allowed
        self._wechat_allowed = wechat_allowed

        async def approve(act: Any, risk: str) -> Approval:
            ok = await asyncio.to_thread(self._approvals.await_decision, act, risk)
            return Approval(approved=ok, channel="web", by="operator")

        # Combined speak sink for all channels
        async def combined_speak_sink(params: dict) -> str:
            ctx = params.get("context_key", "")
            text = params.get("text", "")
            if not text:
                return "ok"
            if ctx.startswith("web:"):
                message_id = _mint_vigil_message_id()
                self._chat_history.append(kind="vigil", text=text, message_id=message_id)
                self._messages = self._chat_history.messages()
                self._hub.speak(channel="web", context_key=ctx, text=text, message_id=message_id)
                self._busy = False
                return "ok"
            if ctx.startswith("telegram:") and self._telegram_speak_sink is not None:
                return await self._telegram_speak_sink(params)
            if ctx.startswith("whatsapp:") and self._whatsapp_speak_sink is not None:
                return await self._whatsapp_speak_sink(params)
            if ctx.startswith("discord:") and self._discord_speak_sink is not None:
                return await self._discord_speak_sink(params)
            if ctx.startswith("wechat:") and self._wechat_speak_sink is not None:
                return await self._wechat_speak_sink(params)
            return "ok"

        # Build ack_adapters for all configured channels
        # The dashboard has a live processing UI.  Do not run a second model
        # call for a provisional ack: it can contend with the real response
        # and produces a misleading "reply sent" activity entry.
        ack_adapters: dict[str, Any] = {}
        self._whatsapp_speak_sink = None
        self._discord_speak_sink = None
        self._wechat_speak_sink = None

        # Telegram
        if telegram_configured:
            telegram_adapter = TelegramAdapter(token=telegram_token)
            router = DeliveryRouter()
            async def telegram_speak_sink(params: dict) -> str:
                ctx = params.get("context_key", "")
                text = params.get("text", "")
                if not ctx.startswith("telegram:") or not text:
                    return "ok"
                plan = router.plan("telegram", text)
                reply_to_message_id = str(params.get("reply_to_message_id") or "").strip()
                if reply_to_message_id:
                    plan["reply_to_message_id"] = reply_to_message_id
                for chunk in plan["chunks"]:
                    await telegram_adapter.send_chunk(
                        chunk, context_key=ctx, silent=plan["silent"], group=plan
                    )
                router.mark_sent(plan["group_id"])
                return "ok"

            ack_adapters["telegram"] = telegram_adapter
            self._telegram_adapter = telegram_adapter
            self._telegram_speak_sink = telegram_speak_sink
            self._telegram_allowed = telegram_allowed
        else:
            self._telegram_adapter = None
            self._telegram_speak_sink = None
            self._telegram_allowed = None

        # WhatsApp
        if whatsapp_configured:
            whatsapp_adapter = WhatsAppAdapter(
                access_token=whatsapp_token,
                phone_number_id=whatsapp_phone_id,
                window_path=cfg.demesne_root / "hearth" / "whatsapp_windows.json",
            )
            whatsapp_router = DeliveryRouter()

            async def whatsapp_speak_sink(params: dict) -> str:
                ctx = params.get("context_key", "")
                text = params.get("text", "")
                if not ctx.startswith("whatsapp:") or not text:
                    return "ok"
                plan = whatsapp_router.plan("whatsapp", text)
                reply_to_message_id = str(params.get("reply_to_message_id") or "").strip()
                if reply_to_message_id:
                    plan["reply_to_message_id"] = reply_to_message_id
                for chunk in plan["chunks"]:
                    await whatsapp_adapter.send_chunk(
                        chunk, context_key=ctx, silent=plan["silent"], group=plan
                    )
                whatsapp_router.mark_sent(plan["group_id"])
                return "ok"

            ack_adapters["whatsapp"] = whatsapp_adapter
            self._whatsapp_adapter = whatsapp_adapter
            self._whatsapp_speak_sink = whatsapp_speak_sink
        else:
            self._whatsapp_adapter = None
            self._whatsapp_speak_sink = None

        # Discord
        if discord_configured:
            discord_adapter = DiscordAdapter(token=discord_token)
            discord_router = DeliveryRouter()

            async def discord_speak_sink(params: dict) -> str:
                ctx = params.get("context_key", "")
                text = params.get("text", "")
                if not ctx.startswith("discord:") or not text:
                    return "ok"
                plan = discord_router.plan("discord", text)
                reply_to_message_id = str(params.get("reply_to_message_id") or "").strip()
                if reply_to_message_id:
                    plan["reply_to_message_id"] = reply_to_message_id
                for chunk in plan["chunks"]:
                    await discord_adapter.send_chunk(
                        chunk, context_key=ctx, silent=plan["silent"], group=plan
                    )
                discord_router.mark_sent(plan["group_id"])
                return "ok"

            ack_adapters["discord"] = discord_adapter
            self._discord_adapter = discord_adapter
            self._discord_speak_sink = discord_speak_sink
        else:
            self._discord_adapter = None
            self._discord_speak_sink = None

        # WeChat
        if wechat_configured:
            wechat_adapter = WeChatAdapter(
                token=wechat_token,
                aes_key_b64=wechat_aes_key,
                app_id=wechat_app_id,
                access_token=wechat_access_token,
            )
            wechat_router = DeliveryRouter()

            async def wechat_speak_sink(params: dict) -> str:
                ctx = params.get("context_key", "")
                text = params.get("text", "")
                if not ctx.startswith("wechat:") or not text:
                    return "ok"
                plan = wechat_router.plan("wechat", text)
                for chunk in plan["chunks"]:
                    await wechat_adapter.send_chunk(
                        chunk, context_key=ctx, silent=plan["silent"], group=plan
                    )
                wechat_router.mark_sent(plan["group_id"])
                return "ok"

            ack_adapters["wechat"] = wechat_adapter
            self._wechat_adapter = wechat_adapter
            self._wechat_speak_sink = wechat_speak_sink
        else:
            self._wechat_adapter = None
            self._wechat_speak_sink = None

        # Build runtime
        runtime = _build_core_runtime(
            cfg,
            interactive=True,
            approve_high=lambda act: approve(act, "HIGH"),
            approve_critical=lambda act: approve(act, "CRITICAL"),
            speak_sink=combined_speak_sink,
            ack_adapters=ack_adapters,
        )
        self._runtime = runtime
        self._core = runtime.core
        self._configure_specialists()

        # Create Gateway for webhook handling
        th_cfg = cfg.get("threshold", default={}) or {}
        qh = th_cfg.get("quiet_hours", {}) or {}
        self._gateway = Gateway(
            sensorium=self._core.sensorium,
            memory=self._core.memory,
            threshold=Threshold(
                memory=self._core.memory,
                quiet_hours=(qh.get("start", "22:00"), qh.get("end", "08:00")),
                max_daily_letters=int(th_cfg.get("max_daily_letters", 20)),
                social_debt_limit=int(th_cfg.get("social_debt_limit", 3)),
            ),
            router=DeliveryRouter(),
            adapters=ack_adapters,
        )

        # Register gateway globally for webhook handlers
        set_gateway(self._gateway)

        self._wire_observers()
        self._thread = threading.Thread(
            target=self._run_core_thread, name="vigil-web-core", daemon=True
        )
        self._thread.start()

    def _run_core_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            from vigil.cli import _run_core_runtime
            tasks = [_run_core_runtime(self._runtime, stop_when=self._stop_event.is_set)]
            if self._telegram_adapter is not None:
                from vigil.gateway.telegram_bot import TelegramBot

                self._telegram_bot = TelegramBot(
                    self._telegram_adapter,
                    self._core.sensorium,
                    allowed_chats=self._telegram_allowed,
                    offset_path=self._cfg.demesne_root / "hearth" / "telegram_offset.json",
                )
                tasks.append(self._telegram_bot.daemon())
            if self._discord_adapter is not None:
                from vigil.gateway.discord_gateway import DiscordGateway

                self._discord_gateway = DiscordGateway(
                    self._discord_adapter.token,
                    self._core.sensorium,
                    allowed_channels=self._discord_allowed or set(),
                    stop_when=self._stop_event.is_set,
                )
                tasks.append(self._discord_gateway.daemon())
            self._loop.run_until_complete(asyncio.gather(*tasks))
        except Exception:  # noqa: BLE001 - keep the dashboard alive; loop dies only on stop
            log.exception("web core loop stopped with an error")
        finally:
            self._loop.close()
            self._loop = None

    def stop(self) -> None:
        """Gracefully stop the core loop from the HTTP/main thread."""
        self._approvals.clear()
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            # Request cooperative cancellation; do not stop a run_until_complete loop.
            with contextlib.suppress(Exception):  # noqa: BLE001
                self._loop.call_soon_threadsafe(self._stop_event.set)
        # Close all adapter HTTP clients
        for adapter in (self._telegram_adapter, self._whatsapp_adapter, self._discord_adapter, self._wechat_adapter):
            if adapter is not None and hasattr(adapter, "_client"):
                import asyncio
                try:
                    loop = asyncio.new_event_loop()
                    loop.run_until_complete(adapter._client.aclose())
                    loop.close()
                except Exception:
                    pass

    # --- observers ------------------------------------------------------------
    def _wire_observers(self) -> None:
        """Wrap hot paths with lightweight observers. All wrappers preserve
        the original signatures; nothing is changed except observation."""
        core = self._core
        hub = self._hub
        registry = self._runtime.registry

        # 1. every LLM completion call, anywhere in-process
        orig_complete = registry.complete

        async def observed_complete(
            purpose: str, prompt: str, max_tokens: int = 4096, **kwargs: Any
        ) -> str:
            provider, model = registry.purpose_model(purpose)
            call_id = hub.llm_start(
                purpose=purpose, provider=provider, model=model, prompt=prompt
            )
            try:
                result = await orig_complete(purpose, prompt, max_tokens, **kwargs)
            except Exception as exc:  # noqa: BLE001
                hub.llm_end(call_id, ok=False, error=f"{type(exc).__name__}: {exc}"[:200])
                raise
            hub.llm_end(call_id, ok=True, chars=len(result))
            return result

        registry.complete = observed_complete  # type: ignore[method-assign]

        # 2. per-tick lifecycle
        orig_handle = core.handle_tick

        async def observed_handle_tick(tick: Any) -> None:
            hub.emit(
                {
                    "type": "tick",
                    "tick": {
                        "tick_id": tick.tick_id,
                        "arousal": tick.arousal,
                        "interval_seconds": tick.interval_seconds,
                        "pending_events": tick.pending_events_count,
                    },
                }
            )
            result = await orig_handle(tick)
            hub.phase("idle")
            return result

        core.handle_tick = observed_handle_tick  # type: ignore[method-assign]

        # 3. inbound sensing — one "channel" event per drained event
        sensorium = core.sensorium
        orig_drain = sensorium.drain_once

        async def observed_drain(limit: int = 256) -> list[Any]:
            hub.phase("sensing")
            events = await orig_drain(limit)
            for event in events:
                text = str(
                    event.payload.get("text") or event.payload.get("body") or ""
                )
                hub.channel_event(
                    source=event.source,
                    channel=event.channel,
                    context_key=event.context_key,
                    text=text,
                    salience=event.salience,
                )
            return events

        sensorium.drain_once = observed_drain  # type: ignore[method-assign]

        # 4. vitals / bazaar / cortex / executor / persistence
        vitals = core.vitals
        orig_integrate = vitals.integrate

        def observed_integrate(dt: float) -> Any:
            hub.phase("vitals")
            return orig_integrate(dt)

        vitals.integrate = observed_integrate

        bazaar = core.bazaar
        orig_select = bazaar.select

        def observed_select(*args: Any, **kwargs: Any) -> Any:
            hub.phase("bazaar")
            return orig_select(*args, **kwargs)

        bazaar.select = observed_select

        cortex = core.cortex
        orig_think = cortex.think

        async def observed_think(*args: Any, **kwargs: Any) -> Any:
            hub.phase("thinking")
            return await orig_think(*args, **kwargs)

        cortex.think = observed_think  # type: ignore[method-assign]

        executor = core.executor
        orig_execute = executor.execute

        async def observed_execute(act: Any, *args: Any, **kwargs: Any) -> Any:
            hub.phase("executing", detail=str(getattr(act, "type", "act")))
            receipt = await orig_execute(act, *args, **kwargs)
            hub.emit(
                {
                    "type": "act",
                    "act": {
                        "type": str(getattr(act, "type", "act")),
                        "reason": str(getattr(act, "reason", ""))[:200],
                        "risk": str(getattr(receipt, "risk_class", "LOW")),
                        "ok": bool(getattr(receipt, "ok", False)),
                        "exit_code": int(getattr(receipt, "exit_code", 1)),
                        "duration_ms": int(getattr(receipt, "duration_ms", 0)),
                        "approved_by": str(getattr(receipt, "approved_by", "") or ""),
                        "context_key": str(getattr(act, "params", {}).get("context_key", "")),
                    },
                }
            )
            return receipt

        executor.execute = observed_execute  # type: ignore[method-assign]

        orig_persist = core.persist_context

        def observed_persist(*args: Any, **kwargs: Any) -> Any:
            hub.phase("persisting")
            return orig_persist(*args, **kwargs)

        core.persist_context = observed_persist

        # 5. sleep pipeline — dreaming overlay with stage names
        sleep_runner = core.sleep_runner
        if sleep_runner is not None:
            from vigil.sleep.sleep import STAGES

            orig_cycle = sleep_runner.run_cycle

            async def observed_cycle(*args: Any, **kwargs: Any) -> Any:
                hub.sleep_start()
                try:
                    return await orig_cycle(*args, **kwargs)
                finally:
                    hub.sleep_end()

            sleep_runner.run_cycle = observed_cycle  # type: ignore[method-assign]
            for stage in STAGES:
                _orig = getattr(sleep_runner, f"stage_{stage}", None)
                if _orig is None:
                    continue

                async def observed_stage(
                    *args: Any, _stage: str = stage, _orig: Any = _orig, **kwargs: Any
                ) -> Any:
                    hub.sleep_stage(_stage)
                    return await _orig(*args, **kwargs)

                setattr(sleep_runner, f"stage_{stage}", observed_stage)

    # --- specialist subagents -------------------------------------------------
    def _configure_specialists(self) -> None:
        """Use the Core-owned specialist service across all interactive surfaces."""
        if self._runtime is None:
            return
        shared_service = getattr(self._runtime, "specialists", None)
        if shared_service is not None:
            self._specialists = shared_service
        else:
            # Compatibility path for lightweight tests and legacy injected runtimes.
            from vigil.specialists.flamingo import default_flamingo_executors
            from vigil.specialists.service import SpecialistService

            async def complete(prompt: str, purpose: str) -> str:
                return await self._runtime.registry.complete(purpose, prompt)

            self._specialists = SpecialistService(
                memory=self._runtime.memory,
                complete=complete,
                executors=default_flamingo_executors(),
            )

        self._specialists.set_audit_observer(self._publish_specialist_audit)

    def _publish_specialist_audit(self, audit: dict[str, Any]) -> None:
        """Expose durable specialist lifecycle records to every connected dashboard."""
        self.hub.emit({"type": "specialist", "audit": dict(audit)})

    def specialist_catalog(self) -> dict[str, Any]:
        """Return the versioned runtime catalog without invoking an LLM."""
        from vigil.specialists.orchestrator import specialist_catalog as runtime_specialist_catalog

        provider_ready = self._specialists.enabled if self._specialists is not None else None
        return runtime_specialist_catalog(provider_ready=provider_ready)

    def specialist_inventory(self) -> dict[str, Any]:
        """Return the compact compatibility projection of the runtime catalog."""
        from vigil.specialists.orchestrator import (
            specialist_inventory as runtime_specialist_inventory,
        )

        return runtime_specialist_inventory()

    def specialist_snapshot(
        self, actor_data: dict[str, Any], domain: str | None = None
    ) -> dict[str, Any]:
        from vigil.specialists.models import Actor

        if self._specialists is None:
            return {
                "enabled": False,
                "domains": [],
                "tasks": [],
                "pending_approvals": [],
                "audit": [],
            }
        actor = Actor.from_payload(actor_data)
        return self._specialists.snapshot(actor=actor, domain=domain)

    def specialist_task(self, body: dict[str, Any]) -> dict[str, Any]:
        """Run a bounded task from the authenticated local dashboard."""
        from vigil.specialists.models import Actor
        from vigil.specialists.service import SpecialistService

        if self._specialists is None:
            raise RuntimeError("specialists are unavailable until the VIGIL runtime starts")
        domain = str(body.get("domain", ""))
        task_type = str(body.get("task_type", ""))
        payload = body.get("input", {})
        evidence = body.get("evidence", [])
        if not isinstance(payload, dict) or not isinstance(evidence, list):
            raise ValueError("specialist input must be an object and evidence must be a list")
        actor_data = body.get("actor") if isinstance(body.get("actor"), dict) else {}
        actor = Actor.from_payload(actor_data)
        operation = self._specialists.run(
            domain=domain,
            task_type=task_type,
            actor=actor,
            payload=payload,
            evidence=SpecialistService.parse_evidence(evidence),
            risk_level=str(body.get("risk_level", "medium")),
            correlation_id=str(body.get("correlation_id", "")),
        )
        # The shared specialist service uses the provider registry owned by the
        # persistent Core loop. Running it with asyncio.run() from an HTTP
        # handler binds HTTPX resources to a short-lived loop, then breaks the
        # next task with "Event loop is closed". Use the Core loop in production
        # and retain the local fallback for lightweight unit-test runtimes.
        loop = self._loop
        if loop is not None and loop.is_running() and not loop.is_closed():
            # External executors (e.g. the Flamingo browser agent) need a longer
            # window than provider generation; their own timeout still applies.
            timeout = 620.0 if domain == "flamingo" else 90.0
            result = self._run_on_core_loop(operation, timeout=timeout)
        else:
            result = asyncio.run(operation)
        return result.to_dict()

    def specialist_task_detail(
        self, task_id: str, actor_data: dict[str, Any]
    ) -> dict[str, Any] | None:
        from vigil.specialists.models import Actor

        if self._specialists is None:
            return None
        actor = Actor.from_payload(actor_data)
        return self._specialists.store.get_task(actor.tenant_id, task_id)

    def specialist_request_approval(self, body: dict[str, Any]) -> dict[str, Any]:
        from vigil.specialists.models import Actor

        if self._specialists is None:
            raise RuntimeError("specialists are unavailable until the VIGIL runtime starts")
        actor_data = body.get("actor") if isinstance(body.get("actor"), dict) else {}
        actor = Actor.from_payload(actor_data)
        task_id = str(body.get("task_id", ""))
        action_type = str(body.get("action_type", ""))
        payload = body.get("payload", {})
        if not task_id or not action_type or not isinstance(payload, dict):
            raise ValueError("task_id, action_type, and object payload are required")
        approval = self._specialists.request_approval(
            tenant_id=actor.tenant_id,
            task_id=task_id,
            actor=actor,
            action_type=action_type,
            payload=payload,
        )
        return approval

    def specialist_decide_approval(self, body: dict[str, Any]) -> bool:
        from vigil.specialists.models import Actor

        if self._specialists is None:
            raise RuntimeError("specialists are unavailable until the VIGIL runtime starts")
        approval_id = str(body.get("approval_id", ""))
        approved = body.get("approved")
        if not approval_id or not isinstance(approved, bool):
            raise ValueError("approval_id and boolean approved are required")
        actor_data = body.get("actor") if isinstance(body.get("actor"), dict) else {}
        decided = self._specialists.decide_approval(
            actor=Actor.from_payload(actor_data),
            approval_id=approval_id,
            approved=approved,
            reason=str(body.get("reason", "")),
        )
        return decided

    # --- chat -----------------------------------------------------------------
    def _save_attachment(self, item: Any, *, index: int) -> tuple[dict[str, str], int]:
        """Validate and persist one chat image attachment.

        Returns ``(metadata, byte_size)`` where metadata carries only the
        attachment identity — never the raw bytes — so payloads stay small.
        """
        if not isinstance(item, dict):
            raise ValueError(f"attachment {index} must be an object with a data_url")
        name = str(item.get("name") or "").strip()[:128]
        decoded = normalize_data_url(str(item.get("data_url") or ""))
        if decoded is None:
            raise ValueError(
                f"attachment {index} is not a supported inline image "
                "(png, jpeg, webp, or gif data URL)"
            )
        media_type, blob = decoded
        if len(blob) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f"attachment {index} exceeds the 5 MB per-image limit")
        attachment_id = f"att-{uuid4().hex}"
        uploads = self._cfg.demesne_root.joinpath(*WEB_UPLOADS_DIR)
        try:
            uploads.mkdir(parents=True, exist_ok=True)
            (uploads / f"{attachment_id}.{IMAGE_EXTENSIONS[media_type]}").write_bytes(blob)
        except OSError as exc:
            raise RuntimeError("could not store the uploaded image") from exc
        meta = {"attachment_id": attachment_id, "media_type": media_type}
        if name:
            meta["name"] = name
        return meta, len(blob)

    def chat(
        self,
        text: str,
        *,
        at: str | None = None,
        message_id: str | None = None,
        attachments: list[Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(text, str):
            raise ValueError("message text must be a string")
        text = text.strip()
        if message_id is not None and not isinstance(message_id, str):
            raise ValueError("message_id must be a string")
        if isinstance(message_id, str) and len(message_id.strip()) > MAX_WEB_MESSAGE_ID_CHARS:
            raise ValueError("message_id exceeds the 128-character limit")
        raw_attachments = attachments if isinstance(attachments, list) else []
        if not text and not raw_attachments:
            raise ValueError("empty message")
        if len(text) > MAX_WEB_CHAT_CHARS:
            raise ValueError("message exceeds the 8,000-character limit")
        if len(raw_attachments) > MAX_CHAT_ATTACHMENTS:
            raise ValueError(f"a message can carry at most {MAX_CHAT_ATTACHMENTS} images")
        saved_attachments: list[dict[str, str]] = []
        total_bytes = 0
        normalized_message_id = str(message_id or "").strip()
        # Resolve retries before touching the filesystem so a duplicated
        # request never stores a second copy of the same images.
        if normalized_message_id and self._chat_history.has_message(normalized_message_id):
            return {"ok": True, "duplicate": True}
        for index, item in enumerate(raw_attachments):
            meta, size = self._save_attachment(item, index=index)
            total_bytes += size
            if total_bytes > MAX_TOTAL_ATTACHMENT_BYTES:
                raise ValueError("attachments exceed the 12 MB per-message limit")
            saved_attachments.append(meta)
        core = self._core
        if core is None:
            raise RuntimeError("core not started")
        if not self._chat_history.append(
            kind="user",
            text=text,
            at=at,
            message_id=normalized_message_id,
            attachments=saved_attachments,
        ):
            return {"ok": True, "duplicate": True}
        self._messages = self._chat_history.messages()
        self._hub.chat_message(self._messages[-1])
        payload: dict[str, Any] = {"text": text, "message_id": normalized_message_id}
        if saved_attachments:
            payload["attachments"] = saved_attachments
        event = core.sensorium.normalize(
            source="web",
            channel="web",
            context_key=WEB_CONTEXT,
            salience=0.95,
            payload=payload,
            dedup_key=(f"web:message:{normalized_message_id}" if normalized_message_id else ""),
        )
        core.sensorium.emit(event)
        self._busy = True
        log.info(
            "web event submitted: %s%s",
            text[:64],
            f" (+{len(saved_attachments)} image(s))" if saved_attachments else "",
        )
        return {"ok": True}

    async def deliver_speak(self, params: dict) -> str:
        """Executor speak sink: web replies land in the chat store and stream."""
        ctx = str(params.get("context_key", ""))
        text = str(params.get("text", ""))
        if ctx.startswith("web:"):
            message_id = _mint_vigil_message_id()
            self._chat_history.append(kind="vigil", text=text, message_id=message_id)
            self._messages = self._chat_history.messages()
            self._hub.speak(channel="web", context_key=ctx, text=text, message_id=message_id)
        self._busy = False
        return "ok"

    def pending_lines(self) -> list[dict[str, str]]:
        return self._chat_history.messages()

    def transcript(self, limit: int = 60) -> list[dict[str, str]]:
        # Messages are shown optimistically before the core's next sensing
        # pass persists them in the Loom.  Prefer this live session buffer so
        # a tab change or reload cannot make an in-flight conversation vanish.
        if self._messages:
            return list(self._messages[-limit:])
        from vigil.core.core import LEGACY_FALLBACK_REPLY

        core = self._core
        if core is None:
            return []
        lines: list[dict[str, str]] = []
        for entry in core.loom.window(limit + 200):
            if entry.get("context_key") != WEB_CONTEXT:
                continue
            kind = entry.get("kind")
            content = str(entry.get("content", ""))
            if kind == "event" and content.startswith("user (web):"):
                lines.append({"kind": "user", "text": content[len("user (web):"):].strip()})
            elif kind == "act" and entry.get("act_type") == "speak" and entry.get("speak_text"):
                reply = str(entry["speak_text"])
                if not (
                    reply == LEGACY_FALLBACK_REPLY
                    or (reply.startswith("The focus ") and "has already been handled" in reply)
                ):
                    lines.append({"kind": "vigil", "text": reply})
        return lines[-limit:]

    def set_paused(self, paused: bool) -> dict[str, bool]:
        """Pause or resume the shared core without stopping its surfaces."""
        core = self._core
        if core is None:
            raise RuntimeError("VIGIL core is not running")
        changed = bool(core.pause() if paused else core.resume())
        return {"paused": bool(core.is_paused()), "changed": changed}

    # --- durable engagements --------------------------------------------------
    def _agency(self) -> dict[str, Any]:
        runtime = self._runtime
        agency = getattr(runtime, "agency", None) if runtime is not None else None
        if not isinstance(agency, dict):
            raise RuntimeError("engagement runtime is not available")
        return agency

    def engagement_list(self) -> list[dict[str, Any]]:
        store = self._agency()["store"]
        wakes = store.active_wake_conditions()
        return [
            {
                "id": item.id, "status": item.status.value, "title": item.title,
                "goal_session_id": item.goal_session_id, "active_step_id": item.active_step_id,
                "updated_at": item.updated_at,
                "next_wake_conditions": [wake.type for wake in wakes if wake.engagement_id == item.id],
                "budget": store.budget_status(item.id),
            }
            for item in store.engagements()
        ]

    def engagement_show(self, engagement_id: str) -> dict[str, Any]:
        return self._agency()["store"].trace(engagement_id)

    def engagement_control(self, engagement_id: str, action: str, *, reason: str = "") -> dict[str, Any]:
        lifecycle = self._agency()["lifecycle"]
        if action == "pause":
            result = lifecycle.pause(engagement_id)
        elif action == "resume":
            result = lifecycle.resume(engagement_id)
        elif action == "cancel":
            result = lifecycle.abandon(engagement_id, reason or "cancelled by dashboard operator")
        else:
            raise ValueError("engagement action must be pause, resume, or cancel")
        self._hub.emit({"type": "engagement.updated", "engagement_id": result.id, "status": result.status.value})
        return {"id": result.id, "status": result.status.value}

    def autonomy_status(self) -> dict[str, Any]:
        agency = self._agency()
        store = agency["store"]
        return {
            "configured": bool(self._cfg.get("agency", "enabled", default=False)),
            "paused": store.autonomy_paused("local-owner"),
            "active_engagements": len(store.recoverable_engagements()),
        }

    def set_autonomy_paused(self, paused: bool) -> dict[str, Any]:
        agency = self._agency()
        agency["store"].governance.set_preference("local-owner", "agency_paused", paused, source="user")
        status = self.autonomy_status()
        self._hub.emit({"type": "autonomy.updated", **status})
        return status

    # --- status ---------------------------------------------------------------
    def clear_activity_history(self) -> None:
        self._hub.clear_history()

    def status(self) -> dict[str, Any]:
        warnings: list[str] = []
        provider = model = "-"
        runtime = self._runtime
        if runtime is not None:
            try:
                provider, model = runtime.registry.purpose_model("cortex")
            except Exception as exc:  # noqa: BLE001 - the status bar must never crash
                warnings.append(str(exc))
            if provider in ("openai", "anthropic") and not runtime.store.get(
                f"{provider}:api_key"
            ):
                warnings.append(f"no {provider} API key — use the Settings tab")
        snapshot = self._hub.snapshot()
        vision = self._vision_status()
        return {
            "phase": snapshot["phase"],
            "busy": bool(snapshot["active_llms"]) or self._busy,
            "paused": bool(getattr(self._core, "is_paused", lambda: False)()),
            "provider": provider,
            "model": model,
            "vision": vision,
            "vitals": self._vitals_snapshot(),
            "ticks": self._tick_count(),
            "loom": self._loom_count(),
            "sleeping": snapshot["sleeping"],
            "sleep_stage": snapshot["sleep_stage"],
            "approvals": len(self._approvals.pending()),
            "demesne": str(self._cfg.demesne_root),
            "warnings": warnings,
        }

    def _vision_status(self) -> bool:
        """Report the current cortex model's image-input support."""
        try:
            registry = self._registry()
            provider, model = registry.purpose_model("cortex")
            return asyncio.run_coroutine_threadsafe(
                supports_vision_live(provider, model, registry._client),
                self._loop,
            ).result(timeout=7.0)
        except Exception:  # noqa: BLE001 - the status bar must never crash
            return False

    def _vitals_snapshot(self) -> dict[str, Any]:
        core = self._core
        if core is None:
            return {}
        try:
            return core.vitals.snapshot()
        except Exception:  # noqa: BLE001
            return {}

    def _tick_count(self) -> int:
        core = self._core
        if core is None:
            return 0
        try:
            return int(core.state.tick_count)
        except Exception:  # noqa: BLE001
            return 0

    def _loom_count(self) -> int:
        core = self._core
        if core is None:
            return 0
        try:
            return core.loom.size()
        except Exception:  # noqa: BLE001
            return 0

    # --- configuration --------------------------------------------------------
    @property
    def config_rev(self) -> int:
        """Monotonic revision of the persisted operator configuration."""
        return self._config_rev

    # --- branding (localhost display name) ------------------------------------
    @property
    def display_name(self) -> str:
        """Product name shown on the localhost dashboard; defaults to VIGIL."""
        name = str(self._cfg.get("branding", "display_name", default="")).strip()
        return name or "VIGIL"

    def branding(self) -> dict[str, Any]:
        return {"display_name": self.display_name}

    def set_display_name(self, name: Any) -> dict[str, Any]:
        """Persist a localhost-only display-name override via the config channel."""
        cleaned = str(name or "").strip()
        if not cleaned:
            raise ValueError("display_name must be a non-empty string")
        if len(cleaned) > MAX_DISPLAY_NAME_CHARS:
            raise ValueError(f"display_name must be {MAX_DISPLAY_NAME_CHARS} characters or fewer")
        saved = self.save_config(data={"branding": {"display_name": cleaned}})
        log.info("web: display name set to %r", cleaned)
        return {"ok": True, "display_name": str(saved["branding"]["display_name"])}

    def branding_script_tag(self) -> str:
        """Head script exposing the display name to the dashboard bundle."""
        # Escape <, >, & so a crafted name can never close the script element.
        payload = (
            json.dumps(self.display_name, ensure_ascii=False)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
        )
        return (
            f'<script>window.__VIGIL_BRAND__ = {payload};</script><script src="/brand.js"></script>'
        )

    def config_safe(self) -> dict[str, Any]:
        return {
            "yaml": self._cfg.as_safe_yaml(),
            "data": _strip_secrets(copy.deepcopy(self._cfg.data)),
            "rev": self._config_rev,
        }

    def save_config(
        self,
        *,
        yaml_text: str | None = None,
        data: dict[str, Any] | None = None,
        base_rev: int | None = None,
    ) -> dict[str, Any]:
        if yaml_text is not None:
            loaded = yaml.safe_load(yaml_text) or {}
            if not isinstance(loaded, dict):
                raise ValueError("config YAML must be a mapping")
        elif data is not None:
            if not isinstance(data, dict):
                raise ValueError("config data must be a mapping")
            loaded = data
        else:
            raise ValueError("nothing to save")
        with self._config_lock:
            if base_rev is not None and int(base_rev) != self._config_rev:
                # The form was written against an older config.  Applying it
                # would silently revert permissions changed in the meantime,
                # so the operator must reload and re-apply instead.
                raise ConfigStaleError(
                    "settings changed elsewhere since this editor was loaded; "
                    "reload the settings and apply your edit again"
                )
            base = DEFAULTS if yaml_text is not None else self._cfg.data
            merged = _deep_merge(copy.deepcopy(base), loaded)
            validate_governance(merged.get("governance", {}))
            validate_config_data(merged)
            path = self._cfg.path or (self._cfg.demesne_root / "hearth" / "config.yaml")
            cfg = Config()
            cfg.data = merged
            cfg.path = path
            cfg.save(path)
            self._cfg.data = merged
            self._config_rev += 1
        core = self._core
        metronome = getattr(core, "metronome", None)
        if metronome is not None:
            metronome.interval_min = float(merged["metronome"]["interval_min_seconds"])
            metronome.interval_max = float(merged["metronome"]["interval_max_seconds"])
        log.info("web: config saved to %s (consent: config_edit)", path)
        return _strip_secrets(copy.deepcopy(merged))

    # --- secrets --------------------------------------------------------------
    def _settings_secret_fields(self) -> list[dict[str, Any]]:
        """Return CLI provider credentials and messaging integrations."""
        from vigil.web.provider_kit import secret_fields

        provider_fields = secret_fields()
        if provider_fields:
            legacy_keys = {
                "openai:api_key",
                "anthropic:api_key",
                "nim:api_key",
            }
            messaging_fields = [
                field for field in SECRET_FIELDS
                if field["key"] not in legacy_keys
            ]
            return [*provider_fields, *messaging_fields]
        return SECRET_FIELDS

    def secrets_status(self) -> dict[str, Any]:
        store = self._store()
        fields: list[dict[str, Any]] = []
        for field in self._settings_secret_fields():
            fields.append(
                {
                    "key": field["key"],
                    "label": field["label"],
                    "secret": field["secret"],
                    "stored": bool(store.get(field["key"])),
                    "provider": field.get("provider"),
                    "providerName": field.get("providerName"),
                    "envVar": field.get("envVar"),
                }
            )
        return {
            "backend": "encrypted-vault" if store.is_fallback() else "os-keyring",
            "fields": fields,
        }

    def set_secret(self, key: str, value: str) -> None:
        if key not in {f["key"] for f in self._settings_secret_fields()}:
            raise ValueError(f"unknown secret key {key!r}")
        self._store().set(key, str(value))
        log.info("web: secret updated for %s", key)

    def delete_secret(self, key: str) -> None:
        if key not in {f["key"] for f in self._settings_secret_fields()}:
            raise ValueError(f"unknown secret key {key!r}")
        self._store().delete(key)

    def _store(self) -> Any:
        if self._secrets is not None:
            return self._secrets
        from vigil.providers.secrets import SecretStore

        return SecretStore.detect(self._cfg.demesne_root / "vault")

    # --- approvals ------------------------------------------------------------
    def _executor(self) -> Any:
        runtime = self._runtime
        if runtime is None:
            return None
        executor = getattr(runtime, "executor", None)
        if executor is None:
            core = getattr(runtime, "core", None)
            executor = getattr(core, "executor", None) if core is not None else None
        return executor

    # --- permissions ----------------------------------------------------------
    def _live_mode(self) -> str:
        """The mode the shared executor is actually enforcing right now."""
        executor = self._executor()
        if executor is not None and hasattr(executor, "current_mode"):
            try:
                return str(executor.current_mode())
            except Exception:  # noqa: BLE001
                pass
        return self._cfg.permission_mode

    def get_permissions(self) -> dict[str, Any]:
        from vigil.web.permissions import build_snapshot

        return build_snapshot(
            mode=self._live_mode(),
            catalog=self.tool_catalog(),
            enabled=self.tools_enabled(),
            stored_overrides=self._cfg.sandbox_overrides(),
        )

    def set_permission_mode(
        self,
        mode: Any = None,
        overrides: Any = None,
        tools: list[str] | None = None,
    ) -> dict[str, Any]:
        """Apply a permission change atomically and persist it exactly once.

        Every field is validated before any live state is touched, so a
        rejected request cannot leave a half-applied policy behind.
        """
        from vigil.executor.tools import normalize_tools
        from vigil.web.permissions import (
            PermissionRequestError,
            normalize_mode,
            normalize_overrides,
        )

        wanted_mode = normalize_mode(mode)
        clean_overrides = normalize_overrides(overrides)
        clean_tools = normalize_tools(tools) if tools is not None else None
        if not wanted_mode and not clean_overrides and clean_tools is None:
            raise PermissionRequestError(
                "nothing to update: provide mode, overrides, or tools"
            )
        executor = self._executor()
        if executor is None:
            raise RuntimeError("no executor available")
        cfg = self._cfg
        if wanted_mode:
            executor.set_mode(wanted_mode)
            cfg.set_permission_mode(wanted_mode)
        for key, value in clean_overrides.items():
            cfg.set_sandbox_override(key, value)
        # Apply every validated live capability first, then persist the complete
        # operator decision once.  Saving mode/overrides and tools in separate
        # writes made one UI click perform two disk mutations and widened the
        # interval in which a transient localhost connection could report a
        # failed save even though the first half had already been applied.
        if clean_overrides and hasattr(executor, "apply_sandbox_overrides"):
            executor.apply_sandbox_overrides(cfg.sandbox_overrides())
        if clean_tools is not None:
            if hasattr(executor, "set_tools"):
                executor.set_tools(clean_tools)
            cfg.set_tools_enabled(sorted(clean_tools))
        self._persist_config()
        if clean_tools is not None:
            log.info("web: tools updated to %s (consent: config_edit)", sorted(clean_tools))
        return self.get_permissions()

    def _persist_config(self) -> None:
        """Write the in-memory config to disk under the same path rules as save_config."""
        path = self._cfg.path or (self._cfg.demesne_root / "hearth" / "config.yaml")
        self._cfg.path = path
        self._cfg.save(path)
        with self._config_lock:
            self._config_rev += 1

    # --- tool capabilities ----------------------------------------------------
    def tool_catalog(self) -> list[dict[str, Any]]:
        """Metadata for every tool the operator can enable or disable."""
        from vigil.executor.tools import tool_catalog

        return tool_catalog()

    def tools_enabled(self) -> set[str]:
        """The act types the shared executor currently allows."""
        executor = self._executor()
        if executor is not None and hasattr(executor, "enabled_tools"):
            try:
                return set(executor.enabled_tools())
            except Exception:  # noqa: BLE001
                pass
        return self._cfg.tools_enabled()

    def set_tools(self, enabled: list[str]) -> dict[str, Any]:
        """Apply a validated tool selection to the executor and config."""
        from vigil.executor.tools import normalize_tools

        tools = normalize_tools(enabled)
        executor = self._executor()
        if executor is not None and hasattr(executor, "set_tools"):
            executor.set_tools(tools)
        self._cfg.set_tools_enabled(sorted(tools))
        self._persist_config()
        log.info("web: tools updated to %s (consent: config_edit)", sorted(tools))
        return {"tools": sorted(tools), "catalog": self.tool_catalog()}

    # --- work areas -------------------------------------------------------------
    def _work_area_manager(self) -> Any:
        """The lazily-built registry backing the sandbox work-area settings."""
        if self._workarea_manager is not None:
            return self._workarea_manager
        from vigil.agent.store import GovernanceStore
        from vigil.executor.workareas import WorkAreaManager

        executor = self._executor()
        if executor is None:
            raise RuntimeError("no executor available")
        memory = getattr(self._runtime, "memory", None) or getattr(self._core, "memory", None)
        manager = WorkAreaManager(
            demesne_root=self._cfg.demesne_root,
            executor=executor,
            store=GovernanceStore(memory) if memory is not None else None,
            primary_workspace=getattr(executor, "workspace", None),
        )
        manager.ensure_primary()
        self._workarea_manager = manager
        return manager

    def get_work_areas(self) -> dict[str, Any]:
        from vigil.executor.workareas import build_snapshot

        return build_snapshot(self._work_area_manager())

    def update_work_area(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Apply one confirmed operator work-area change and persist it.

        The dashboard only sends ``confirm: true`` after its dialog, and the
        registry itself refuses every mutation without that flag, so a
        scripted request can never bypass the operator's explicit consent.
        """
        from vigil.executor.workareas import WorkAreaError, build_snapshot

        manager = self._work_area_manager()
        action = str(payload.get("action", "")).strip().lower()
        path = payload.get("path")
        mode = payload.get("mode")
        confirm = payload.get("confirm") is True
        if action == "add":
            manager.add(path, mode or "rw", confirm=confirm)
        elif action in {"mode", "change", "update"}:
            manager.set_mode(path, mode, confirm=confirm)
        elif action == "remove":
            manager.remove(path, confirm=confirm)
        else:
            raise WorkAreaError("action must be one of add, mode, remove")
        log.info("web: work area %s applied for %s (consent: config_edit)", action, path)
        return build_snapshot(manager)

    def pending_approvals(self) -> list[dict[str, Any]]:
        return self._approvals.pending()

    def decide_approval(self, proposal_id: str, ok: bool) -> bool:
        return self._approvals.decide(proposal_id, ok)

    # --- provider / model bindings --------------------------------------------
    def _registry(self) -> Any:
        runtime = self._runtime
        registry = getattr(runtime, "registry", None) if runtime is not None else None
        if registry is None:
            raise RuntimeError("provider registry is not available")
        return registry

    def bindings(self) -> dict[str, Any]:
        """Return the current routing mode and bindings in a UI-safe shape."""
        registry = self._registry()
        return {
            "model_switching_enabled": registry.model_switching_enabled,
            "default_binding": registry.default_binding(),
            "purposes": registry.purposes(),
        }

    def set_model_switching(self, enabled: bool) -> dict[str, Any]:
        """Persist the routing mode without asking for per-switch approval."""
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a JSON boolean")
        registry = self._registry()
        providers: dict[str, Any] = {"model_switching_enabled": enabled}
        if not enabled:
            provider, model = registry.purpose_model("cortex")
            providers.update({"default_provider": provider, "default_model": model})
        self.save_config(data={"providers": providers})
        return {"ok": True, **self.bindings()}

    def _run_on_core_loop(self, coro: Any, *, timeout: float = 30.0) -> Any:
        """Synchronously await ``coro`` on the loop that owns provider clients.

        ``httpx.AsyncClient`` keeps connection-pool resources bound to the event
        loop that first used them. The dashboard HTTP handlers run in separate
        threads, so using ``asyncio.run`` there creates a short-lived loop and
        leaves those resources attached to a closed loop. All registry I/O must
        therefore be scheduled on the persistent core loop.
        """
        loop = self._loop
        if loop is None or loop.is_closed() or not loop.is_running():
            coro.close()
            raise RuntimeError("core event loop is not running")
        if threading.current_thread() is self._thread:
            coro.close()
            raise RuntimeError("cannot synchronously wait on the core event loop")

        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except Exception:
            future.cancel()
            raise

    def list_models(self, provider: str) -> list[dict[str, Any]]:
        """Fetch models only from providers with a VIGIL completion contract."""
        provider = {"nvidia-nim": "nim"}.get(provider, provider)
        if not supports_completion(provider):
            raise ValueError(f"provider {provider!r} is not enabled for VIGIL completions")
        legacy = {"openai", "anthropic", "ollama", "nim", "openai_compatible"}

        def _with_capabilities(model: dict[str, Any]) -> dict[str, Any]:
            model_id = str(model.get("model") or model.get("id") or "")
            capabilities = model.get("capabilities")
            if isinstance(capabilities, dict) and "vision" in capabilities:
                vision = bool(capabilities["vision"])
            else:
                vision = supports_vision_sync(provider, model_id)
            return {
                **model,
                "capabilities": {
                    "vision": vision,
                },
            }

        if provider not in legacy and any(
            item.get("id") == provider for item in self.provider_catalog()
        ):
            return [
                _with_capabilities(model)
                for model in self.list_kit_models(provider)
                if not any(
                    token in str(model.get("model", model.get("id", ""))).lower()
                    for token in NON_COMPLETION_MODEL_TOKENS
                )
            ]
        registry = self._registry()
        models = self._run_on_core_loop(registry.fetch_models(provider))
        # OpenAI-compatible provider catalogs also advertise embeddings, safety
        # classifiers, vision-only endpoints, and other IDs that cannot serve
        # VIGIL text completions.  Never offer those IDs in the bind picker.
        return [
            _with_capabilities(model.to_dict())
            for model in models
            if not any(token in model.model_id.lower() for token in NON_COMPLETION_MODEL_TOKENS)
        ]

    def provider_catalog(self) -> list[dict[str, Any]]:
        """Return all providers that the settings UI can actually bind.

        The bundled provider-kit catalog is useful for third-party metadata, but
        native VIGIL providers must remain visible even when the Node catalog
        cannot be loaded in a packaged/local-host deployment.
        """
        from vigil.providers.registry import ENDPOINTS
        from vigil.web.provider_kit import providers

        catalog = [
            provider for provider in providers()
            if supports_completion(str(provider.get("id") or ""))
        ]
        existing = {str(provider.get("id") or "") for provider in catalog}
        native = {
            "openai": ("OpenAI", ENDPOINTS["openai"]),
            "anthropic": ("Anthropic", ENDPOINTS["anthropic"]),
            "mistral": ("Mistral AI", ENDPOINTS["mistral"]),
            "nvidia-nim": ("NVIDIA NIM", ENDPOINTS["nim"]),
            "openrouter": ("OpenRouter", ENDPOINTS["openrouter"]),
            "ollama": ("Ollama", ENDPOINTS["ollama"]),
        }
        for provider_id, (name, base_url) in native.items():
            if provider_id not in existing:
                catalog.append(
                    {
                        "id": provider_id,
                        "name": name,
                        "apiStyle": "openai" if provider_id not in {"anthropic", "ollama"} else provider_id,
                        "baseUrl": base_url,
                        "envVars": [],
                        "docs": None,
                    }
                )
        return catalog

    def list_kit_models(self, provider: str) -> list[dict[str, Any]]:
        """Fetch kit-provider models with saved CLI environment values."""
        from vigil.web.provider_kit import models, secret_key

        store = self._store()
        values: dict[str, str] = {}
        for item in self.provider_catalog():
            if item.get("id") != provider:
                continue
            for raw_env_name in item.get("envVars", []):
                env_name = str(raw_env_name)
                value = store.get(secret_key(provider, env_name))
                if value:
                    values[env_name] = value
            break
        return models(provider, values)

    def bind_model(self, purpose: str, provider: str, model_id: str) -> dict[str, Any]:
        """Bind a model through the explicit web consent channel."""
        from vigil.providers.registry import normalize_provider
        purpose = str(purpose).strip()
        provider = normalize_provider(provider)
        model_id = str(model_id).strip()
        if not purpose:
            raise ValueError("purpose is required")
        if not model_id:
            raise ValueError("model is required")
        registry = self._registry()
        registry.bind(purpose, provider=provider, model_id=model_id, consent_channel="web")
        if not registry.model_switching_enabled:
            self.save_config(data={"providers": {"default_provider": provider, "default_model": model_id}})
        return {"ok": True, "purpose": purpose, "provider": provider, "model": model_id, "bindings": self.bindings()}

    @property
    def hub(self) -> ActivityHub:
        return self._hub

    @property
    def core(self) -> Any:
        return self._core

    @property
    def cfg(self) -> Config:
        return self._cfg


    def set_lang(self, lang: str) -> None:
        if lang in TRANSLATIONS:
            self._lang = lang

    @property
    def lang(self) -> str:
        return self._lang

    def translations(self) -> dict[str, Any]:
        t = TRANSLATIONS.get(self._lang, TRANSLATIONS["en"])
        return {
            "lang": self._lang,
            "labels": _LANG_LABELS,
            "strings": t,
            "supported": list(TRANSLATIONS.keys()),
        }

    def shell_html(self) -> str:
        from pathlib import Path
        index = Path(__file__).resolve().parent / "static" / "index.html"
        raw = index.read_text(encoding="utf-8")
        raw = raw.replace('<html lang="en"', f'<html lang="{self._lang}"', 1)
        raw = raw.replace(
            "</head>",
            f'<script>window.__VIGIL_LANG__ = "{self._lang}"; '
            f"window.__VIGIL_TRANSLATIONS__ = {json.dumps(TRANSLATIONS, ensure_ascii=False)};</script>"
            f"{self.branding_script_tag()}</head>",
            1,
        )
        return raw

class _WebAckAdapter:
    """Minimal ack adapter for the web channel (typing-only acks)."""

    channel = "web"

    def __init__(self, speak_sink: Any) -> None:
        self._speak_sink = speak_sink

    async def send(self, payload: Any) -> dict[str, Any]:
        await self._speak_sink(
            {"context_key": getattr(payload, "context_key", ""), "text": getattr(payload, "text", "")}
        )
        return {"status": "ok"}

    async def send_chunk(
        self,
        chunk: str,
        *,
        context_key: str,
        silent: bool = False,
        group: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self.send(
            type("Payload", (), {"text": chunk, "context_key": context_key, "options": {}})()
        )

    async def get_profile(self, external_id: str) -> dict[str, Any]:
        return {}

    async def send_typing(self, context_key: str) -> dict[str, Any]:
        return {}


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _strip_secrets(node: Any) -> Any:
    if isinstance(node, dict):
        for key in list(node):
            lowered = str(key).lower()
            if any(tag in lowered for tag in _SECRET_TAGS):
                node[key] = "[REDACTED]"
            else:
                _strip_secrets(node[key])
    elif isinstance(node, list):
        for item in node:
            _strip_secrets(item)
    return node


def _supported_langs() -> list[str]:
    return list(TRANSLATIONS.keys())


def supported_langs() -> list[str]:
    return list(TRANSLATIONS.keys())

# Settings center additions: the UI uses the same language selector as the rest
# of the console, while these keys cover the newer settings layout.
TRANSLATIONS["zh"].update({
    "settings_center_title": "\u8bbe\u7f6e\u4e2d\u5fc3", "settings_center_subtitle": "\u9009\u62e9 VIGIL \u4f7f\u7528\u7684\u914d\u7f6e\uff0c\u65e0\u9700\u7f16\u8f91\u914d\u7f6e\u6587\u4ef6\u5373\u53ef\u5207\u6362\u6a21\u578b\u3002", "settings_ready": "\u51c6\u5907\u914d\u7f6e",
    "setup_step_model": "\u9009\u62e9\u6a21\u578b", "setup_step_model_hint": "\u9009\u62e9\u63d0\u4f9b\u5546\u548c\u6a21\u578b", "setup_step_key": "\u8fde\u63a5\u8bbf\u95ee", "setup_step_key_hint": "\u9700\u8981\u65f6\u6dfb\u52a0 API \u5bc6\u94a5", "setup_step_live": "\u5b89\u5168\u8fd0\u884c", "setup_step_live_hint": "\u6743\u9650\u59cb\u7ec8\u660e\u786e",
    "settings_sections": "\u8bbe\u7f6e", "nav_model": "\u6a21\u578b\u4e2d\u5fc3", "nav_model_hint": "\u5373\u65f6\u5207\u6362", "nav_provider": "\u63d0\u4f9b\u5546\u8bbf\u95ee", "nav_provider_hint": "\u5bc6\u94a5\u548c\u8fde\u63a5", "nav_behavior": "\u884c\u4e3a", "nav_behavior_hint": "\u8ba1\u65f6\u548c\u56de\u590d", "nav_permissions": "\u6743\u9650", "nav_permissions_hint": "\u5b89\u5168\u8fb9\u754c", "nav_advanced": "\u9ad8\u7ea7", "nav_advanced_hint": "\u539f\u59cb\u914d\u7f6e",
    "settings_tip_title": "\u7b2c\u4e00\u6b21\u4f7f\u7528\uff1f", "settings_tip_body": "\u4ece\u6a21\u578b\u4e2d\u5fc3\u5f00\u59cb\uff0c\u5176\u4ed6\u8bbe\u7f6e\u53ef\u4ee5\u4fdd\u6301\u9ed8\u8ba4\u3002", "section_01": "01 / \u6a21\u578b\u4e2d\u5fc3", "model_center_title": "VIGIL \u5e94\u8be5\u4f7f\u7528\u4ec0\u4e48\u601d\u8003\uff1f", "model_center_subtitle": "\u9009\u62e9\u89d2\u8272\u548c\u63d0\u4f9b\u5546\uff0c\u9884\u89c8\u6a21\u578b\u540e\u5e94\u7528\u3002", "refresh_models": "\u5237\u65b0", "current_model": "\u5f53\u524d\u6a21\u578b", "current_model_hint": "\u9009\u62e9\u89d2\u8272\u4ee5\u67e5\u770b\u5f53\u524d\u6a21\u578b", "active_badge": "\u5f53\u524d", "step_role": "\u6b65\u9aa4 1 \u00b7 \u89d2\u8272", "step_model": "\u6b65\u9aa4 2 \u00b7 \u6a21\u578b", "model_preview_hint": "\u9009\u62e9\u63d0\u4f9b\u5546\u4ee5\u52a0\u8f7d\u53ef\u7528\u6a21\u578b\u3002", "apply_model": "\u5e94\u7528\u6a21\u578b", "all_bindings": "VIGIL \u89d2\u8272", "binding_list_hint": "\u6bcf\u4e2a\u89d2\u8272\u53ef\u4ee5\u4f7f\u7528\u4e0d\u540c\u6a21\u578b",
    "section_02": "02 / \u63d0\u4f9b\u5546\u8bbf\u95ee", "provider_access_title": "\u8fde\u63a5\u4f60\u7684\u63d0\u4f9b\u5546", "provider_access_subtitle": "\u5bc6\u94a5\u4f1a\u5b89\u5168\u5b58\u50a8\uff0c\u7edd\u4e0d\u4f1a\u5199\u5165 config.yaml\u3002", "secure_storage": "\u5b89\u5168\u5b58\u50a8", "optional_label": "\u53ef\u9009", "section_03": "03 / \u884c\u4e3a", "behavior_title": "\u8c03\u6574 VIGIL \u7684\u884c\u4e3a", "behavior_subtitle": "\u9ed8\u8ba4\u503c\u9002\u5408\u4f5c\u4e3a\u8d77\u70b9\uff0c\u8bf7\u4ec5\u4fee\u6539\u4e86\u89e3\u539f\u56e0\u7684\u9879\u76ee\u3002", "section_04": "04 / \u5b89\u5168", "permissions_subtitle": "\u5efa\u8bae\u65b0\u7528\u6237\u4f7f\u7528\u7b56\u7565\u6a21\u5f0f\uff0c\u64cd\u4f5c\u6267\u884c\u524d\u53ef\u4ee5\u5ba1\u6838\u3002", "section_05": "05 / \u9ad8\u7ea7",
    "metro_min": "\u8282\u62cd\u5668\u6700\u5c0f\u503c\uff08\u79d2\uff09", "metro_max": "\u8282\u62cd\u5668\u6700\u5927\u503c\uff08\u79d2\uff09", "ack_timeout": "\u786e\u8ba4\u8d85\u65f6\uff08\u79d2\uff09", "retries_label": "Cortex \u89e3\u6790\u91cd\u8bd5\u6b21\u6570", "ack_override": "\u786e\u8ba4\u6a21\u578b\u8986\u76d6", "perm_mode_label": "\u6743\u9650\u6a21\u5f0f", "mode_policy": "\u7b56\u7565", "mode_auto": "\u81ea\u52a8", "mode_god": "\u5b8c\u5168\u63a7\u5236", "apply_permissions": "\u5e94\u7528\u6743\u9650", "adv_hint": "\u539f\u59cb\u914d\u7f6e \u2014 \u4ec5\u7528\u4e8e\u4e0a\u65b9\u672a\u8986\u76d6\u7684\u8bbe\u7f6e", "yaml_reload": "\u653e\u5f03\u7f16\u8f91\u5e76\u91cd\u65b0\u52a0\u8f7d",
})

TRANSLATIONS["ja"].update({
    "settings_center_title": "\u8a2d\u5b9a\u30bb\u30f3\u30bf\u30fc", "settings_center_subtitle": "VIGIL \u304c\u4f7f\u3046\u8a2d\u5b9a\u3092\u9078\u3079\u307e\u3059\u3002\u8a2d\u5b9a\u30d5\u30a1\u30a4\u30eb\u3092\u7de8\u96c6\u305b\u305a\u306b\u30e2\u30c7\u30eb\u3092\u5207\u308a\u66ff\u3048\u3089\u308c\u307e\u3059\u3002", "settings_ready": "\u8a2d\u5b9a\u306e\u6e96\u5099\u5b8c\u4e86",
    "setup_step_model": "\u30e2\u30c7\u30eb\u3092\u9078\u3076", "setup_step_model_hint": "\u30d7\u30ed\u30d0\u30a4\u30c0\u3068\u30e2\u30c7\u30eb\u3092\u9078\u629e", "setup_step_key": "\u30a2\u30af\u30bb\u30b9\u3092\u63a5\u7d9a", "setup_step_key_hint": "\u5fc5\u8981\u306b\u5fdc\u3058\u3066 API \u30ad\u30fc\u3092\u8ffd\u52a0", "setup_step_live": "\u5b89\u5168\u306b\u5b9f\u884c", "setup_step_live_hint": "\u6a29\u9650\u306f\u5e38\u306b\u660e\u793a\u3055\u308c\u307e\u3059",
    "settings_sections": "\u8a2d\u5b9a", "nav_model": "\u30e2\u30c7\u30eb\u30bb\u30f3\u30bf\u30fc", "nav_model_hint": "\u3059\u3050\u306b\u5207\u308a\u66ff\u3048", "nav_provider": "\u30d7\u30ed\u30d0\u30a4\u30c0\u30a2\u30af\u30bb\u30b9", "nav_provider_hint": "\u30ad\u30fc\u3068\u63a5\u7d9a", "nav_behavior": "\u52d5\u4f5c", "nav_behavior_hint": "\u30bf\u30a4\u30df\u30f3\u30b0\u3068\u8fd4\u4fe1", "nav_permissions": "\u6a29\u9650", "nav_permissions_hint": "\u5b89\u5168\u5883\u754c", "nav_advanced": "\u8a73\u7d30\u8a2d\u5b9a", "nav_advanced_hint": "\u751f\u306e\u8a2d\u5b9a",
    "settings_tip_title": "\u521d\u3081\u3066\u3067\u3059\u304b\uff1f", "settings_tip_body": "\u307e\u305a\u30e2\u30c7\u30eb\u30bb\u30f3\u30bf\u30fc\u304b\u3089\u59cb\u3081\u307e\u3057\u3087\u3046\u3002\u305d\u306e\u4ed6\u306f\u521d\u671f\u5024\u306e\u307e\u307e\u3067\u69cb\u3044\u307e\u305b\u3093\u3002", "section_01": "01 / \u30e2\u30c7\u30eb\u30bb\u30f3\u30bf\u30fc", "model_center_title": "VIGIL \u306f\u4f55\u3067\u601d\u8003\u3057\u307e\u3059\u304b\uff1f", "model_center_subtitle": "\u5f79\u5272\u3068\u30d7\u30ed\u30d0\u30a4\u30c0\u3092\u9078\u3073\u3001\u5229\u7528\u53ef\u80fd\u306a\u30e2\u30c7\u30eb\u3092\u78ba\u8a8d\u3057\u3066\u9069\u7528\u3057\u307e\u3059\u3002", "refresh_models": "\u66f4\u65b0", "current_model": "\u73fe\u5728\u306e\u30e2\u30c7\u30eb", "current_model_hint": "\u5f79\u5272\u3092\u9078\u3076\u3068\u73fe\u5728\u306e\u30e2\u30c7\u30eb\u3092\u78ba\u8a8d\u3067\u304d\u307e\u3059", "active_badge": "\u6709\u52b9", "step_role": "\u30b9\u30c6\u30c3\u30d7 1 \u00b7 \u5f79\u5272", "step_model": "\u30b9\u30c6\u30c3\u30d7 2 \u00b7 \u30e2\u30c7\u30eb", "model_preview_hint": "\u30d7\u30ed\u30d0\u30a4\u30c0\u3092\u9078\u3076\u3068\u5229\u7528\u53ef\u80fd\u306a\u30e2\u30c7\u30eb\u3092\u8aad\u307f\u8fbc\u307f\u307e\u3059\u3002", "apply_model": "\u30e2\u30c7\u30eb\u3092\u9069\u7528", "all_bindings": "VIGIL \u306e\u5f79\u5272", "binding_list_hint": "\u5f79\u5272\u3054\u3068\u306b\u7570\u306a\u308b\u30e2\u30c7\u30eb\u3092\u4f7f\u3048\u307e\u3059",
    "section_02": "02 / \u30d7\u30ed\u30d0\u30a4\u30c0\u30a2\u30af\u30bb\u30b9", "provider_access_title": "\u30d7\u30ed\u30d0\u30a4\u30c0\u3092\u63a5\u7d9a", "provider_access_subtitle": "\u30ad\u30fc\u306f\u5b89\u5168\u306b\u4fdd\u5b58\u3055\u308c\u3001config.yaml \u306b\u66f8\u304d\u8fbc\u307e\u308c\u307e\u305b\u3093\u3002", "secure_storage": "\u5b89\u5168\u306a\u4fdd\u5b58\u9818\u57df", "optional_label": "\u4efb\u610f", "section_03": "03 / \u52d5\u4f5c", "behavior_title": "VIGIL \u306e\u52d5\u4f5c\u3092\u6574\u3048\u308b", "behavior_subtitle": "\u521d\u671f\u5024\u306f\u3088\u3044\u51fa\u767a\u70b9\u3067\u3059\u3002\u7406\u7531\u3092\u7406\u89e3\u3057\u3066\u3044\u308b\u9805\u76ee\u3060\u3051\u5909\u66f4\u3057\u3066\u304f\u3060\u3055\u3044\u3002", "section_04": "04 / \u5b89\u5168", "permissions_subtitle": "\u521d\u3081\u3066\u306e\u65b9\u306b\u306f\u30dd\u30ea\u30b7\u30fc\u30e2\u30fc\u30c9\u3092\u304a\u3059\u3059\u3081\u3057\u307e\u3059\u3002\u5b9f\u884c\u524d\u306b\u64cd\u4f5c\u3092\u78ba\u8a8d\u3067\u304d\u307e\u3059\u3002", "section_05": "05 / \u8a73\u7d30",
    "metro_min": "\u30e1\u30c8\u30ed\u30ce\u30fc\u30e0\u6700\u5c0f\u5024\uff08\u79d2\uff09", "metro_max": "\u30e1\u30c8\u30ed\u30ce\u30fc\u30e0\u6700\u5927\u5024\uff08\u79d2\uff09", "ack_timeout": "\u78ba\u8a8d\u30bf\u30a4\u30e0\u30a2\u30a6\u30c8\uff08\u79d2\uff09", "retries_label": "Cortex \u306e\u89e3\u6790\u30ea\u30c8\u30e9\u30a4\u56de\u6570", "ack_override": "\u78ba\u8a8d\u30e2\u30c7\u30eb\u306e\u4e0a\u66f8\u304d", "perm_mode_label": "\u6a29\u9650\u30e2\u30fc\u30c9", "mode_policy": "\u30dd\u30ea\u30b7\u30fc", "mode_auto": "\u81ea\u52d5", "mode_god": "\u5b8c\u5168\u5236\u5fa1", "apply_permissions": "\u6a29\u9650\u3092\u9069\u7528", "adv_hint": "\u751f\u306e\u8a2d\u5b9a \u2014 \u4e0a\u3067\u6271\u3063\u3066\u3044\u306a\u3044\u9805\u76ee\u306e\u307f", "yaml_reload": "\u7de8\u96c6\u3092\u7834\u68c4\u3057\u3066\u518d\u8aad\u307f\u8fbc\u307f",
})

TRANSLATIONS["en"].update({
    "settings_center_title": "Settings center", "settings_center_subtitle": "Choose what VIGIL uses. You can switch models without editing config files.", "settings_ready": "ready to configure",
    "setup_step_model": "Choose a model", "setup_step_model_hint": "Select a provider and model", "setup_step_key": "Connect access", "setup_step_key_hint": "Add an API key when needed", "setup_step_live": "Run safely", "setup_step_live_hint": "Permissions stay explicit",
    "settings_sections": "SETTINGS", "nav_model": "Model center", "nav_model_hint": "Switch instantly", "nav_provider": "Provider access", "nav_provider_hint": "Keys and connection", "nav_behavior": "Behavior", "nav_behavior_hint": "Timing and replies", "nav_permissions": "Permissions", "nav_permissions_hint": "Safety boundaries", "nav_advanced": "Advanced", "nav_advanced_hint": "Raw config",
    "settings_tip_title": "New here?", "settings_tip_body": "Start with Model center. Everything else can stay on its default.", "section_01": "01 / MODEL CENTER", "model_center_title": "What should VIGIL think with?", "model_center_subtitle": "Pick a role, choose a provider, preview available models, then apply.", "refresh_models": "refresh", "current_model": "CURRENT MODEL", "current_model_hint": "Choose a role to see its active model", "active_badge": "ACTIVE", "step_role": "STEP 1 - ROLE", "step_model": "STEP 2 - MODEL", "model_preview_hint": "Select a provider to load its available models.", "apply_model": "apply model", "all_bindings": "VIGIL roles", "binding_list_hint": "Each role can use a different model",
    "section_02": "02 / PROVIDER ACCESS", "provider_access_title": "Connect your providers", "provider_access_subtitle": "Keys are stored securely and never written into config.yaml.", "secure_storage": "secure storage", "optional_label": "optional", "section_03": "03 / BEHAVIOR", "behavior_title": "Make VIGIL feel right", "behavior_subtitle": "Defaults are a good starting point. Change these only when you know why.", "section_04": "04 / SAFETY", "permissions_subtitle": "Policy mode is recommended for new users. You can always review actions before they run.", "section_05": "05 / ADVANCED",
    "metro_min": "metronome min (s)", "metro_max": "metronome max (s)", "ack_timeout": "ack timeout (s)", "retries_label": "cortex parse retries", "ack_override": "ack model override", "perm_mode_label": "permission mode", "mode_policy": "policy", "mode_auto": "auto", "mode_god": "god", "apply_permissions": "apply permissions", "adv_hint": "raw config - only for settings not covered above", "yaml_reload": "discard edits and reload",
})

TRANSLATIONS["en"].update({
    "provider": "Provider", "model": "Model", "fetch_models": "fetch models...", "role_cortex": "Cortex", "role_undercurrent": "Undercurrent", "role_savants": "Savants", "role_letters": "Letters", "role_cortex_hint": "Main reasoning and conversation", "role_undercurrent_hint": "Background impulses", "role_savants_hint": "Specialist thinking", "role_letters_hint": "Writing and long-form output", "role_active": "active", "role_not_configured": "not configured", "provider_loading": "Loading models...", "provider_failed": "Could not load models. Check the provider key or connection.", "model_selected": "Ready to apply this model.", "no_models": "No models were returned by this provider.", "model_context": "context", "model_tier": "tier", "live_check": "live check", "edit": "choose", "enabled": "enabled", "locked_off": "locked off", "governance_auto_model_switching": "automatic model switching", "governance_auto_tuning": "automatic tuning", "perm_desc_policy": "HIGH/CRITICAL acts require explicit operator approval (default)", "perm_desc_auto": "Actions run automatically within policy limits", "perm_desc_god": "All actions run without approval. Use only in a trusted environment.",
})
TRANSLATIONS["zh"].update({
    "provider": "\u63d0\u4f9b\u5546", "model": "\u6a21\u578b", "fetch_models": "\u83b7\u53d6\u6a21\u578b...", "role_cortex": "\u6838\u5fc3", "role_undercurrent": "\u6f5c\u6d41", "role_savants": "\u4e13\u5bb6", "role_letters": "\u5199\u4f5c", "role_cortex_hint": "\u4e3b\u8981\u63a8\u7406\u548c\u5bf9\u8bdd", "role_undercurrent_hint": "\u540e\u53f0\u51b2\u52a8", "role_savants_hint": "\u4e13\u4e1a\u601d\u8003", "role_letters_hint": "\u5199\u4f5c\u4e0e\u957f\u7bc7\u8f93\u51fa", "role_active": "\u5df2\u542f\u7528", "role_not_configured": "\u672a\u914d\u7f6e", "provider_loading": "\u6b63\u5728\u52a0\u8f7d\u6a21\u578b...", "provider_failed": "\u65e0\u6cd5\u52a0\u8f7d\u6a21\u578b\u3002\u8bf7\u68c0\u67e5\u63d0\u4f9b\u5546\u5bc6\u94a5\u6216\u8fde\u63a5\u3002", "model_selected": "\u8be5\u6a21\u578b\u5df2\u53ef\u5e94\u7528\u3002", "no_models": "\u8be5\u63d0\u4f9b\u5546\u6ca1\u6709\u8fd4\u56de\u6a21\u578b\u3002", "model_context": "\u4e0a\u4e0b\u6587", "model_tier": "\u5c42\u7ea7", "live_check": "\u5b9e\u65f6\u68c0\u67e5", "edit": "\u9009\u62e9", "enabled": "\u5df2\u542f\u7528", "locked_off": "\u5df2\u9501\u5b9a", "governance_auto_model_switching": "\u81ea\u52a8\u5207\u6362\u6a21\u578b", "governance_auto_tuning": "\u81ea\u52a8\u8c03\u4f18", "perm_desc_policy": "HIGH/CRITICAL \u64cd\u4f5c\u9700\u8981\u64cd\u4f5c\u5458\u660e\u786e\u6279\u51c6\uff08\u9ed8\u8ba4\uff09", "perm_desc_auto": "\u5728\u7b56\u7565\u9650\u5236\u5185\u81ea\u52a8\u6267\u884c\u64cd\u4f5c", "perm_desc_god": "\u6240\u6709\u64cd\u4f5c\u90fd\u65e0\u9700\u6279\u51c6\u3002\u4ec5\u5728\u53d7\u4fe1\u4efb\u7684\u73af\u5883\u4e2d\u4f7f\u7528\u3002",
})
TRANSLATIONS["ja"].update({
    "provider": "\u30d7\u30ed\u30d0\u30a4\u30c0", "model": "\u30e2\u30c7\u30eb", "fetch_models": "\u30e2\u30c7\u30eb\u3092\u53d6\u5f97...", "role_cortex": "\u30b3\u30fc\u30c6\u30c3\u30af\u30b9", "role_undercurrent": "\u30a2\u30f3\u30c0\u30fc\u30ab\u30ec\u30f3\u30c8", "role_savants": "\u30b5\u30f4\u30a1\u30f3", "role_letters": "\u30ec\u30bf\u30fc", "role_cortex_hint": "\u4e3b\u306a\u63a8\u8ad6\u3068\u5bfe\u8a71", "role_undercurrent_hint": "\u30d0\u30c3\u30af\u30b0\u30e9\u30a6\u30f3\u30c9\u306e\u885d\u52d5", "role_savants_hint": "\u5c02\u9580\u7684\u306a\u601d\u8003", "role_letters_hint": "\u57f7\u7b46\u3068\u9577\u6587\u306e\u51fa\u529b", "role_active": "\u6709\u52b9", "role_not_configured": "\u672a\u8a2d\u5b9a", "provider_loading": "\u30e2\u30c7\u30eb\u3092\u8aad\u307f\u8fbc\u307f\u4e2d...", "provider_failed": "\u30e2\u30c7\u30eb\u3092\u8aad\u307f\u8fbc\u3081\u307e\u305b\u3093\u3002\u30d7\u30ed\u30d0\u30a4\u30c0\u306e\u30ad\u30fc\u307e\u305f\u306f\u63a5\u7d9a\u3092\u78ba\u8a8d\u3057\u3066\u304f\u3060\u3055\u3044\u3002", "model_selected": "\u3053\u306e\u30e2\u30c7\u30eb\u306f\u9069\u7528\u3067\u304d\u307e\u3059\u3002", "no_models": "\u3053\u306e\u30d7\u30ed\u30d0\u30a4\u30c0\u304b\u3089\u30e2\u30c7\u30eb\u304c\u8fd4\u3055\u308c\u307e\u305b\u3093\u3067\u3057\u305f\u3002", "model_context": "\u30b3\u30f3\u30c6\u30ad\u30b9\u30c8", "model_tier": "\u30c6\u30a3\u30a2", "live_check": "\u7a3c\u50cd\u78ba\u8a8d", "edit": "\u9078\u629e", "enabled": "\u6709\u52b9", "locked_off": "\u30ed\u30c3\u30af\u4e2d", "governance_auto_model_switching": "\u81ea\u52d5\u30e2\u30c7\u30eb\u5207\u308a\u66ff\u3048", "governance_auto_tuning": "\u81ea\u52d5\u30c1\u30e5\u30fc\u30cb\u30f3\u30b0", "perm_desc_policy": "HIGH/CRITICAL \u306e\u64cd\u4f5c\u306b\u306f\u660e\u793a\u7684\u306a\u627f\u8a8d\u304c\u5fc5\u8981\u3067\u3059\uff08\u30c7\u30d5\u30a9\u30eb\u30c8\uff09", "perm_desc_auto": "\u30dd\u30ea\u30b7\u30fc\u306e\u7bc4\u56f2\u5185\u3067\u64cd\u4f5c\u3092\u81ea\u52d5\u5b9f\u884c\u3057\u307e\u3059", "perm_desc_god": "\u3059\u3079\u3066\u306e\u64cd\u4f5c\u3092\u627f\u8a8d\u306a\u3057\u3067\u5b9f\u884c\u3057\u307e\u3059\u3002\u4fe1\u983c\u3067\u304d\u308b\u74b0\u5883\u3067\u306e\u307f\u4f7f\u7528\u3057\u3066\u304f\u3060\u3055\u3044\u3002",
})

TRANSLATIONS["en"].update({"governance_allow_auto_model_switching": "automatic model switching", "governance_allow_auto_tuning": "automatic tuning"})
TRANSLATIONS["zh"].update({"governance_allow_auto_model_switching": "\u81ea\u52a8\u5207\u6362\u6a21\u578b", "governance_allow_auto_tuning": "\u81ea\u52a8\u8c03\u4f18"})
TRANSLATIONS["ja"].update({"governance_allow_auto_model_switching": "\u81ea\u52d5\u30e2\u30c7\u30eb\u5207\u308a\u66ff\u3048", "governance_allow_auto_tuning": "\u81ea\u52d5\u30c1\u30e5\u30fc\u30cb\u30f3\u30b0"})

# Thinking level lives beside provider/model in the Model Center frame.
TRANSLATIONS["en"].update(
    {
        "thinking_level": "LLM thinking level",
        "thinking_low": "low",
        "thinking_medium": "medium",
        "thinking_high": "high",
        "thinking_level_hint": "Controls reasoning effort for compatible models.",
    }
)
TRANSLATIONS["zh"].update(
    {
        "thinking_level": "LLM \u63a8\u7406\u7b49\u7ea7",
        "thinking_low": "\u4f4e",
        "thinking_medium": "\u4e2d",
        "thinking_high": "\u9ad8",
        "thinking_level_hint": "\u63a7\u5236\u517c\u5bb9\u6a21\u578b\u7684\u63a8\u7406\u5f3a\u5ea6\u3002",
    }
)
TRANSLATIONS["ja"].update(
    {
        "thinking_level": "LLM \u63a8\u8ad6\u30ec\u30d9\u30eb",
        "thinking_low": "\u4f4e",
        "thinking_medium": "\u4e2d",
        "thinking_high": "\u9ad8",
        "thinking_level_hint": "\u5bfe\u5fdc\u30e2\u30c7\u30eb\u306e\u63a8\u8ad6\u306e\u5f37\u3055\u3092\u8abf\u6574\u3057\u307e\u3059\u3002",
    }
)

TRANSLATIONS["en"].update({
    "show_more_providers": "Show more providers",
    "additional_providers": "additional providers",
    "return_to_compact": "Return to compact view",
})
TRANSLATIONS["zh"].update({
    "show_more_providers": "\u663e\u793a\u66f4\u591a\u63d0\u4f9b\u5546",
    "additional_providers": "\u4e2a\u5176\u4ed6\u63d0\u4f9b\u5546",
    "return_to_compact": "\u8fd4\u56de\u7b80\u6d01\u89c6\u56fe",
})
TRANSLATIONS["ja"].update({
    "show_more_providers": "\u305d\u306e\u4ed6\u306e\u30d7\u30ed\u30d0\u30a4\u30c0\u3092\u8868\u793a",
    "additional_providers": "\u4ef6\u306e\u8ffd\u52a0\u30d7\u30ed\u30d0\u30a4\u30c0",
    "return_to_compact": "\u30b3\u30f3\u30d1\u30af\u30c8\u8868\u793a\u306b\u623b\u3059",
})


# Settings navigation: reply-notification section
TRANSLATIONS["en"].update({
    "nav_notifications": "Sound notifications",
    "nav_notifications_hint": "Alerts and volume",
})
TRANSLATIONS["zh"].update({
    "nav_notifications": "\u58f0\u97f3\u901a\u77e5",
    "nav_notifications_hint": "\u63d0\u793a\u97f3\u548c\u97f3\u91cf",
})
TRANSLATIONS["ja"].update({
    "nav_notifications": "\u97f3\u58f0\u901a\u77e5",
    "nav_notifications_hint": "\u52b9\u679c\u97f3\u3068\u97f3\u91cf",
})

# Late-added settings copy kept alongside the static picker labels.
TRANSLATIONS["en"].update({"search_models": "Search models"})
TRANSLATIONS["zh"].update({"search_models": "\\u641c\\u7d22\\u6a21\\u578b"})
TRANSLATIONS["ja"].update({"search_models": "\\u30e2\\u30c7\\u30eb\\u3092\\u691c\\u7d22"})

# Per-tool access permissions (permissions section).
TRANSLATIONS["en"].update({
    "tools_label": "tool access",
    "tools_hint": "Grant or deny VIGIL access to each tool, per basic function — shell commands, file edits, messaging, and more. Tools without access are refused on every surface.",
    "tools_group_system": "system access",
    "tools_group_files": "file work",
    "tools_group_messaging": "messaging",
    "tools_group_memory": "memory",
    "tools_group_cognition": "cognition",
    "tools_granted": "access granted",
    "tools_denied": "access denied",
    "tools_grant_all": "grant all",
    "tools_clear_all": "clear all",
})
TRANSLATIONS["zh"].update({
    "tools_label": "\u5de5\u5177\u8bbf\u95ee\u6743\u9650",
    "tools_hint": "\u9010\u9879\u6388\u4e88\u6216\u62d2\u7edd VIGIL \u5bf9\u6bcf\u4e2a\u5de5\u5177\u7684\u8bbf\u95ee\u6743\u9650\u2014\u2014\u5982\u6267\u884c shell \u547d\u4ee4\u3001\u7f16\u8f91\u6587\u4ef6\u3001\u53d1\u9001\u6d88\u606f\u7b49\u57fa\u7840\u529f\u80fd\u3002\u672a\u83b7\u5f97\u8bbf\u95ee\u6743\u9650\u7684\u5de5\u5177\u5728\u6240\u6709\u754c\u9762\u90fd\u4f1a\u88ab\u76f4\u63a5\u62d2\u7edd\u3002",
    "tools_group_system": "\u7cfb\u7edf\u8bbf\u95ee",
    "tools_group_files": "\u6587\u4ef6\u5de5\u4f5c",
    "tools_group_messaging": "\u6d88\u606f",
    "tools_group_memory": "\u8bb0\u5fc6",
    "tools_group_cognition": "\u8ba4\u77e5",
    "tools_granted": "\u5df2\u6388\u6743\u8bbf\u95ee",
    "tools_denied": "\u672a\u6388\u6743\u8bbf\u95ee",
    "tools_grant_all": "\u5168\u90e8\u6388\u6743",
    "tools_clear_all": "\u5168\u90e8\u64a4\u9500",
})
TRANSLATIONS["ja"].update({
    "tools_label": "\u30c4\u30fc\u30eb\u30a2\u30af\u30bb\u30b9\u6a29",
    "tools_hint": "\u5404\u30c4\u30fc\u30eb\u3078\u306e\u30a2\u30af\u30bb\u30b9\u6a29\u3092\u8a31\u53ef\u3059\u308b\u304b\u62d2\u5426\u3059\u308b\u304b\u3092\u500b\u5225\u306b\u8a2d\u5b9a\u3057\u307e\u3059\uff08\u30b7\u30a7\u30eb\u30b3\u30de\u30f3\u30c9\u5b9f\u884c\u3001\u30d5\u30a1\u30a4\u30eb\u7de8\u96c6\u3001\u30e1\u30c3\u30bb\u30fc\u30b8\u9001\u4fe1\u306a\u3069\u306e\u57fa\u672c\u6a5f\u80fd\uff09\u3002\u8a31\u53ef\u3055\u308c\u3066\u3044\u306a\u3044\u30c4\u30fc\u30eb\u306f\u3059\u3079\u3066\u306e\u8868\u9762\u3067\u5373\u5ea7\u306b\u62d2\u5426\u3055\u308c\u307e\u3059\u3002",
    "tools_group_system": "\u30b7\u30b9\u30c6\u30e0\u30a2\u30af\u30bb\u30b9",
    "tools_group_files": "\u30d5\u30a1\u30a4\u30eb\u4f5c\u696d",
    "tools_group_messaging": "\u30e1\u30c3\u30bb\u30fc\u30b8",
    "tools_group_memory": "\u30e1\u30e2\u30ea\u30fc",
    "tools_group_cognition": "\u8a8d\u77e5",
    "tools_granted": "\u30a2\u30af\u30bb\u30b9\u8a31\u53ef",
    "tools_denied": "\u30a2\u30af\u30bb\u30b9\u62d2\u5426",
    "tools_grant_all": "\u3059\u3079\u3066\u8a31\u53ef",
    "tools_clear_all": "\u3059\u3079\u3066\u89e3\u9664",
})

# Unsaved-change and stale-config hints (permission & settings screens).
TRANSLATIONS["en"].update(
    {
        "perm_unsaved": "unsaved changes — review and apply",
        "config_stale_reload": "settings changed elsewhere — reload this page, re-check your edit, then save again",
    }
)
TRANSLATIONS["zh"].update(
    {
        "perm_unsaved": "有未保存的更改——请确认后点击应用",
        "config_stale_reload": "设置已在其他地方更改——请重新加载本页，确认修改后再保存",
    }
)
TRANSLATIONS["ja"].update(
    {
        "perm_unsaved": "未保存の変更があります — 確認して「適用」を押してください",
        "config_stale_reload": "設定が別の場所で変更されました — ページを再読み込みし、編集内容を確認してから保存してください",
    }
)

# Late dashboard additions: model routing, provider credential guidance, and
# the workflows shortcut. These are kept with the runtime dictionary so all
# three languages load before the first paint.
TRANSLATIONS["en"].update({
    "nav_workflows": "WORKFLOWS", "model_routing_title": "MODEL ROUTING", "auto_switch": "Auto switch",
    "single_model": "Single model", "single_model_description": "One selected model is used everywhere.",
    "auto_model_description": "Role models switch automatically without approval prompts.",
    "role_region_help": "Choose what you are configuring", "model_region_help": "Provider, model, then apply",
    "configured_bindings": "Configured bindings", "provider_search": "Search providers...",
    "provider_key_card_hint": "Connect only the providers you plan to use. Existing keys stay hidden.",
    "provider_vault_note": "Stored in the OS keyring or encrypted vault - never in config files.",
    "credential_safety": "Credential safety",
    "credential_safety_body": "Keys are requested only when you save a provider. Leave an existing key blank to keep it unchanged.",
    "credential_hidden_after_save": "Not shown after saving", "credential_not_copied": "Not copied to config.yaml",
    "credential_remove_disconnect": "Remove a key to disconnect", "integrations_hint": "Optional channels and access controls",
})

TRANSLATIONS["zh"].update({
    "nav_workflows": "工作流", "model_routing_title": "模型路由", "auto_switch": "自动切换",
    "single_model": "单模型", "single_model_description": "所有角色都使用同一个已选模型。",
    "auto_model_description": "角色模型会自动切换，无需逐次确认。",
    "role_region_help": "选择要配置的角色", "model_region_help": "先选提供商和模型，再应用",
    "configured_bindings": "已配置绑定", "provider_search": "搜索提供商...",
    "provider_key_card_hint": "只连接你计划使用的提供商。现有密钥保持隐藏。",
    "provider_vault_note": "保存在 OS 钥匙串或加密保管库中，绝不写入配置文件。",
    "credential_safety": "凭据安全", "credential_safety_body": "只有在保存提供商时才会请求密钥。保留现有密钥为空即可维持不变。",
    "credential_hidden_after_save": "保存后不会显示", "credential_not_copied": "不会复制到 config.yaml",
    "credential_remove_disconnect": "删除密钥即可断开连接", "integrations_hint": "可选频道和访问控制",
})

TRANSLATIONS["ja"].update({
    "nav_workflows": "ワークフロー", "model_routing_title": "モデルルーティング", "auto_switch": "自動切替",
    "single_model": "単一モデル", "single_model_description": "選択した1つのモデルを全役割で使用します。",
    "auto_model_description": "承認を求めずに役割ごとのモデルを自動切替します。",
    "role_region_help": "設定する役割を選択します", "model_region_help": "プロバイダとモデルを選び、適用します",
    "configured_bindings": "設定済みバインド", "provider_search": "プロバイダーを検索...",
    "provider_key_card_hint": "利用予定のプロバイダーだけ接続します。既存キーは非表示のままです。",
    "provider_vault_note": "OSキーチェーンまたは暗号化ボールトに保存され、設定ファイルには書き込まれません。",
    "credential_safety": "認証情報の安全性", "credential_safety_body": "プロバイダーを保存するときだけキーを要求します。既存キーは空欄のままで維持されます。",
    "credential_hidden_after_save": "保存後は表示されません", "credential_not_copied": "config.yaml にはコピーされません",
    "credential_remove_disconnect": "キーを削除すると切断されます", "integrations_hint": "任意のチャンネルとアクセス制御",
})

# Sandbox work areas (permission settings screen).
TRANSLATIONS["en"].update(
    {
        "workareas_label": "work areas",
        "workareas_hint": "Directories the agent may touch. read/write areas allow file creation and edits; read-only areas allow reading only. Changes apply from the next tool run.",
        "workareas_level": "permission level",
        "workarea_mode_rw": "read / write",
        "workarea_mode_ro": "read only",
        "workarea_add": "add area",
        "workarea_remove": "remove",
        "workarea_primary": "primary",
        "workarea_path_required": "enter an absolute directory path",
        "workarea_confirm_add_title": "Register this work area?",
        "workarea_confirm_add_body_rw": "VIGIL's agent will be able to create and modify files in this directory from the next tool run.",
        "workarea_confirm_add_body_ro": "VIGIL's agent will be able to read this directory, but every write is held.",
        "workarea_confirm_mode_title": "Change the permission level?",
        "workarea_confirm_mode_body": "The new level applies from the next tool run. Review the scope before continuing.",
        "workarea_confirm_remove_title": "Remove this work area?",
        "workarea_confirm_remove_body": "Writes inside this directory will be held (PolicyHold) from the next tool run. Files on disk are not touched.",
        "workarea_dialog_cancel": "cancel",
        "workarea_dialog_confirm": "continue",
    }
)
TRANSLATIONS["zh"].update(
    {
        "workareas_label": "工作区",
        "workareas_hint": "智能体可以访问的目录。读写区允许创建和修改文件；只读区仅允许读取。更改从下一个工具运行开始生效。",
        "workareas_level": "权限级别",
        "workarea_mode_rw": "读 / 写",
        "workarea_mode_ro": "只读",
        "workarea_add": "添加区域",
        "workarea_remove": "移除",
        "workarea_primary": "主工作区",
        "workarea_path_required": "请输入绝对目录路径",
        "workarea_confirm_add_title": "注册此工作区？",
        "workarea_confirm_add_body_rw": "从下一个工具运行开始，VIGIL 智能体将能够在此目录中创建和修改文件。",
        "workarea_confirm_add_body_ro": "VIGIL 智能体将能够读取此目录，但所有写入都会被挂起。",
        "workarea_confirm_mode_title": "更改权限级别？",
        "workarea_confirm_mode_body": "新级别从下一个工具运行开始生效。请先确认影响范围。",
        "workarea_confirm_remove_title": "移除此工作区？",
        "workarea_confirm_remove_body": "从下一个工具运行开始，此目录内的写入将被挂起（PolicyHold）。磁盘上的文件不会被改动。",
        "workarea_dialog_cancel": "取消",
        "workarea_dialog_confirm": "继续",
    }
)
TRANSLATIONS["ja"].update(
    {
        "workareas_label": "作業領域",
        "workareas_hint": "エージェントがアクセスできるディレクトリです。読み書き可能な領域ではファイルの作成・変更ができ、読み取り専用の領域では読み込みのみ行えます。変更は次のツール実行から反映されます。",
        "workareas_level": "権限レベル",
        "workarea_mode_rw": "読み書き可能",
        "workarea_mode_ro": "読み取り専用",
        "workarea_add": "領域を追加",
        "workarea_remove": "削除",
        "workarea_primary": "プライマリ",
        "workarea_path_required": "絶対パスのディレクトリを入力してください",
        "workarea_confirm_add_title": "この作業領域を登録しますか？",
        "workarea_confirm_add_body_rw": "次のツール実行から、VIGIL のエージェントがこのディレクトリ内にファイルを作成・変更できるようになります。",
        "workarea_confirm_add_body_ro": "VIGIL のエージェントはこのディレクトリを読み取れますが、書き込みはすべて保留されます。",
        "workarea_confirm_mode_title": "権限レベルを変更しますか？",
        "workarea_confirm_mode_body": "新しいレベルは次のツール実行から反映されます。影響範囲を確認してください。",
        "workarea_confirm_remove_title": "この作業領域を削除しますか？",
        "workarea_confirm_remove_body": "次のツール実行から、このディレクトリ内への書き込みは保留（PolicyHold）されます。ディスク上のファイルは変更されません。",
        "workarea_dialog_cancel": "キャンセル",
        "workarea_dialog_confirm": "続行",
    }
)
