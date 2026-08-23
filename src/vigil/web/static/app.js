/* VIGIL — dashboard */
"use strict";
const $ = (id) => document.getElementById(id);

const VIGIL_API_TOKEN = new URLSearchParams(window.location.search).get("token") || "";
if (VIGIL_API_TOKEN) history.replaceState({}, document.title, window.location.pathname);
function apiUrl(path) { return path; }
const nativeFetch = window.fetch.bind(window);
let vigilAuthNoted = false;
function markSessionInvalid() {
  if (vigilAuthNoted) return;
  vigilAuthNoted = true;
  const banner = $("sessionBanner");
  if (banner) banner.hidden = false;
}
window.fetch = async (resource, options = {}) => {
  const path = typeof resource === "string" ? resource : resource.url || "";
  if (!VIGIL_API_TOKEN || typeof path !== "string" || !path.startsWith("/api/")) return nativeFetch(resource, options);
  const headers = new Headers(options.headers || {});
  headers.set("X-VIGIL-Token", VIGIL_API_TOKEN);
  const res = await nativeFetch(resource, { ...options, headers });
  if (res.status === 401) markSessionInvalid();
  return res;
};


const LANG_LABELS = { en: "EN", zh: "中文", ja: "日本語" };

function langFromShell() {
  try { return window.__VIGIL_LANG__ || "en"; } catch { return "en"; }
}

function translationsFromShell() {
  try { return window.__VIGIL_TRANSLATIONS__ || null; } catch { return null; }
}

function clientLang() {
  return langFromShell();
}

const I18N = {};

function loadI18n() {
  const t = translationsFromShell();
  if (!t) return;
  const strings = t[clientLang()] || t[langFromShell()] || t.en || null;
  if (strings) Object.assign(I18N, strings);
}

const UI_COPY = {
  settings_center_title: "Settings center",
  settings_center_subtitle: "Choose what VIGIL uses. You can switch models without editing config files.",
  settings_ready: "ready to configure",
  setup_step_model: "Choose a model", setup_step_model_hint: "Select a provider and model",
  setup_step_key: "Connect access", setup_step_key_hint: "Add an API key when needed",
  setup_step_live: "Run safely", setup_step_live_hint: "Permissions stay explicit",
  settings_sections: "SETTINGS", nav_model: "Model center", nav_model_hint: "Switch instantly",
  nav_provider: "Provider access", nav_provider_hint: "Keys and connection", nav_behavior: "Behavior", nav_behavior_hint: "Timing and replies",
  nav_notifications: "Sound notifications", nav_notifications_hint: "Alerts and volume",

  nav_permissions: "Permissions", nav_permissions_hint: "Safety boundaries", nav_advanced: "Advanced", nav_advanced_hint: "Raw config",
  session_invalid_banner: "dashboard session is no longer valid — run start.sh again and reopen the URL it prints",
  settings_tip_title: "New here?", settings_tip_body: "Start with Model center. Everything else can stay on its default.",
  section_01: "01 / MODEL CENTER", model_center_title: "What should VIGIL think with?", model_center_subtitle: "Pick a role, choose a provider, preview available models, then apply.",
  refresh_models: "refresh", current_model: "CURRENT MODEL", current_model_hint: "Choose a role to see its active model", active_badge: "ACTIVE",
  step_role: "STEP 1 · ROLE", step_model: "STEP 2 · MODEL", model_preview_hint: "Select a provider to load its available models.", apply_model: "apply model",
  all_bindings: "VIGIL roles", binding_list_hint: "Each role can use a different model", section_02: "02 / PROVIDER ACCESS",
  provider_access_title: "Connect your providers", provider_access_subtitle: "Keys are stored securely and never written into config.yaml.", secure_storage: "secure storage", optional_label: "optional",
  section_03: "03 / BEHAVIOR", behavior_title: "Make VIGIL feel right", behavior_subtitle: "Defaults are a good starting point. Change these only when you know why.", thinking_level: "LLM thinking level", thinking_low: "low", thinking_medium: "medium", thinking_high: "high", thinking_level_hint: "Controls reasoning effort for compatible models.",
  section_04: "04 / SAFETY", permissions_subtitle: "Policy mode is recommended for new users. You can always review actions before they run.", section_05: "05 / ADVANCED",
  nav_branding: "Product name", nav_branding_hint: "Rename the display",
  section_branding: "07 / BRANDING", branding_title: "Product display name",
  branding_subtitle: "Change the product name shown across this dashboard. Applies to the localhost UI only.",
  branding_label: "display name", branding_save: "save name", branding_reset: "reset to VIGIL",
  branding_saved: "display name saved ✓", branding_failed: "could not save the display name ✗",
  branding_note: "Stored in config.yaml under branding.display_name. The CUI and other surfaces keep the built-in name.",
  tools_label: "tool access", tools_hint: "Grant or deny VIGIL access to each tool, per basic function — shell commands, file edits, messaging, and more. Tools without access are refused on every surface.",
  tools_group_system: "system access", tools_group_files: "file work", tools_group_messaging: "messaging", tools_group_memory: "memory", tools_group_cognition: "cognition",
  tools_granted: "access granted", tools_denied: "access denied", tools_grant_all: "grant all", tools_clear_all: "clear all",
  perm_unsaved: "unsaved changes — review and apply",
  config_stale_reload: "settings changed elsewhere — reload this page, re-check your edit, then save again",
  role_cortex: "Cortex", role_undercurrent: "Undercurrent", role_savants: "Savants", role_letters: "Letters",
  role_cortex_hint: "Main reasoning and conversation", role_undercurrent_hint: "Background impulses", role_savants_hint: "Specialist thinking", role_letters_hint: "Writing and long-form output",
  provider_loading: "Loading models…", provider_failed: "Could not load models. Check the provider key or connection.", model_selected: "Ready to apply this model.",
  no_models: "No models were returned by this provider.", switching: "Applying model…", switched: "Model applied", switch_failed: "Could not apply model",
  role_active: "active", role_not_configured: "not configured", provider_openai: "OpenAI", provider_anthropic: "Anthropic", provider_ollama: "Ollama (local)", provider_nim: "NVIDIA NIM", provider_openai_compatible: "OpenAI-compatible",
  model_context: "context", model_tier: "tier", live_check: "live check", edit: "choose",
  attach_image: "attach image", attach_unavailable: "the current model cannot read images",
  image_too_large: "choose an image smaller than 5 MB", too_many_images: "at most 4 images per message",
  bad_image_type: "png, jpeg, webp, or gif images only"
};

const EXTRA_COPY = {
  en: {
    live_context: "LIVE CONTEXT", online: "ONLINE", current_loop: "CURRENT LOOP",
    active_roles: "ACTIVE ROLES", signal_label: "SIGNAL", nav_workflows: "WORKFLOWS",
    model_routing_title: "MODEL ROUTING", auto_switch: "Auto switch", single_model: "Single model",
    single_model_description: "One selected model is used everywhere.",
    auto_model_description: "Role models switch automatically without approval prompts.",
    role_region_help: "Choose what you are configuring", model_region_help: "Provider, model, then apply",
    configured_bindings: "Configured bindings", provider_search: "Search providers...", search_models: "Search models...",
    provider_results: "{shown} of {total} models", no_provider_matches: "No matching providers.", no_model_matches: "No matching models.",
    provider_key_card_hint: "Connect only the providers you plan to use. Existing keys stay hidden.",
    provider_vault_note: "Stored in the OS keyring or encrypted vault - never in config files.",
    credential_safety: "Credential safety", credential_safety_body: "Keys are requested only when you save a provider. Leave an existing key blank to keep it unchanged.",
    credential_hidden_after_save: "Not shown after saving", credential_not_copied: "Not copied to config.yaml",
    credential_remove_disconnect: "Remove a key to disconnect", integrations_hint: "Optional channels and access controls",
    section_notifications: "05 / NOTIFICATIONS", copy_message: "Copy message", copied: "Copied", unable_to_copy: "Unable to copy",
    remove_image: "remove image", connecting: "connecting…",
  },
  zh: {
    live_context: "实时状态", online: "在线", current_loop: "当前循环", active_roles: "活跃角色", signal_label: "信号", nav_workflows: "工作流",
    model_routing_title: "模型路由", auto_switch: "自动切换", single_model: "单模型",
    single_model_description: "所有角色都使用同一个已选模型。", auto_model_description: "角色模型会自动切换，无需逐次确认。",
    role_region_help: "选择要配置的角色", model_region_help: "先选提供商和模型，再应用", configured_bindings: "已配置绑定",
    provider_search: "搜索提供商...", search_models: "搜索模型...", provider_results: "{total} 个模型中的 {shown} 个",
    no_provider_matches: "没有匹配的提供商。", no_model_matches: "没有匹配的模型。",
    provider_key_card_hint: "只连接你计划使用的提供商。现有密钥保持隐藏。",
    provider_vault_note: "保存在 OS 钥匙串或加密保管库中，绝不写入配置文件。",
    credential_safety: "凭据安全", credential_safety_body: "只有在保存提供商时才会请求密钥。保留现有密钥为空即可维持不变。",
    credential_hidden_after_save: "保存后不会显示", credential_not_copied: "不会复制到 config.yaml",
    credential_remove_disconnect: "删除密钥即可断开连接", integrations_hint: "可选频道和访问控制",
    section_notifications: "05 / 通知", copy_message: "复制消息", copied: "已复制", unable_to_copy: "无法复制",
    remove_image: "移除图片", connecting: "连接中…",
  },
  ja: {
    live_context: "ライブ状態", online: "オンライン", current_loop: "現在のループ", active_roles: "実行中の役割", signal_label: "シグナル", nav_workflows: "ワークフロー",
    model_routing_title: "モデルルーティング", auto_switch: "自動切替", single_model: "単一モデル",
    single_model_description: "選択した1つのモデルを全役割で使用します。", auto_model_description: "承認を求めずに役割ごとのモデルを自動切替します。",
    role_region_help: "設定する役割を選択します", model_region_help: "プロバイダとモデルを選び、適用します", configured_bindings: "設定済みバインド",
    provider_search: "プロバイダーを検索...", search_models: "モデルを検索...", provider_results: "{total}件中 {shown}件のモデル",
    no_provider_matches: "一致するプロバイダーはありません。", no_model_matches: "一致するモデルはありません。",
    provider_key_card_hint: "利用予定のプロバイダーだけ接続します。既存キーは非表示のままです。",
    provider_vault_note: "OSキーチェーンまたは暗号化ボールトに保存され、設定ファイルには書き込まれません。",
    credential_safety: "認証情報の安全性", credential_safety_body: "プロバイダーを保存するときだけキーを要求します。既存キーは空欄のままで維持されます。",
    credential_hidden_after_save: "保存後は表示されません", credential_not_copied: "config.yaml にはコピーされません",
    credential_remove_disconnect: "キーを削除すると切断されます", integrations_hint: "任意のチャンネルとアクセス制御",
    section_notifications: "05 / 通知", copy_message: "メッセージをコピー", copied: "コピーしました", unable_to_copy: "コピーできません",
    remove_image: "画像を削除", connecting: "接続中…",
  },
};
Object.assign(UI_COPY, EXTRA_COPY.en);

function localeCopy(key) {
  return (EXTRA_COPY[state.lang] || EXTRA_COPY.en)[key] || UI_COPY[key] || key;
}

function t(k) {
  return I18N[k] || UI_COPY[k] || k;
}

function applyI18n() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.dataset.i18n;
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
      if (el.placeholder) el.placeholder = t(k);
    } else {
      el.textContent = t(k);
    }
  });
  document.querySelectorAll("[data-gloss]").forEach((el) => {
    const k = el.dataset.gloss;
    const s = t(k);
    if (s !== k) el.title = s;
  });
  const langToggle = $("langToggle");
  if (langToggle) langToggle.textContent = LANG_LABELS[state.lang] || state.lang.toUpperCase();
  document.querySelectorAll("#langMenu [data-lang]").forEach((b) => {
    const on = b.dataset.lang === state.lang;
    b.classList.toggle("active", on);
    b.setAttribute("aria-checked", on ? "true" : "false");
  });
  const modelSearchLabel = document.querySelector("label[for=\"modelSearch\"]");
  if (modelSearchLabel) modelSearchLabel.textContent = pickerText("model");
  const composerInput = $("composerInput");
  if (composerInput) {
    composerInput.placeholder = t("chat_placeholder");
    composerInput.setAttribute("aria-label", t("chat_placeholder"));
  }
  const chatSub = $("chatSub");
  if (chatSub) chatSub.textContent = t("chat_sub");
  const chip = $("channelActiveChip");
  if (chip) chip.dataset.quiet = t("chip_quiet");
  const quickPanel = $("quickPanel");
  if (quickPanel) quickPanel.setAttribute("aria-label", t("quick_summary"));
  const qpApprovals = $("qpApprovals");
  if (qpApprovals && !qpApprovals.dataset.active) qpApprovals.textContent = `0 ${t("qp_pending")}`;
  applyActivityI18n();
  document.querySelectorAll("[data-stage-i18n]").forEach((el) => { el.textContent = localeCopy(el.dataset.stageI18n); });
  document.querySelectorAll("[data-stage-i18n-text]").forEach((el) => { el.textContent = localeCopy(el.dataset.stageI18nText); });
  const stageSignal = $("stageContextSignalText");
  if (stageSignal && !stageSignal.dataset.active) stageSignal.textContent = t("chip_quiet");
  document.querySelectorAll("[data-picker-i18n]").forEach((el) => {
    const text = localeCopy(el.dataset.pickerI18n === "provider" ? "provider_search" : "search_models");
    el.placeholder = text;
    el.setAttribute("aria-label", text);
  });
  document.querySelectorAll("[data-mode-state]").forEach((el) => { if (!el.dataset.dynamicRendered) el.textContent = localeCopy(el.dataset.modeState); });
  document.querySelectorAll("[data-mode-state-description]").forEach((el) => { if (!el.dataset.dynamicRendered) el.textContent = localeCopy(el.dataset.modeStateDescription); });
  const connInitial = $("connLabel");
  if (connInitial && connInitial.dataset.connI18n === "connecting" && !connInitial.textContent.trim()) connInitial.textContent = localeCopy("connecting");
  applyStageBg();
  renderApprovalChip();
}

async function switchLanguage(lang) {
  state.lang = lang;
  const t = translationsFromShell();
  if (t && t[lang]) Object.assign(I18N, t[lang]);
  applyI18n();
  try {
    await fetch("/api/lang", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lang }),
    });
  } catch { /* keep state in sync even if server call fails */ }
  try {
    const res = await fetch("/api/i18n");
    const data = await res.json();
    // The SSE snapshot may already have added live rows.  Rebuild from the
    // server's authoritative current-session transcript to avoid duplicates.
    state.chat = [];
    $("chatScroll").textContent = "";
    if (data && data.strings) Object.assign(I18N, data.strings);
    applyI18n();
    await loadTranscript();
  if (state.view === "settings") await loadSettings(true);
  } catch { /* shell copy already applied */ }
}

/* ------------------------------------------------------------- state */
const state = {
  view: "theater",
  theme: localStorage.getItem("vigil-theme") || "dark",
  accent: localStorage.getItem("vigil-accent") || null,
  conn: false,
  status: null,
  hub: null,
  activeMinds: new Map(),
  lastInterval: 0,
  lastTickAt: 0,
  sleep: { on: false, stage: "" },
  chat: [],
  chatLoaded: false,
  activity: [],
  activityFilter: "all",
  activitySelected: null,
  approvals: [],
  lang: clientLang(),
  stageBg: localStorage.getItem("vigil-stage-bg") || "default",
};

const MOODS = {
  exalted: { color: "#fbbf24" },
  focused: { color: "#22d3ee" },
  curious: { color: "#2dd4bf" },
  weary: { color: "#818cf8" },
  brooding: { color: "#a78bfa" },
  hollow: { color: "#6b7280" },
};

const CHANNELS = [
  { id: "web", color: "#22d3ee" },
  { id: "cui", color: "#60a5fa" },
  { id: "cli", color: "#94a3b8" },
  { id: "telegram", color: "#38bdf8" },
  { id: "discord", color: "#818cf8" },
  { id: "whatsapp", color: "#34d399" },
  { id: "wechat", color: "#4ade80" },
];

const STROKE_ATTRS = `viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"`;
const FILL_ATTRS = `viewBox="0 0 24 24" fill="currentColor"`;

const CHANNEL_ICONS = {
  web: `<svg ${STROKE_ATTRS}><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
  cui: `<svg ${STROKE_ATTRS}><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`,
  cli: `<svg ${STROKE_ATTRS}><path d="M4 17l6-6-6-6"/><path d="M12 19h8"/></svg>`,
  telegram: `<svg ${STROKE_ATTRS}><path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4 20-7z"/></svg>`,
  discord: `<svg ${FILL_ATTRS}><path d="M20.317 4.369a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.094.252-.192.372-.291a.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/></svg>`,
  whatsapp: `<svg ${FILL_ATTRS}><path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 0 1-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 0 1-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 0 1 2.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0 0 12.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 0 0 5.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 0 0-3.48-8.413z"/></svg>`,
  wechat: `<svg ${FILL_ATTRS}><path d="M8.691 2.188C3.891 2.188 0 5.476 0 9.53c0 2.212 1.17 4.203 3.002 5.55a.59.59 0 0 1 .213.665l-.39 1.48c-.019.07-.048.141-.048.213 0 .163.13.295.29.295a.326.326 0 0 0 .167-.054l1.903-1.114a.864.864 0 0 1 .717-.098 10.16 10.16 0 0 0 2.837.403c.276 0 .543-.027.811-.05-.364-1.25-.157-2.626.663-3.723.957-1.304 2.502-2.035 4.23-2.035.095 0 .188.014.283.017-.333-3.008-3.806-5.68-8.078-5.68zM5.454 5.032c.764 0 1.384.6 1.384 1.34 0 .74-.62 1.34-1.384 1.34-.764 0-1.384-.6-1.384-1.34 0-.74.62-1.34 1.384-1.34zm6.536 0c.764 0 1.384.6 1.384 1.34 0 .74-.62 1.34-1.384 1.34-.764 0-1.384-.6-1.384-1.34 0-.74.62-1.34 1.384-1.34zM24 13.534c0-3.44-3.288-6.23-7.346-6.23-4.058 0-7.346 2.79-7.346 6.23 0 3.44 3.288 6.23 7.346 6.23.829 0 1.634-.121 2.388-.326a.77.77 0 0 1 .606.085l1.599.942a.313.313 0 0 0 .287.047.28.28 0 0 0 .192-.266c0-.06-.024-.12-.039-.177l-.33-1.252a.515.515 0 0 1 .183-.557A5.895 5.895 0 0 0 24 13.534zm-9.782-1.032c-.643 0-1.164-.504-1.164-1.126s.521-1.126 1.164-1.126c.643 0 1.164.504 1.164 1.126s-.521 1.126-1.164 1.126zm4.873 0c-.643 0-1.164-.504-1.164-1.126s.521-1.126 1.164-1.126c.643 0 1.164.504 1.164 1.126s-.521 1.126-1.164 1.126z"/></svg>`,
};

const PHASE_ORDER = ["sensing", "vitals", "bazaar", "thinking", "executing", "persisting"];
const PHASE_STEPS = PHASE_ORDER;

const PHASE_LABELS = {
  sensing: "stage_sense",
  vitals: "stage_vitals",
  bazaar: "stage_bazaar",
  thinking: "stage_think",
  executing: "stage_act",
  persisting: "stage_persist",
  idle: "phase_idle",
};
const phaseLabel = (name) => t(PHASE_LABELS[name] || name);

const fmtTime = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour12: false });
};
const fmtDur = (ms) => `${((ms || 0) / 1000).toFixed(1)}s`;
const phaseSentence = (name, detail) => {
  const key = {
    sensing: "act_phase_sense",
    vitals: "act_phase_vitals",
    bazaar: "act_phase_bazaar",
    thinking: "act_phase_think",
    executing: "act_phase_exec",
    persisting: "act_phase_persist",
    idle: "act_phase_idle",
  }[name];
  const s = key ? t(key) : phaseLabel(name);
  return name === "executing" && detail ? `${s} · ${detail}` : s;
};
const fmtTpl = (s, vars) => Object.keys(vars).reduce((out, k) => out.replace(`{${k}}`, vars[k]), s);
const pct = (v) => `${Math.round((v || 0) * 100)}%`;
const now = () => new Date().toISOString();

/* ------------------------------------------------------------- theme */
const DEFAULT_ACCENT = "#0f766e";

function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}

function applyAccent() {
  const accent = state.accent || DEFAULT_ACCENT;
  const root = document.documentElement;
  if (!state.accent) {
    root.style.removeProperty("--accent");
    root.style.removeProperty("--accent-strong");
    root.style.removeProperty("--accent-tint");
    root.style.removeProperty("--focus");
  } else {
    const { r, g, b } = hexToRgb(accent);
    root.style.setProperty("--accent", accent);
    root.style.setProperty("--accent-strong", `rgb(${Math.round(r * 0.82)},${Math.round(g * 0.82)},${Math.round(b * 0.82)})`);
    root.style.setProperty("--accent-tint", `rgba(${r},${g},${b},0.12)`);
    root.style.setProperty("--focus", `rgba(${r},${g},${b},0.4)`);
  }
  $("accentSwatch").style.background = accent;
  $("accentPicker").value = accent;
  document.querySelectorAll(".accent-preset").forEach((b) => {
    b.classList.toggle("active", b.dataset.color === accent);
  });
}

function applyTheme({ persist = true } = {}) {
  document.documentElement.dataset.theme = state.theme;
  document.documentElement.style.colorScheme = state.theme;
  document.querySelector("meta[name=\"theme-color\"]")?.setAttribute("content", state.theme === "dark" ? "#10131a" : "#f5f6fa");
  if (persist) localStorage.setItem("vigil-theme", state.theme);
  $("themeToggle").textContent = state.theme === "dark" ? "◐" : "◑";
}
$("themeToggle").addEventListener("click", () => {
  state.theme = state.theme === "dark" ? "light" : "dark";
  applyTheme();
  applyAccent();
  applyI18n();
});


const openCui = $("openCui");
if (openCui) { openCui.addEventListener("click", async () => { openCui.disabled = true; try { const response = await fetch("/api/open-cui", { method: "POST" }); const result = await response.json().catch(() => ({})); if (response.ok && result.ok) { window.alert("VIGIL CUI opened in a new terminal."); } else { const detail = result.error || "Could not open VIGIL CUI."; const command = result.command ? `\n\nRun this command manually:\n${result.command}` : ""; window.alert(`${detail}${command}`); } } catch { window.alert("Could not reach the VIGIL CUI launcher."); } finally { openCui.disabled = false; } }); }
/* language menu */
$("langToggle").addEventListener("click", () => {
  const menu = $("langMenu");
  if (menu.hidden) openMenu("langMenu", "langToggle");
  else closeMenu("langMenu", "langToggle");
});
$("langMenu").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-lang]");
  if (!btn || btn.dataset.lang === state.lang) return;
  switchLanguage(btn.dataset.lang);
  closeMenu("langMenu", "langToggle");
});

/* --------------------------------------------------- popover management */
function openMenu(menuId, triggerId) {
  const menu = $(menuId);
  menu.hidden = false;
  $(triggerId).setAttribute("aria-expanded", "true");
  const first = menu.querySelector("button, input, select, textarea, [href]");
  if (first) first.focus();
}
function closeMenu(menuId, triggerId) {
  const menu = $(menuId);
  menu.hidden = true;
  const trg = $(triggerId);
  if (trg) {
    trg.setAttribute("aria-expanded", "false");
    trg.focus();
  }
}
function trapTab(container, e) {
  const els = Array.from(
    container.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')
  ).filter((el) => !el.disabled && el.offsetParent !== null);
  if (!els.length) return;
  const first = els[0];
  const last = els[els.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!$("sleepOverlay").hidden) { setSleep(false); return; }
    if (!$("quickPanel").hidden) closeMenu("quickPanel", "quickToggle");
    if (!$("accentMenu").hidden) closeMenu("accentMenu", "accentBtn");
    if (!$("stageBgMenu").hidden) closeMenu("stageBgMenu", "stageBgBtn");
    if (!$("langMenu").hidden) closeMenu("langMenu", "langToggle");
    return;
  }
  if (e.key !== "Tab") return;
  [["accentMenu", "accentBtn"], ["stageBgMenu", "stageBgBtn"], ["langMenu", "langToggle"], ["quickPanel", "quickToggle"]]
    .forEach(([menuId]) => {
      const m = $(menuId);
      if (!m.hidden) trapTab(m, e);
    });
});
document.addEventListener("click", (e) => {
  const ctlPairs = [
    ["accentCtl", "accentMenu"],
    ["stageBgCtl", "stageBgMenu"],
    ["langCtl", "langMenu"],
  ];
  ctlPairs.forEach(([ctlId, menuId]) => {
    const ctl = $(ctlId);
    const menu = $(menuId);
    if (menu && ctl && !menu.hidden && !ctl.contains(e.target)) closeMenu(menuId, menuId === "accentMenu" ? "accentBtn" : menuId === "stageBgMenu" ? "stageBgBtn" : "langToggle");
  });
  const panel = $("quickPanel");
  if (panel && !panel.hidden && !e.target.closest("#quickPanel") && !e.target.closest("#quickToggle")) {
    closeMenu("quickPanel", "quickToggle");
  }
});

/* accent color popover */
const ACCENT_PRESETS = [
  "#0f766e", "#22d3ee", "#2dd4bf", "#34d399",
  "#a3e635", "#fbbf24", "#fb923c", "#f87171",
  "#f472b6", "#c084fc", "#60a5fa", "#7cdbca",
];

function setAccent(hex) {
  state.accent = hex;
  localStorage.setItem("vigil-accent", hex);
  applyAccent();
}

function buildAccentPresets() {
  const box = $("accentPresets");
  ACCENT_PRESETS.forEach((hex) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "accent-preset";
    b.dataset.color = hex;
    b.title = hex;
    b.setAttribute("aria-label", hex);
    b.style.background = hex;
    b.addEventListener("click", () => {
      setAccent(hex);
      closeMenu("accentMenu", "accentBtn");
    });
    box.appendChild(b);
  });
}

$("accentBtn").addEventListener("click", () => {
  if ($("accentMenu").hidden) openMenu("accentMenu", "accentBtn");
  else closeMenu("accentMenu", "accentBtn");
});
$("accentClose").addEventListener("click", () => closeMenu("accentMenu", "accentBtn"));
$("accentReset").addEventListener("click", () => {
  state.accent = null;
  localStorage.removeItem("vigil-accent");
  applyAccent();
  closeMenu("accentMenu", "accentBtn");
});
$("accentPicker").addEventListener("input", (e) => setAccent(e.target.value));
$("accentPicker").addEventListener("change", () => closeMenu("accentMenu", "accentBtn"));
buildAccentPresets();
applyTheme();
applyAccent();

/* ------------------------------------------- responsive device mode */
function updateResponsiveMode() {
  const width = window.innerWidth || document.documentElement.clientWidth;
  const height = window.innerHeight || document.documentElement.clientHeight;
  const ratio = height / Math.max(width, 1);
  const coarse = window.matchMedia?.("(pointer: coarse)").matches ?? false;
  const narrow = width <= 760;
  const smartphone = narrow && (ratio >= 1.18 || coarse);
  document.documentElement.dataset.layout = smartphone ? "smartphone" : "desktop";
  document.documentElement.style.setProperty("--viewport-ratio", ratio.toFixed(3));
}
updateResponsiveMode();
window.addEventListener("resize", updateResponsiveMode, { passive: true });
window.addEventListener("orientationchange", updateResponsiveMode, { passive: true });
/* --------------------------------------------------------------- tabs */
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => switchView(tab.dataset.view));
});
$("tabs").addEventListener("keydown", (e) => {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
  const order = ["theater", "chat", "vitals", "activity", "settings"];
  const i = order.indexOf(state.view);
  let next;
  if (e.key === "ArrowRight") next = order[(i + 1) % order.length];
  else if (e.key === "ArrowLeft") next = order[(i + order.length - 1) % order.length];
  else if (e.key === "Home") next = order[0];
  else next = order[order.length - 1];
  e.preventDefault();
  switchView(next);
  const tab = $("tab-" + next);
  if (tab) tab.focus();
});
function switchView(view) {
  state.view = view;
  document.querySelectorAll(".tab").forEach((tab) => {
    const on = tab.dataset.view === view;
    tab.classList.toggle("active", on);
    tab.setAttribute("aria-selected", on ? "true" : "false");
    tab.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.toggle("active", v.id === `view-${view}`)
  );
  if (view === "chat" && !state.chatLoaded) loadTranscript();
  if (view === "activity") renderActivity();
  if (view === "settings") {
    loadSettings();
    requestAnimationFrame(syncSettingsNavigation);
  }
}

/* ------------------------------------------------------- SSE stream */
/* ------------------------------------------------------- SSE stream */
const seenActivityEventIds = new Set();
const seenSpecialistAuditIds = new Set();
let incomingEventAt = null;
let es = null;
let sseSessionRefreshTimer = null;
const SSE_SESSION_REFRESH_MS = 7000;
function setConn(on) {
  state.conn = on;
  const pill = $("connPill");
  const dot = $("connDot");
  const label = $("connLabel");
  const banner = $("connBanner");
  if (dot) dot.classList.toggle("live", on);
  if (dot) dot.classList.toggle("dead", !on);
  if (pill) pill.classList.toggle("live", on);
  if (pill) pill.classList.toggle("dead", !on);
  if (label) label.textContent = on ? t("conn_live") : t("conn_dead");
  if (banner) banner.hidden = on;
  const stageBody = $("stageBody");
  if (on && stageBody) stageBody.classList.remove("is-loading");
}
function clearSseSessionRefresh() {
  if (sseSessionRefreshTimer !== null) {
    window.clearTimeout(sseSessionRefreshTimer);
    sseSessionRefreshTimer = null;
  }
}
function refreshDashboardSession() {
  // Probe with the in-memory capability before touching the page. A healthy
  // session only needs the stream reconnected; navigating away (previously a
  // tokenless reload into a 401 page) destroyed valid sessions.
  const headers = VIGIL_API_TOKEN ? { "X-VIGIL-Token": VIGIL_API_TOKEN } : {};
  nativeFetch("/api/status", { headers })
    .then((res) => {
      if (res.status === 401) { markSessionInvalid(); return; }
      if (res.ok) { connectSSE(); return; }
      scheduleSseSessionRefresh();
    })
    .catch(() => scheduleSseSessionRefresh());
}
function scheduleSseSessionRefresh() {
  if (sseSessionRefreshTimer !== null) return;
  sseSessionRefreshTimer = window.setTimeout(refreshDashboardSession, SSE_SESSION_REFRESH_MS);
}
function connectSSE() {
  clearSseSessionRefresh();
  if (es) { es.close(); es = null; }
  // EventSource cannot send headers and outlives the one-hour capability
  // cookie, so authenticate the stream with the capability token itself.
  const streamUrl = VIGIL_API_TOKEN
    ? `/api/stream?token=${encodeURIComponent(VIGIL_API_TOKEN)}`
    : "/api/stream";
  es = new EventSource(apiUrl(streamUrl));
  es.onopen = () => {
    clearSseSessionRefresh();
    setConn(true);
  };
  es.onerror = () => {
    // EventSource retries by itself. A short transport blip should not interrupt the UI.
    scheduleSseSessionRefresh();
  };
  es.onmessage = (e) => {
    let ev;
    try { ev = JSON.parse(e.data); } catch { return; }
    handleEvent(ev);
  };
}
$("connRetry").addEventListener("click", () => {
  clearSseSessionRefresh();
  connectSSE();
  pollStatus();
});
function handleEvent(ev) {
  if (ev?.type !== "snapshot" && typeof ev?.event_id === "string") {
    if (seenActivityEventIds.has(ev.event_id)) return;
    seenActivityEventIds.add(ev.event_id);
    if (seenActivityEventIds.size > 1000) seenActivityEventIds.clear();
  }
  incomingEventAt = typeof ev?.at === "string" ? ev.at : null;
  switch (ev.type) {
    case "snapshot": {
      state.hub = ev.snapshot;
      restoreTheater(ev.snapshot);
      loadSpecialistAudit();
      break;
    }
    case "phase": {
      const phase = ev.phase || {};
      setPhase(phase.name, phase.detail);
      pushActivity("phase", "phase", phaseSentence(phase.name, phase.detail), false, phase.detail || phaseLabel(phase.name), { phase: phase.name, phaseDetail: phase.detail || "", quiet: true });
      break;
    }
    case "tick": {
      const tk = ev.tick || {};
      state.lastInterval = tk.interval_seconds;
      state.lastTickAt = Date.now();
      const ctx = tk.pending_events
        ? fmtTpl(t("beat_pending"), { n: tk.pending_events })
        : "";
      pushActivity(
        "tick", "tick",
        `#${tk.tick_id} · ${fmtTpl(t("beat_next"), { s: String(tk.interval_seconds) })}`,
        false, ctx
      );
      break;
    }
    case "llm.start": {
      const c = ev.call || {};
      addMindCard(c);
      const ctx = c.prompt_preview
        ? `${t("prompt_given")}: ${c.prompt_preview}`
        : "";
      pushActivity(
        "llm", "llm",
        fmtTpl(t("llm_ask"), { model: `${c.provider}/${c.model}`, purpose: c.purpose }),
        false, ctx
      );
      $("activeMindsCount").textContent = state.activeMinds.size;
      break;
    }
    case "llm.end": {
      const c = ev.call || {};
      if (!c.ok) setStageError(c.error || t("mind_failed"));
      finishMindCard(c);
      const who = `${c.provider}/${c.model} · ${c.purpose}`;
      const msg = c.ok
        ? fmtTpl(t("llm_done"), { purpose: who, s: fmtDur(c.duration_ms) })
        : fmtTpl(t("llm_failed"), { purpose: who, s: fmtDur(c.duration_ms) });
      pushActivity("llm", "llm-end", msg, !c.ok, c.error || "");
      $("activeMindsCount").textContent = state.activeMinds.size;
      break;
    }
    case "channel": {
      const a = ev.activity || {};
      flashChannel(a.channel, a.text);
      const ctx = a.text ? `${t("prompt_given")}: ${a.text}` : "";
      pushActivity("channel", "chan", fmtTpl(t("inbound_msg"), { channel: a.channel }), false, ctx);
      break;
    }
    case "activity.clear": {
      state.activity = [];
      state.activitySelected = null;
      renderStream();
      renderActivity();
      break;
    }
    case "state.sync": {
      refreshSharedServerState();
      break;
    }
    case "chat": {
      const message = ev.message || {};
      if ((message.kind === "user" || message.kind === "vigil") && typeof message.text === "string") {
        appendChat({ ...message, at: message.at || ev.at || now() });
      }
      break;
    }
    case "speak": {
      pushActivity("speak", "speak", fmtTpl(t("replied_to"), { channel: ev.channel || "?" }), false, (ev.text || "").slice(0, 120));
      if ((ev.channel || "") === "web" && (ev.context_key || "").startsWith("web:")) {
        appendChat({ kind: "vigil", text: ev.text, at: ev.at, message_id: ev.message_id });
      }
      break;
    }
    case "act": {
      const a = ev.act || {};
      const dur = fmtDur(a.duration_ms);
      const msg = a.ok
        ? fmtTpl(t("act_ok"), { type: a.type, risk: a.risk, s: dur })
        : fmtTpl(t("act_bad"), { type: a.type, risk: a.risk, code: String(a.exit_code) });
      const ctx = [a.reason ? `${t("reason_label")}: ${a.reason}` : "", a.error || ""].filter(Boolean).join(" · ");
      pushActivity("act", "act", msg, !a.ok, ctx);
      if (!a.ok) setStageError(a.error || `${t("stage_act")} ${a.type} exit ${a.exit_code}`);
      break;
    }
    case "sleep": {
      if (ev.state === "start") setSleep(true, ev.stage);
      if (ev.state === "stage") setSleep(true, ev.stage);
      if (ev.state === "end") setSleep(false);
      let msg = t("sleep_lbl");
      let ctx = ev.stage || "";
      if (ev.state === "start") { msg = t("sleep_fell"); ctx = ctx ? `${t("sleep_stage_label")} ${ctx}` : ""; }
      if (ev.state === "end") { msg = t("sleep_finished"); ctx = ""; }
      pushActivity("sleep", "sleep", msg, false, ctx);
      break;
    }
    case "specialist": {
      ingestSpecialistAudit(ev.audit);
      break;
    }
  }
}

function specialistAuditSummary(audit) {
  const detail = audit && typeof audit.detail_json === "object" && audit.detail_json ? audit.detail_json : {};
  const domain = String(audit?.domain || "specialist");
  const taskType = String(detail.task_type || "task");
  const japanese = state.lang === "ja";
  const labels = {
    "task.started": japanese ? `${domain} 専門サブエージェントが ${taskType} を開始` : `${domain} specialist started ${taskType}`,
    "task.completed": japanese ? `${domain} 専門サブエージェントが ${taskType} を完了` : `${domain} specialist completed ${taskType}`,
    "task.failed": japanese ? `${domain} 専門サブエージェントが ${taskType} に失敗` : `${domain} specialist failed ${taskType}`,
    "task.rejected": japanese ? `${domain} 専門サブエージェントのタスクを拒否` : `${domain} specialist task rejected`,
    "approval.requested": japanese ? `${domain} 専門サブエージェントが承認を依頼` : `${domain} specialist requested approval`,
    "approval.decided": japanese ? `${domain} 専門サブエージェントの承認を決定` : `${domain} specialist approval decided`,
  };
  const context = [
    `${japanese ? "領域" : "Domain"}: ${domain}`,
    detail.task_type ? `${japanese ? "タスク" : "Task"}: ${taskType}` : "",
    detail.review_required === true ? (japanese ? "レビューが必要です" : "Review required") : "",
    detail.action_type ? `${japanese ? "操作" : "Action"}: ${detail.action_type}` : "",
    detail.error ? `${japanese ? "エラー" : "Error"}: ${detail.error}` : "",
  ].filter(Boolean).join(" · ");
  return { message: labels[String(audit?.event_type || "")] || (japanese ? "専門サブエージェントのイベントを記録" : "Specialist event recorded"), context, domain, taskType };
}

function ingestSpecialistAudit(audit) {
  if (!audit || typeof audit !== "object") return;
  const id = String(audit.event_id || "");
  if (!id || seenSpecialistAuditIds.has(id)) return;
  seenSpecialistAuditIds.add(id);
  if (seenSpecialistAuditIds.size > 1000) seenSpecialistAuditIds.clear();
  const summary = specialistAuditSummary(audit);
  const eventType = String(audit.event_type || "");
  const failed = ["failure", "denied"].includes(String(audit.outcome || "")) || eventType === "task.failed" || eventType === "task.rejected";
  const status = eventType === "task.started" ? "running" : (failed ? "error" : "success");
  pushActivity("specialist", "specialist", summary.message, failed, summary.context, {
    at: audit.occurred_at || now(),
    status,
    source: "specialist",
    specialistDomain: summary.domain,
    specialistTaskType: summary.taskType,
    specialistEventType: eventType,
    error: failed ? String((audit.detail_json || {}).error || "") : "",
  });
}

async function loadSpecialistAudit() {
  try {
    const response = await fetch("/api/specialists");
    if (!response.ok) return;
    const snapshot = await response.json();
    (snapshot.audit || []).slice().reverse().forEach(ingestSpecialistAudit);
  } catch { /* specialist service may not be ready yet */ }
}

/* ---------------------------------------------------------- theater */
function restoreTheater(snapshot) {
  if (!snapshot) return;
  state.hub = snapshot;
  const phase = snapshot.phase || {};
  setPhase(phase.name, phase.detail);
  (snapshot.active_llms || []).forEach((c) => addMindCard({ ...c, elapsed_ms: c.elapsed_ms || 0 }, true));
  $("activeMindsCount").textContent = state.activeMinds.size;
  updateMindsEmpty();
  if (snapshot.sleeping) setSleep(true, snapshot.sleep_stage);
  (snapshot.history || []).forEach((ev) => handleEvent(ev));
  Object.entries(snapshot.channels || {}).forEach(([ch, a]) => { if (a && a.text) flashChannel(ch, a.text); });
}

function buildChannelGrid() {
  const grid = $("channelGrid");
  if (!grid) return;
  if (grid.dataset.built) return;
  grid.dataset.built = "1";
  CHANNELS.forEach((ch) => {
    const item = document.createElement("div");
    item.className = "ch-item";
    item.dataset.channel = ch.id;
    item.innerHTML = `
      <span class="ch-icon" style="color:${ch.color}" aria-hidden="true">${CHANNEL_ICONS[ch.id] || ""}</span>
      <span class="ch-label">${ch.id}</span>
      <span class="ch-text" id="ch-text-${ch.id}">—</span>
      <span class="ch-time" id="ch-time-${ch.id}"></span>
      <span class="ch-dot" style="background:${ch.color};box-shadow:0 0 0 2px ${ch.color}40"></span>`;
    grid.appendChild(item);
  });
}

function flashChannel(channel, text) {
  let item = document.querySelector(`.ch-item[data-channel="${channel}"]`);
  if (!item) return;
  item.classList.remove("active");
  void item.offsetWidth;
  item.classList.add("active");
  const txt = $("ch-text-" + channel);
  if (txt) txt.textContent = text || "activity";
  const tm = $("ch-time-" + channel);
  if (tm) tm.textContent = fmtTime(now());
  setTimeout(() => { item.classList.remove("active"); }, 2400);

  const chip = $("channelActiveChip");
  if (chip) {
    clearTimeout(chipQuietTimer);
    chip.textContent = channel;
    chip.classList.add("on");
    const signalText = $("stageContextSignalText");
    if (signalText) signalText.textContent = channel;
    chipQuietTimer = setTimeout(() => {
      chip.textContent = chip.dataset.quiet || t("chip_quiet");
      if (signalText) signalText.textContent = t("chip_quiet");
      chip.classList.remove("on");
    }, 2400);
  }
}
let chipQuietTimer = null;

/* stage status readout */
let currentPhase = "idle";
let phaseDetail = "";
let phaseAt = Date.now();
let stageIntentData = null;
let lastErrorShown = null;
function syncStageContext() {
  const phase = $("stageContextPhase");
  if (phase) phase.textContent = phaseLabel(currentPhase);
  const minds = $("stageContextMinds");
  if (minds) minds.textContent = state.activeMinds.size;
}

function setStageError(msg) {
  const err = $("stageErr");
  if (!err) return;
  if (!msg) { err.hidden = true; return; }
  lastErrorShown = msg;
  err.textContent = `⚠ ${msg}`;
  err.hidden = false;
}

function setPhase(name, detail) {
  currentPhase = name || "idle";
  phaseDetail = detail || "";
  phaseAt = Date.now();
  syncStageContext();

  const phaseMap = {
    sensing: t("stage_sense"),
    vitals: t("stage_vitals"),
    bazaar: t("stage_bazaar"),
    thinking: t("stage_think"),
    executing: t("stage_act"),
    persisting: t("stage_persist"),
  };
  const label = name === "idle" ? t("phase_idle") : `${phaseMap[name] || name}${detail ? " · " + detail : ""}`;

  const phaseEl = $("stagePhase");
  if (phaseEl) {
    phaseEl.textContent = label;
    phaseEl.classList.toggle("active", name !== "idle");
  }
  const dot = $("stateDot");
  if (dot) dot.classList.toggle("live", name !== "idle");

  const idx = PHASE_STEPS.indexOf(name);
  document.querySelectorAll(".pipeline-step").forEach((step, i) => {
    const stepPhase = step.dataset.phase;
    const isActive = stepPhase === name;
    const isCompleted = idx >= 0 && i > 0 && i <= idx;
    step.classList.toggle("active", isActive);
    step.classList.toggle("completed", isCompleted);
    const span = step.querySelector(".step-label");
    if (span && stepPhase in phaseMap) span.textContent = phaseMap[stepPhase];
  });
  document.querySelectorAll(".pipeline-conn").forEach((conn) => {
    const after = conn.dataset.after;
    const ci = PHASE_STEPS.indexOf(after);
    conn.classList.toggle("completed", ci >= 0 && idx >= 0 && ci < idx);
  });

  setStageError(null);
  renderStageIntent();

  const area = document.getElementById("view-theater");
  if (area) area.classList.toggle("is-active", name !== "idle");
  updateBusyKbd();
}

function renderStageIntent() {
  const intent = $("stageIntent");
  const detail = $("stageDetail");
  if (!intent || !detail) return;
  if (stageIntentData) {
    intent.textContent = stageIntentData.purpose || t("mind_processing");
    detail.textContent = stageIntentData.provider && stageIntentData.model
      ? `${stageIntentData.provider}/${stageIntentData.model}`
      : "";
  } else if (currentPhase !== "idle") {
    intent.textContent = phaseDetail || phaseLabel(currentPhase);
    detail.textContent = "";
  } else {
    intent.textContent = t("hint_watching");
    detail.textContent = "";
  }
}
function showIntent(purpose, provider, model) {
  stageIntentData = { purpose, provider, model };
  renderStageIntent();
  updateBusyKbd();
}
function hideIntent() {
  stageIntentData = null;
  renderStageIntent();
  updateBusyKbd();
}

function fmtElapsed(ms) {
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return h
    ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`
    : `${m}:${String(sec).padStart(2, "0")}`;
}
function tickElapsed() {
  const el = $("stageElapsed");
  if (el) el.textContent = fmtElapsed(Date.now() - phaseAt);
  const tick = $("stageTick");
  if (tick) {
    if (state.lastInterval && state.lastTickAt) {
      const remain = Math.max(0, state.lastInterval - (Date.now() - state.lastTickAt) / 1000);
      tick.textContent = `${t("next_beat")} ${Math.max(1, Math.round(remain))}s`;
    } else {
      tick.textContent = "";
    }
  }
}

/* stage background */
const STAGE_BGS = ["default", "abstract"];

function applyStageBg({ persist = true } = {}) {
  const bg = STAGE_BGS.includes(state.stageBg) ? state.stageBg : "default";
  state.stageBg = bg;
  if (persist) localStorage.setItem("vigil-stage-bg", bg);
  const stage = document.querySelector(".stage");
  if (stage) stage.dataset.bg = bg;
  const btn = $("stageBgBtn");
  if (btn) btn.dataset.bg = bg;
  const label = $("stageBgLabel");
  if (label) label.textContent = t(`bg_${bg}`);
  document.querySelectorAll(".stage-bg-menu button").forEach((b) => {
    const on = b.dataset.bg === bg;
    b.classList.toggle("active", on);
    b.setAttribute("aria-checked", on ? "true" : "false");
  });
  const stars = $("stageStars");
  if (stars) stars.style.display = "none";
}

const SHARED_UI_STORAGE_KEYS = new Set([
  "vigil-theme",
  "vigil-accent",
  "vigil-stage-bg",
  "vigil-reply-notification-settings",
  "vigil-keyboard-shortcuts-v2",
]);
function syncSharedUiState(key) {
  switch (key) {
    case "vigil-theme":
      state.theme = localStorage.getItem(key) || "dark";
      applyTheme({ persist: false });
      applyAccent();
      applyI18n();
      break;
    case "vigil-accent":
      state.accent = localStorage.getItem(key) || null;
      applyAccent();
      break;
    case "vigil-stage-bg":
      state.stageBg = localStorage.getItem(key) || "default";
      applyStageBg({ persist: false });
      break;
    case "vigil-reply-notification-settings":
      replyNotificationSettings = loadReplyNotificationSettings();
      syncReplyNotificationControls();
      break;
    case "vigil-keyboard-shortcuts-v2":
      shortcutSettings = loadShortcutSettings();
      renderShortcutSettings();
      break;
  }
}
window.addEventListener("storage", (event) => {
  if (event.storageArea === localStorage && SHARED_UI_STORAGE_KEYS.has(event.key)) {
    syncSharedUiState(event.key);
  }
});

function buildStageStars() {
  const box = $("stageStars");
  if (!box) return;
  for (let i = 0; i < 50; i++) {
    const s = document.createElement("div");
    s.className = "star";
    s.style.left = `${Math.random() * 100}%`;
    s.style.top = `${Math.random() * 100}%`;
    s.style.animationDelay = `${Math.random() * 3}s`;
    s.style.setProperty("--tw", `${1.6 + Math.random() * 2.6}s`);
    s.style.opacity = 0.15 + Math.random() * 0.7;
    box.appendChild(s);
  }
}

$("stageBgBtn").addEventListener("click", () => {
  if ($("stageBgMenu").hidden) openMenu("stageBgMenu", "stageBgBtn");
  else closeMenu("stageBgMenu", "stageBgBtn");
});
$("stageBgMenu").addEventListener("click", (e) => {
  const item = e.target.closest("[data-bg]");
  if (!item) return;
  state.stageBg = item.dataset.bg;
  applyStageBg();
  closeMenu("stageBgMenu", "stageBgBtn");
});

/* active minds */
function updateMindsEmpty() {
  const empty = $("mindsEmpty");
  if (empty) empty.hidden = state.activeMinds.size > 0;
}
function addMindCard(call, replay = false) {
  if (state.activeMinds.has(call.call_id)) return;
  const card = document.createElement("div");
  card.className = "mind-card running";
  card.dataset.callId = call.call_id;
  card.dataset.started = call.started_at ? new Date(call.started_at).getTime() : Date.now() - (call.elapsed_ms || 0);
  card.innerHTML = `
    <div class="mind-top">
      <span class="mind-purpose">${esc(call.purpose || "llm")}</span>
      <span class="mind-model">${esc(call.provider || "?")}/${esc(call.model || "?")}</span>
      <span class="mind-timer">0.0s</span>
    </div>
    <div class="mind-preview">${esc((call.prompt_preview || "").slice(0, 140))}</div>
    <div class="mind-bar"><span class="mind-bar-run"></span></div>
    <div class="mind-fail" hidden></div>
    <div class="mind-status"><span class="status-dot-flash"></span>${t("mind_running")}</div>`;
  $("mindsList").prepend(card);
  state.activeMinds.set(call.call_id, card);
  syncStageContext();
  $("activeMindsCount").textContent = state.activeMinds.size;
  $("activeMindsCount").classList.toggle("has", state.activeMinds.size > 0);
  updateMindsEmpty();
  updateBusyKbd();
  if (!replay) showIntent(call.purpose, call.provider, call.model);
}

function finishMindCard(call) {
  const card = state.activeMinds.get(call.call_id);
  if (!card) return;
  state.activeMinds.delete(call.call_id);
  syncStageContext();
  const status = card.querySelector(".mind-status");
  const doneClass = call.ok ? "done" : "failed";
  const failReason = card.querySelector(".mind-fail");
  card.classList.remove("running");
  card.classList.add(doneClass);
  if (status) { status.textContent = call.ok ? t("mind_done") : t("mind_failed"); }
  if (failReason) {
    failReason.textContent = call.error ? `⚠ ${call.error}` : "";
    failReason.hidden = !call.error;
  }
  const timer = card.querySelector(".mind-timer");
  if (timer) timer.textContent = `${(call.duration_ms / 1000).toFixed(1)}s`;
  setTimeout(() => {
    card.classList.add("fade");
    setTimeout(() => card.remove(), 520);
  }, 2200);
  $("activeMindsCount").textContent = state.activeMinds.size;
  $("activeMindsCount").classList.toggle("has", state.activeMinds.size > 0);
  updateMindsEmpty();
  updateBusyKbd();
  if (state.activeMinds.size === 0) hideIntent();
}

function updateBusyKbd() {
  const el = $("busyKbd");
  if (!el) return;
  const busy = state.activeMinds.size > 0;
  el.hidden = !busy;
}
function updateMindTimers() {
  state.activeMinds.forEach((card, id) => {
    const elapsed = (Date.now() - Number(card.dataset.started)) / 1000;
    const timer = card.querySelector(".mind-timer");
    if (timer) timer.textContent = `${elapsed.toFixed(1)}s`;
  });
}

/* event stream — shared timeline for theater + activity */
let streamFilter = "all";

function pushActivity(type, tag, msg, fail = false, ctx = "", detail = {}) {
  if (type === "tick") {
    const latestTick = state.activity.find((item) => item.type === "tick");
    if (latestTick) {
      const at = detail.at || incomingEventAt || now();
      Object.assign(latestTick, { at, t: fmtTime(at), msg, ctx: ctx || "", fail: !!fail, status: fail ? "error" : undefined, ...detail });
      if (latestTick.fail) state.activitySelected = latestTick.id;
      if (state.view === "theater") renderStream();
      if (state.view === "activity") renderActivity();
      return;
    }
  }
  if (type === "llm" && tag === "llm-end") {
    const preceding = state.activity.find((item) => item.type === "llm" && item.tag === "llm" && !item.settled);
    if (preceding) {
      preceding.settled = true;
      preceding.status = fail ? "error" : "success";
    }
  }
  const at = detail.at || incomingEventAt || now();
  const row = {
    id: `${at}-${Math.random().toString(36).slice(2, 8)}`,
    at,
    t: fmtTime(at),
    type,
    tag,
    msg,
    ctx: sanitizeActivityContext(ctx),
    fail: !!fail,
    ...detail,
    status: fail ? "error" : (type === "llm" && tag === "llm" ? "running" : undefined),
  };
  state.activity.unshift(row);
  if (state.activity.length > 300) {
    const priority = state.activity.filter((item) => !item.quiet && item.type !== "tick");
    const audit = state.activity.filter((item) => item.quiet || item.type === "tick");
    state.activity = [...priority, ...audit].slice(0, 300);
  }
  if (row.fail) state.activitySelected = row.id;
  if (state.view === "theater") renderStream();
  if (state.view === "activity") renderActivity();
}
function privateContextLabel() {
  return "context hidden for privacy";
}
function sanitizeActivityContext(value) {
  let text = String(value || "").trim();
  if (!text) return "";
  if (/===\s*THE CREED\s*===|context given to VIGIL/i.test(text)) return privateContextLabel();
  text = text
    .replace(/\b(sk-[A-Za-z0-9_-]{12,}|AIza[\w-]{20,}|Bearer\s+[A-Za-z0-9._-]{12,})\b/g, "[REDACTED]")
    .replace(/(api[_-]?key|token|secret|password)\s*[:=]\s*[^\s,;]+/gi, "$1=[REDACTED]");
  return text.length > 240 ? text.slice(0, 237) + "..." : text;
}
function buildLine(r, msgOverride) {
  const div = document.createElement("div");
  div.className = `stream-line ${r.type} ${r.fail ? "fail" : ""}`;
  let inner = `<span class="t">${r.t}</span><span class="tag">${esc(r.tag)}</span><span class="msg">${esc(msgOverride || r.msg)}</span>`;
  const context = sanitizeActivityContext(r.ctx);
  if (context) inner += `<span class="ctx">${esc(context)}</span>`;
  div.innerHTML = inner;
  return div;
}

function renderStream() {
  const list = $("streamList");
  if (!list) return;
  const rows = state.activity
    .filter((r) => streamFilter === "all" || r.type === streamFilter)
    .slice(0, 60);
  list.innerHTML = "";
  let lastTick = null;
  rows.forEach((r) => {
    if (r.type === "tick") {
      if (lastTick) {
        lastTick.count += 1;
        lastTick.el.querySelector(".msg").textContent = t("tick_collapse").replace("{n}", lastTick.count);
        return;
      }
      lastTick = { count: 1, el: buildLine(r) };
      list.appendChild(lastTick.el);
      return;
    }
    lastTick = null;
    list.appendChild(buildLine(r));
  });
  const empty = $("streamEmpty");
  if (empty) empty.hidden = rows.length > 0;
}
$("streamFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".filter");
  if (!btn) return;
  streamFilter = btn.dataset.filter;
  document.querySelectorAll("#streamFilters .filter").forEach((f) => f.classList.toggle("active", f === btn));
  renderStream();
});

/* ------------------------------------------------------------- sleep */
const SLEEP_STAGE_KEYS = {
  settling: "sleep_settling",
  sifting: "sleep_sifting",
  consolidation: "sleep_consolidation",
  rem: "sleep_rem",
  waking: "sleep_waking",
};
function setSleep(on, stage) {
  state.sleep = { on: !!on, stage: stage || state.sleep.stage };
  $("sleepOverlay").hidden = !on;
  if (on) {
    const raw = state.sleep.stage || "settling";
    $("sleepStageText").textContent = t(SLEEP_STAGE_KEYS[raw] || "sleep_settling");
    buildStars();
  }
}
function buildStars() {
  const box = $("stars");
  if (box.children.length) return;
  for (let i = 0; i < 90; i++) {
    const s = document.createElement("div");
    s.className = "star";
    s.style.left = `${Math.random() * 100}%`;
    s.style.top = `${Math.random() * 100}%`;
    s.style.animationDelay = `${Math.random() * 3}s`;
    s.style.setProperty("--tw", `${1.6 + Math.random() * 2.6}s`);
    s.style.opacity = 0.2 + Math.random() * 0.8;
    box.appendChild(s);
  }
}

/* -------------------------------------------------------------- chat */
async function copyChatMessageText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const helper = document.createElement("textarea");
  helper.value = text;
  helper.setAttribute("readonly", "");
  helper.style.cssText = "position:fixed;opacity:0;pointer-events:none";
  document.body.appendChild(helper);
  helper.select();
  const copied = document.execCommand("copy");
  helper.remove();
  if (!copied) throw new Error("Copy failed");
}
function appendChat(m) {
  const duplicate = state.chat.some((existing) =>
    (m.message_id && existing.message_id === m.message_id) ||
    (existing.kind === m.kind && existing.text === m.text && existing.at === m.at && !m.attachments)
  );
  if (duplicate) return;
  state.chat.push(m);
  if (state.chat.length > 400) state.chat.shift();
  const box = $("chatScroll");
  const stickBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  const div = document.createElement("div");
  div.className = `msg ${m.kind === "user" ? "user" : "vigil"}`;
  (m.attachments || []).forEach((att) => {
    if (!att || !(att.attachment_id || att.local_url)) return;
    const img = document.createElement("img");
    img.className = "msg-image";
    img.alt = att.name || t("attach_image");
    img.loading = "lazy";
    img.src = att.local_url || attachmentUrl(att);
    div.appendChild(img);
  });
  const textNode = document.createElement("span");
  textNode.className = "msg-text";
  textNode.textContent = m.text;
  div.appendChild(textNode);
  const time = document.createElement("span");
  time.className = "msg-time";
  time.textContent = fmtTime(m.at);
  div.appendChild(time);
  const copyButton = document.createElement("button");
  copyButton.className = "msg-copy";
  copyButton.type = "button";
  copyButton.title = localeCopy("copy_message");
  copyButton.setAttribute("aria-label", localeCopy("copy_message"));
  const copyIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="10" height="11" rx="2"></rect><path d="M16 8V6a2 2 0 0 0-2-2H7a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h1"></path></svg>';
  copyButton.innerHTML = copyIcon;
  copyButton.addEventListener("click", async () => {
    try {
      await copyChatMessageText(m.text);
      copyButton.classList.add("copied");
      copyButton.title = localeCopy("copied");
      copyButton.setAttribute("aria-label", localeCopy("copied"));
      copyButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"></path></svg>';
      window.setTimeout(() => {
        copyButton.classList.remove("copied");
        copyButton.title = localeCopy("copy_message");
        copyButton.setAttribute("aria-label", localeCopy("copy_message"));
        copyButton.innerHTML = copyIcon;
      }, 1600);
    } catch {
      copyButton.title = localeCopy("unable_to_copy");
    }
  });
  div.appendChild(copyButton);
  box.appendChild(div);
  if (stickBottom) box.scrollTop = box.scrollHeight;
}
function chatMessageKey(m) {
  return m.message_id ? `id:${m.message_id}` : `t:${m.kind}:${m.text}:${m.at || ""}`;
}
let transcriptLoadSeq = 0;
async function loadTranscript() {
  const seq = ++transcriptLoadSeq;
  state.chatLoaded = true;
  try {
    const res = await fetch("/api/transcript");
    const data = await res.json();
    if (seq !== transcriptLoadSeq) return;
    // Rebuild from the server's authoritative transcript instead of
    // appending: returning from another tab (or a state.sync refresh)
    // must not stack duplicate copies of replies that live SSE events
    // already added.
    const incoming = data.messages || [];
    const known = new Set(incoming.map(chatMessageKey));
    // A reply may land through the live stream while this fetch was in
    // flight; keep such brand-new local rows so they never blink away.
    const freshCutoff = Date.now() - 20000;
    const inFlight = state.chat.filter(
      (m) => !known.has(chatMessageKey(m)) && Date.parse(m.at || "") > freshCutoff
    );
    state.chat = [];
    $("chatScroll").textContent = "";
    incoming.forEach((m) => appendChat(m));
    inFlight.forEach((m) => appendChat(m));
  } catch { /* keep the current view when the server is unreachable */ }
}
const composerInput = $("composerInput");
function autosizeComposer() {
  composerInput.style.height = "auto";
  composerInput.style.height = Math.min(composerInput.scrollHeight, 160) + "px";
}
composerInput.addEventListener("input", autosizeComposer);
let isComposing = false;
let chatSubmitInFlight = false;
composerInput.addEventListener("compositionstart", () => { isComposing = true; });
composerInput.addEventListener("compositionend", () => { isComposing = false; });
composerInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
});

/* ------------------------------------------------ image attachments */
const IMAGE_EXT_BY_MEDIA = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/webp": "webp",
  "image/gif": "gif",
};
const MAX_ATTACHMENTS = 4;
const MAX_ATTACHMENT_FILE_BYTES = 5 * 1024 * 1024;
let pendingImages = [];
let visionAvailable = false;

function attachmentUrl(att) {
  const ext = IMAGE_EXT_BY_MEDIA[att.media_type] || "png";
  return `/api/attachment/${encodeURIComponent(att.attachment_id)}.${ext}`;
}
function currentModelSupportsVision() {
  return !!(state.status && state.status.vision);
}
function renderComposerPreviews(message) {
  const wrap = $("composerPreviews");
  if (!wrap) return;
  wrap.textContent = "";
  if (message) {
    const note = document.createElement("span");
    note.className = "preview-note";
    note.textContent = message;
    wrap.appendChild(note);
  }
  pendingImages.forEach((item, index) => {
    const chip = document.createElement("div");
    chip.className = "preview-chip";
    const img = document.createElement("img");
    img.src = item.dataUrl;
    img.alt = item.name || t("attach_image");
    chip.appendChild(img);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "preview-remove";
    remove.setAttribute("aria-label", localeCopy("remove_image"));
    remove.innerHTML = "&times;";
    remove.addEventListener("click", () => {
      pendingImages.splice(index, 1);
      renderComposerPreviews();
    });
    chip.appendChild(remove);
    wrap.appendChild(chip);
  });
  wrap.hidden = !pendingImages.length && !message;
}
function addComposerImage(file) {
  if (!file) return;
  if (state.status && !currentModelSupportsVision()) {
    renderComposerPreviews(t("attach_unavailable"));
    return;
  }
  if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
    renderComposerPreviews(t("bad_image_type"));
    return;
  }
  if (file.size > MAX_ATTACHMENT_FILE_BYTES) {
    renderComposerPreviews(t("image_too_large"));
    return;
  }
  if (pendingImages.length >= MAX_ATTACHMENTS) {
    renderComposerPreviews(t("too_many_images"));
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    pendingImages.push({ name: file.name || "", dataUrl: String(reader.result || "") });
    renderComposerPreviews();
  };
  reader.readAsDataURL(file);
}
$("attachBtn").addEventListener("click", () => {
  if (!currentModelSupportsVision()) {
    renderComposerPreviews(t("attach_unavailable"));
    return;
  }
  $("composerFiles").click();
});
$("composerFiles").addEventListener("change", (e) => {
  Array.from(e.target.files || []).forEach(addComposerImage);
  e.target.value = "";
});
composerInput.addEventListener("paste", (e) => {
  const files = Array.from(((e.clipboardData || {}).files) || []).filter((f) => f.type.startsWith("image/"));
  if (files.length) {
    e.preventDefault();
    files.forEach(addComposerImage);
  }
});
function updateAttachAvailability() {
  const on = currentModelSupportsVision();
  if (on !== visionAvailable) {
    visionAvailable = on;
    if (!on) {
      pendingImages = [];
      renderComposerPreviews();
    }
  }
  const btn = $("attachBtn");
  if (!btn) return;
  btn.disabled = !on;
  btn.title = on ? t("attach_image") : t("attach_unavailable");
  btn.setAttribute("aria-label", btn.title);
}

$("composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (chatSubmitInFlight) return;
  const text = composerInput.value.trim();
  if (!text && !pendingImages.length) return;
  chatSubmitInFlight = true;
  composerInput.value = "";
  autosizeComposer();
  const at = now();
  const messageId = typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : String(Date.now()) + "-" + Math.random().toString(36).slice(2);
  const outgoingImages = pendingImages.map((item) => ({ name: item.name, data_url: item.dataUrl }));
  appendChat({
    kind: "user",
    text,
    at,
    message_id: messageId,
    attachments: outgoingImages.map((item) => ({ name: item.name, local_url: item.dataUrl })),
  });
  pendingImages = [];
  renderComposerPreviews();
  try {
    await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, at, message_id: messageId, attachments: outgoingImages }),
    });
  } catch { /* keep UI responsive */ }
  finally { chatSubmitInFlight = false; }
});

/* ------------------------------------------- session summary panel */
function toggleQuickPanel(open) {
  const panel = $("quickPanel");
  const btn = $("quickToggle");
  open = open ?? panel.hidden;
  panel.hidden = !open;
  btn.setAttribute("aria-expanded", open ? "true" : "false");
  btn.classList.toggle("active", open);
  if (open) {
    loadQuickSummary();
    panel.focus();
  }
}
$("quickToggle").addEventListener("click", () => toggleQuickPanel());
$("quickPanel").addEventListener("click", (e) => e.stopPropagation());

async function loadQuickSummary() {
  try {
    const [pRes, cRes] = await Promise.all([fetch("/api/permissions"), fetch("/api/config")]);
    const p = await pRes.json();
    const c = await cRes.json();
    const d = c.data || {};
    $("sumMode").textContent = p.mode || "–";
    const sb = p.sandbox_overrides || {};
    const parts = [];
    if (sb.network_deny !== false) parts.push(t("no_network"));
    if (sb.allow_destructive) parts.push(t("destructive"));
    if (sb.allow_chaining) parts.push(t("chaining"));
    if (sb.allow_workspace_escape) parts.push(t("ws_escape"));
    $("sumSandbox").textContent = parts.length ? parts.join(" · ") : t("sum_sandbox_none");
    const min = getPath(d, "metronome.interval_min_seconds") ?? 2;
    const max = getPath(d, "metronome.interval_max_seconds") ?? 60;
    const ack = getPath(d, "gateway.ack.timeout_seconds") ?? 3.5;
    const retries = getPath(d, "core.parse_retries_cortex") ?? 10;
    $("sumBehavior").textContent = [
      t("sum_metro").replace("{min}", min).replace("{max}", max),
      t("sum_ack").replace("{v}", ack),
      t("sum_retries").replace("{n}", retries),
    ].join(" · ");
    renderApprovalChip();
  } catch { /* server may be starting */ }
}

function renderApprovalChip() {
  const n = state.approvals.length;
  const chip = $("qpApprovals");
  if (chip) {
    chip.textContent = `${n} ${t("qp_pending")}`;
    chip.classList.toggle("has", n > 0);
  }
  const sum = $("sumApprovals");
  if (sum) sum.textContent = `${n} ${t("qp_pending")}`;
}
$("qpApprovals").addEventListener("click", pollApprovals);
$("qpOpenSettings").addEventListener("click", () => {
  toggleQuickPanel(false);
  switchView("settings");
});

/* ------------------------------------------------------------- vitals */
function renderVitals(vitals) {
  if (!vitals) return;
  $("vitalsMood").textContent = vitals.mood || "–";
  const mood = MOODS[vitals.mood] || MOODS.hollow;
  $("vitalsMood").style.color = mood.color;
  const moodIdx = { hollow: 0.05, brooding: 0.25, weary: 0.45, curious: 0.65, focused: 0.82, exalted: 0.97 }[vitals.mood] ?? 0.5;
  $("vitalsMoodFill").style.width = `${moodIdx * 100}%`;

  $("bigArousal").style.width = pct(vitals.arousal);
  $("bigArousalV").textContent = pct(vitals.arousal);
  $("bigFatigue").style.width = pct(vitals.fatigue);
  $("bigFatigueV").textContent = pct(vitals.fatigue);
  $("bigSleep").style.width = pct(vitals.sleep_pressure);
  $("bigSleepV").textContent = pct(vitals.sleep_pressure);

  const interval = state.lastInterval || 0;
  if (interval) {
    const ratio = Math.min(1, interval / 60);
    $("bigInterval").style.width = `${(1 - ratio) * 80 + 10}%`;
    $("bigIntervalV").textContent = `${interval.toFixed(1)}s`;
  }

  const drives = vitals.drive_state || {};
  const grid = $("drivesGrid");
  if (!grid.dataset.built) {
    grid.dataset.built = "1";
    Object.keys(drives).forEach((name) => {
      const div = document.createElement("div");
      div.className = "drive";
      div.innerHTML = `
<div class="drive-head"><span class="n">${esc(name)}</span><span class="v">0%</span></div>
<div class="drive-track"><div class="drive-fill"></div></div>`;
      grid.appendChild(div);
    });
  }
  Array.from(grid.children).forEach((div, i) => {
    const name = Object.keys(drives)[i];
    if (!name) return;
    const v = drives[name] || 0;
    div.querySelector(".drive-fill").style.width = pct(v);
    div.querySelector(".v").textContent = pct(v);
  });
}

/* ---------------------------------------------------------- activity */
$("activityFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".filter");
  if (!btn) return;
  state.activityFilter = btn.dataset.filter;
  document.querySelectorAll("#activityFilters .filter").forEach((f) => f.classList.toggle("active", f === btn));
  renderActivity();
});
$("activityClear").addEventListener("click", async () => {
  try {
    const response = await fetch("/api/activity/clear", { method: "POST" });
    if (!response.ok) throw new Error("activity clear failed");
    state.activity = [];
    state.activitySelected = null;
    renderStream();
    renderActivity();
  } catch (error) {
    console.error("activity clear failed", error);
  }
});
$("activityList").addEventListener("click", (e) => {
 const card = e.target.closest("[data-activity-id]");
 if (!card) return;
 state.activitySelected = card.dataset.activityId;
 renderActivity();
});
$("activityList").addEventListener("keydown", (e) => {
 if (e.key !== "Enter" && e.key !== " ") return;
 const card = e.target.closest("[data-activity-id]");
 if (!card) return;
 e.preventDefault();
 state.activitySelected = card.dataset.activityId;
 renderActivity();
});
function activityFilterMatches(row, filter) {
  if (filter === "all") return true;
  if (filter === "attention") return ["error", "running"].includes(activityStatus(row));
  if (filter === "system") return ["phase", "tick", "sleep"].includes(row.type);
  return row.type === filter;
}
function activityStatus(row) {
 if (row.fail || row.status === "error") return "error";
  if (row.status === "running") return "running";
  if (row.status === "success" || ["channel", "speak", "act"].includes(row.type) || row.tag === "llm-end") return "success";
 return "recorded";
}
const ACTIVITY_COPY = {
  en: {
    activity_kicker: "OPERATIONS LOG", activity_title: "Understand what VIGIL did", activity_intro: "Every event is explained in plain language. When something fails, select it for the exact error and a practical recovery path.", activity_live: "Live event feed",
    activity_recorded: "Recorded", activity_events_session: "events in this session", activity_completed: "Completed", activity_finished_ok: "finished without an error", activity_attention: "Needs attention", activity_errors_or_running: "errors or work in progress",
    activity_filter_all: "All events", activity_filter_attention: "Needs attention", activity_filter_channel: "Messages", activity_filter_llm: "Model work", activity_filter_act: "Actions", activity_filter_system: "System", activity_clear: "Clear activity", activity_timeline: "TIMELINE", activity_latest: "Latest events", activity_select_hint: "Select an event to inspect it", activity_empty_title: "No activity to show", activity_empty_body: "New messages, model calls, system cycles, and actions will appear here with a clear explanation.", activity_summary: "Activity summary", activity_controls: "Activity controls", activity_filter_label: "Filter activity", activity_detail_label: "Selected activity details",
    activity_visible: "{n} visible", activity_status_error: "Needs attention", activity_status_running: "In progress", activity_status_success: "Completed", activity_status_recorded: "Recorded",
    activity_type_channel: "Message", activity_type_speak: "Reply", activity_type_llm: "Model work", activity_type_act: "Action", activity_type_phase: "System phase", activity_type_tick: "System cycle", activity_type_sleep: "Rest state", activity_type_system: "System event", activity_model_service: "model service", activity_message_channel: "message channel", activity_runtime_action: "VIGIL action", activity_runtime: "VIGIL runtime",
    activity_error_model_title: "Model request did not finish", activity_error_model_detail: "The {source} request ended with an error before VIGIL received a usable result.", activity_error_action_title: "Action could not be completed", activity_error_action_detail: "{source} reported a failure{exit}.", activity_error_generic_title: "This event needs attention", activity_error_generic_detail: "VIGIL recorded an error. Review the diagnosis and correction steps before retrying.",
    activity_running_title: "Model request is in progress", activity_running_detail: "{source} is working on {purpose}. VIGIL will add the result when it finishes.", activity_llm_success_title: "Model request completed successfully", activity_llm_success_detail: "{source} finished {purpose}{duration}.", activity_action_success_title: "Action completed successfully", activity_action_success_detail: "{source} finished{duration}.", activity_channel_title: "Message received from {source}", activity_channel_detail: "VIGIL received the message and added it to the current context.", activity_channel_no_text: "VIGIL registered an incoming message.", activity_speak_title: "Response sent through {source}", activity_speak_detail: "VIGIL delivered the response successfully.", activity_phase_title: "System entered {source}", activity_phase_detail: "VIGIL progressed to the next part of its runtime cycle.", activity_tick_fallback_title: "Runtime cycle completed", activity_tick_detail: "VIGIL completed a scheduled loop cycle and is ready for the next one.", activity_sleep_finished: "VIGIL finished resting", activity_sleep_updated: "VIGIL updated its rest state", activity_sleep_detail: "Current stage: {stage}.", activity_sleep_detail_empty: "The runtime recorded a rest-state update.", activity_event_recorded: "System event recorded", activity_event_detail: "VIGIL recorded this event.",
    activity_error_auth_cause: "The service rejected or could not find the credentials used for this request.", activity_error_auth_1: "Open Settings and choose Provider access.", activity_error_auth_2: "Check that the provider key is present, current, and belongs to the selected provider.", activity_error_auth_3: "Save the settings, then run the request again.",
    activity_error_timeout_cause: "The service did not return a result before the allowed time limit.", activity_error_timeout_1: "Check that the provider or target service is responding normally.", activity_error_timeout_2: "Retry the request once; transient slowdowns often clear on a second attempt.", activity_error_timeout_3: "If it repeats, increase the relevant timeout in Settings or reduce the task size.",
    activity_error_network_cause: "VIGIL could not reach a required service over the network.", activity_error_network_1: "Confirm the local network and the provider endpoint are available.", activity_error_network_2: "Check the endpoint URL and any local gateway process.", activity_error_network_3: "Retry after connectivity is restored.",
    activity_error_permission_cause: "The action was blocked by VIGIL’s safety or permission settings.", activity_error_permission_1: "Open Settings and review the permission mode and sandbox restrictions.", activity_error_permission_2: "Allow only the specific capability the action requires.", activity_error_permission_3: "Run the action again after saving the revised policy.",
    activity_error_config_cause: "The required provider or model is not fully configured.", activity_error_config_1: "Open Settings and select Model center.", activity_error_config_2: "Assign an available model to the required role and confirm provider access.", activity_error_config_3: "Apply the configuration, then retry the request.",
    activity_error_notfound_cause: "VIGIL tried to use a resource that the target service could not find.", activity_error_notfound_1: "Check the selected model, endpoint, file, or action target in Settings.", activity_error_notfound_2: "Correct the name or address so it matches an available resource.", activity_error_notfound_3: "Retry after saving the correction.",
    activity_error_action_cause: "The action returned a non-zero result, so VIGIL stopped before it could confirm completion.", activity_error_action_1: "Read the technical detail below and the action reason shown in the event.", activity_error_action_2: "Correct the input, command target, or permission that the detail identifies.", activity_error_action_3: "Retry only after the underlying issue is corrected.",
    activity_error_generic_cause: "VIGIL received a failure response, but the runtime did not classify it more specifically.", activity_error_generic_1: "Read the technical detail below for the service’s exact message.", activity_error_generic_2: "Check the relevant input, provider configuration, and network connection.", activity_error_generic_3: "Retry after correcting the issue; if it repeats, retain this event detail for diagnosis.", activity_no_error_detail: "No additional error text was provided.",
    activity_duration: "Duration: {value}", activity_purpose: "Purpose: {value}", activity_risk: "Risk level: {value}", activity_reason: "Reason: {value}", activity_incoming: "Incoming content: {value}", activity_delivered: "Delivered content: {value}",
    activity_event_details: "EVENT DETAILS", activity_choose_event: "Choose an event", activity_choose_event_detail: "Select a timeline card to see what happened, the supporting details, and—when needed—a clear correction path.", activity_meta_status: "Status", activity_meta_time: "Time", activity_meta_source: "Source", activity_meta_type: "Type", activity_error_report: "ERROR REPORT", activity_what_caused: "What caused this", activity_how_to_correct: "How to correct it", activity_recommended_path: "Recommended path", activity_technical_detail: "Technical detail", activity_in_progress: "IN PROGRESS", activity_confirmed_event: "CONFIRMED EVENT", activity_what_doing: "What VIGIL is doing", activity_confirmed_outcome: "Confirmed outcome", activity_running_outcome: "VIGIL is waiting for this operation to complete. The timeline will update when a result is available.", activity_success_outcome: "The operation completed without a reported error. No correction is required at this time.", activity_supporting_detail: "Supporting detail", activity_suggested_correction: "Suggested correction"
  },
  ja: {
    activity_kicker: "運用ログ", activity_title: "VIGIL の実行内容を把握", activity_intro: "各イベントを分かりやすく説明します。失敗した場合は、イベントを選択すると詳細なエラーと実践的な修正手順を確認できます。", activity_live: "ライブイベントフィード",
    activity_recorded: "記録済み", activity_events_session: "このセッションのイベント", activity_completed: "完了", activity_finished_ok: "エラーなく完了", activity_attention: "要確認", activity_errors_or_running: "エラーまたは処理中",
    activity_filter_all: "すべて", activity_filter_attention: "要確認", activity_filter_channel: "メッセージ", activity_filter_llm: "モデル処理", activity_filter_act: "アクション", activity_filter_system: "システム", activity_clear: "アクティビティを消去", activity_timeline: "タイムライン", activity_latest: "最新のイベント", activity_select_hint: "イベントを選択して詳細を確認", activity_empty_title: "表示するアクティビティがありません", activity_empty_body: "新しいメッセージ、モデル呼び出し、システムサイクル、アクションが分かりやすい説明とともにここに表示されます。", activity_summary: "アクティビティの概要", activity_controls: "アクティビティ操作", activity_filter_label: "アクティビティを絞り込む", activity_detail_label: "選択したアクティビティの詳細",
    activity_visible: "{n} 件を表示", activity_status_error: "要確認", activity_status_running: "処理中", activity_status_success: "完了", activity_status_recorded: "記録済み",
    activity_type_channel: "メッセージ", activity_type_speak: "応答", activity_type_llm: "モデル処理", activity_type_act: "アクション", activity_type_phase: "システムフェーズ", activity_type_tick: "システムサイクル", activity_type_sleep: "休止状態", activity_type_system: "システムイベント", activity_model_service: "モデルサービス", activity_message_channel: "メッセージチャネル", activity_runtime_action: "VIGIL のアクション", activity_runtime: "VIGIL ランタイム",
    activity_error_model_title: "モデルリクエストが完了しませんでした", activity_error_model_detail: "{source} へのリクエストは、VIGIL が利用可能な結果を受け取る前にエラーで終了しました。", activity_error_action_title: "アクションを完了できませんでした", activity_error_action_detail: "{source} で失敗が報告されました{exit}。", activity_error_generic_title: "このイベントは確認が必要です", activity_error_generic_detail: "VIGIL がエラーを記録しました。再試行する前に診断結果と修正手順を確認してください。",
    activity_running_title: "モデルリクエストを処理中です", activity_running_detail: "{source} が {purpose} を処理しています。完了すると VIGIL が結果を追加します。", activity_llm_success_title: "モデルリクエストが正常に完了しました", activity_llm_success_detail: "{source} が {purpose} を完了しました{duration}。", activity_action_success_title: "アクションが正常に完了しました", activity_action_success_detail: "{source} が完了しました{duration}。", activity_channel_title: "{source} からメッセージを受信", activity_channel_detail: "VIGIL はメッセージを受信し、現在のコンテキストに追加しました。", activity_channel_no_text: "VIGIL は受信メッセージを記録しました。", activity_speak_title: "{source} 経由で応答を送信", activity_speak_detail: "VIGIL は応答を正常に送信しました。", activity_phase_title: "システムが {source} に移行", activity_phase_detail: "VIGIL はランタイムサイクルの次の段階に進みました。", activity_tick_fallback_title: "ランタイムサイクルが完了しました", activity_tick_detail: "VIGIL は予定されたループサイクルを完了し、次のサイクルの準備ができています。", activity_sleep_finished: "VIGIL は休止を終了しました", activity_sleep_updated: "VIGIL の休止状態が更新されました", activity_sleep_detail: "現在の段階: {stage}。", activity_sleep_detail_empty: "ランタイムが休止状態の更新を記録しました。", activity_event_recorded: "システムイベントを記録しました", activity_event_detail: "VIGIL がこのイベントを記録しました。",
    activity_error_auth_cause: "サービスがこのリクエストの認証情報を拒否したか、認証情報を見つけられませんでした。", activity_error_auth_1: "設定を開き、「プロバイダアクセス」を選択します。", activity_error_auth_2: "プロバイダキーが存在し、有効で、選択中のプロバイダのものであることを確認します。", activity_error_auth_3: "設定を保存してから、もう一度リクエストを実行します。",
    activity_error_timeout_cause: "許可された時間内にサービスから結果が返りませんでした。", activity_error_timeout_1: "プロバイダまたは対象サービスが正常に応答していることを確認します。", activity_error_timeout_2: "一度だけ再試行します。一時的な遅延は再試行で解消することがあります。", activity_error_timeout_3: "繰り返す場合は、設定で該当するタイムアウトを延ばすか、タスクを小さくします。",
    activity_error_network_cause: "VIGIL はネットワーク経由で必要なサービスに接続できませんでした。", activity_error_network_1: "ローカルネットワークとプロバイダのエンドポイントが利用可能であることを確認します。", activity_error_network_2: "エンドポイント URL とローカルゲートウェイのプロセスを確認します。", activity_error_network_3: "接続が復旧してから再試行します。",
    activity_error_permission_cause: "VIGIL の安全設定または権限設定によりアクションがブロックされました。", activity_error_permission_1: "設定を開き、権限モードとサンドボックス制限を確認します。", activity_error_permission_2: "アクションに必要な機能だけを許可します。", activity_error_permission_3: "変更したポリシーを保存してから、再度アクションを実行します。",
    activity_error_config_cause: "必要なプロバイダまたはモデルが完全に設定されていません。", activity_error_config_1: "設定を開き、「モデルセンター」を選択します。", activity_error_config_2: "必要なロールに利用可能なモデルを割り当て、プロバイダアクセスを確認します。", activity_error_config_3: "設定を適用してから、リクエストを再試行します。",
    activity_error_notfound_cause: "VIGIL は対象サービスが見つけられないリソースを使用しようとしました。", activity_error_notfound_1: "設定で選択中のモデル、エンドポイント、ファイル、またはアクションの対象を確認します。", activity_error_notfound_2: "利用可能なリソースに合わせて名前またはアドレスを修正します。", activity_error_notfound_3: "修正を保存してから再試行します。",
    activity_error_action_cause: "アクションがゼロ以外の結果を返したため、VIGIL は完了を確認する前に停止しました。", activity_error_action_1: "下の技術的な詳細とイベントに表示されたアクション理由を確認します。", activity_error_action_2: "詳細が示す入力、コマンドの対象、または権限を修正します。", activity_error_action_3: "根本原因を修正してから再試行します。",
    activity_error_generic_cause: "VIGIL は失敗応答を受け取りましたが、ランタイムはより具体的に分類できませんでした。", activity_error_generic_1: "サービスの正確なメッセージを、下の技術的な詳細で確認します。", activity_error_generic_2: "関連する入力、プロバイダ設定、ネットワーク接続を確認します。", activity_error_generic_3: "問題を修正してから再試行します。繰り返す場合は、診断用にこのイベント詳細を保持します。", activity_no_error_detail: "追加のエラー詳細は提供されませんでした。",
    activity_duration: "所要時間: {value}", activity_purpose: "目的: {value}", activity_risk: "リスクレベル: {value}", activity_reason: "理由: {value}", activity_incoming: "受信内容: {value}", activity_delivered: "送信内容: {value}",
    activity_event_details: "イベント詳細", activity_choose_event: "イベントを選択", activity_choose_event_detail: "タイムラインのカードを選択すると、発生内容、補足情報、必要に応じた修正手順を確認できます。", activity_meta_status: "状態", activity_meta_time: "時刻", activity_meta_source: "情報元", activity_meta_type: "種類", activity_error_report: "エラーレポート", activity_what_caused: "原因", activity_how_to_correct: "修正方法", activity_recommended_path: "推奨手順", activity_technical_detail: "技術的な詳細", activity_in_progress: "処理中", activity_confirmed_event: "確認済みイベント", activity_what_doing: "VIGIL が実行中の内容", activity_confirmed_outcome: "確認された結果", activity_running_outcome: "VIGIL はこの操作の完了を待っています。結果が利用可能になるとタイムラインを更新します。", activity_success_outcome: "この操作はエラー報告なしで完了しました。現時点で修正は必要ありません。", activity_supporting_detail: "補足情報", activity_suggested_correction: "推奨される修正"
  },
  zh: {
    activity_kicker: "运行日志", activity_title: "了解 VIGIL 的执行内容", activity_intro: "每个事件都会用清晰的语言说明。发生故障时，选择该事件即可查看准确错误和实际修复路径。", activity_live: "实时事件流",
    activity_recorded: "已记录", activity_events_session: "本次会话中的事件", activity_completed: "已完成", activity_finished_ok: "已无错误完成", activity_attention: "需要关注", activity_errors_or_running: "错误或正在处理",
    activity_filter_all: "全部事件", activity_filter_attention: "需要关注", activity_filter_channel: "消息", activity_filter_llm: "模型工作", activity_filter_act: "操作", activity_filter_system: "系统", activity_clear: "清除活动", activity_timeline: "时间线", activity_latest: "最新事件", activity_select_hint: "选择一个事件以查看详情", activity_empty_title: "没有可显示的活动", activity_empty_body: "新的消息、模型调用、系统周期和操作将显示在这里，并附带清晰说明。", activity_summary: "活动摘要", activity_controls: "活动控制", activity_filter_label: "筛选活动", activity_detail_label: "所选活动详情",
    activity_visible: "显示 {n} 项", activity_status_error: "需要关注", activity_status_running: "进行中", activity_status_success: "已完成", activity_status_recorded: "已记录",
    activity_type_channel: "消息", activity_type_speak: "回复", activity_type_llm: "模型工作", activity_type_act: "操作", activity_type_phase: "系统阶段", activity_type_tick: "系统周期", activity_type_sleep: "休眠状态", activity_type_system: "系统事件", activity_model_service: "模型服务", activity_message_channel: "消息渠道", activity_runtime_action: "VIGIL 操作", activity_runtime: "VIGIL 运行时",
    activity_error_model_title: "模型请求未完成", activity_error_model_detail: "来自 {source} 的请求在 VIGIL 收到可用结果前因错误结束。", activity_error_action_title: "操作未能完成", activity_error_action_detail: "{source} 报告了失败{exit}。", activity_error_generic_title: "此事件需要关注", activity_error_generic_detail: "VIGIL 记录了错误。重试前请查看诊断结果和修复步骤。",
    activity_running_title: "模型请求正在进行", activity_running_detail: "{source} 正在处理 {purpose}。完成后 VIGIL 会添加结果。", activity_llm_success_title: "模型请求已成功完成", activity_llm_success_detail: "{source} 已完成 {purpose}{duration}。", activity_action_success_title: "操作已成功完成", activity_action_success_detail: "{source} 已完成{duration}。", activity_channel_title: "已收到来自 {source} 的消息", activity_channel_detail: "VIGIL 已接收该消息并将其加入当前上下文。", activity_channel_no_text: "VIGIL 已记录一条传入消息。", activity_speak_title: "已通过 {source} 发送回复", activity_speak_detail: "VIGIL 已成功发送回复。", activity_phase_title: "系统已进入 {source}", activity_phase_detail: "VIGIL 已进入运行周期的下一阶段。", activity_tick_fallback_title: "运行周期已完成", activity_tick_detail: "VIGIL 已完成计划的循环周期，并准备开始下一次周期。", activity_sleep_finished: "VIGIL 已结束休眠", activity_sleep_updated: "VIGIL 已更新休眠状态", activity_sleep_detail: "当前阶段：{stage}。", activity_sleep_detail_empty: "运行时已记录休眠状态更新。", activity_event_recorded: "已记录系统事件", activity_event_detail: "VIGIL 已记录此事件。",
    activity_error_auth_cause: "服务拒绝了此次请求所用的凭据，或找不到这些凭据。", activity_error_auth_1: "打开设置并选择“提供商访问”。", activity_error_auth_2: "检查提供商密钥是否存在、有效并属于当前选择的提供商。", activity_error_auth_3: "保存设置后再次运行请求。",
    activity_error_timeout_cause: "服务未能在允许的时间限制内返回结果。", activity_error_timeout_1: "确认提供商或目标服务正常响应。", activity_error_timeout_2: "重试一次；临时变慢通常会在第二次尝试时恢复。", activity_error_timeout_3: "若反复发生，请在设置中增加相关超时，或缩小任务规模。",
    activity_error_network_cause: "VIGIL 无法通过网络连接到所需服务。", activity_error_network_1: "确认本地网络和提供商端点可用。", activity_error_network_2: "检查端点 URL 和任何本地网关进程。", activity_error_network_3: "连接恢复后重试。",
    activity_error_permission_cause: "该操作被 VIGIL 的安全或权限设置阻止。", activity_error_permission_1: "打开设置并检查权限模式和沙箱限制。", activity_error_permission_2: "只允许该操作所需的具体能力。", activity_error_permission_3: "保存修订后的策略后再次运行操作。",
    activity_error_config_cause: "所需的提供商或模型尚未完全配置。", activity_error_config_1: "打开设置并选择“模型中心”。", activity_error_config_2: "为所需角色分配可用模型，并确认提供商访问。", activity_error_config_3: "应用配置后重试请求。",
    activity_error_notfound_cause: "VIGIL 尝试使用目标服务找不到的资源。", activity_error_notfound_1: "检查设置中选择的模型、端点、文件或操作目标。", activity_error_notfound_2: "修正名称或地址，使其与可用资源匹配。", activity_error_notfound_3: "保存修正后重试。",
    activity_error_action_cause: "操作返回了非零结果，因此 VIGIL 在确认完成前停止。", activity_error_action_1: "查看下方技术详情和事件中显示的操作原因。", activity_error_action_2: "修正详情指出的输入、命令目标或权限。", activity_error_action_3: "仅在根本问题已修复后重试。",
    activity_error_generic_cause: "VIGIL 收到了失败响应，但运行时未能进行更具体的分类。", activity_error_generic_1: "在下方技术详情中查看服务的准确消息。", activity_error_generic_2: "检查相关输入、提供商配置和网络连接。", activity_error_generic_3: "修正问题后重试；如反复发生，请保留此事件详情以便诊断。", activity_no_error_detail: "未提供额外错误文本。",
    activity_duration: "耗时：{value}", activity_purpose: "用途：{value}", activity_risk: "风险级别：{value}", activity_reason: "原因：{value}", activity_incoming: "传入内容：{value}", activity_delivered: "已发送内容：{value}",
    activity_event_details: "事件详情", activity_choose_event: "选择一个事件", activity_choose_event_detail: "选择时间线卡片即可查看发生了什么、支持详情，以及在需要时查看明确的修复路径。", activity_meta_status: "状态", activity_meta_time: "时间", activity_meta_source: "来源", activity_meta_type: "类型", activity_error_report: "错误报告", activity_what_caused: "发生原因", activity_how_to_correct: "如何修复", activity_recommended_path: "建议路径", activity_technical_detail: "技术详情", activity_in_progress: "进行中", activity_confirmed_event: "已确认事件", activity_what_doing: "VIGIL 正在执行的操作", activity_confirmed_outcome: "已确认结果", activity_running_outcome: "VIGIL 正在等待此操作完成。结果可用后，时间线会更新。", activity_success_outcome: "操作已完成，未报告错误。目前不需要修复。", activity_supporting_detail: "支持详情", activity_suggested_correction: "建议修复"
  },
};
function activityT(key, vars = {}) {
  const lang = typeof state !== "undefined" && ACTIVITY_COPY[state.lang] ? state.lang : "en";
  return fmtTpl(ACTIVITY_COPY[lang][key] || ACTIVITY_COPY.en[key] || key, vars);
}
function applyActivityI18n() {
  document.querySelectorAll("[data-activity-i18n]").forEach((el) => { el.textContent = activityT(el.dataset.activityI18n); });
  document.querySelectorAll("[data-activity-aria-label]").forEach((el) => { el.setAttribute("aria-label", activityT(el.dataset.activityAriaLabel)); });
  if (state.view === "activity") renderActivity();
}
function activityStatusLabel(status) {
  return activityT(`activity_status_${status}`);
}
function activityTypeLabel(row) {
  if (row.type === "specialist") return state.lang === "ja" ? "専門エージェント" : "Specialist";
  return activityT(`activity_type_${{ channel: "channel", speak: "speak", llm: "llm", act: "act", phase: "phase", tick: "tick", sleep: "sleep" }[row.type] || "system"}`);
}
function activitySource(row) {
  if (row.type === "llm") return [row.provider, row.model].filter(Boolean).join(" / ") || activityT("activity_model_service");
  if (["channel", "speak"].includes(row.type)) return row.channel || activityT("activity_message_channel");
  if (row.type === "act") return row.actionType || activityT("activity_runtime_action");
  if (row.type === "specialist") return ["specialist", row.specialistDomain].filter(Boolean).join(" / ");
  if (row.type === "phase") return row.phase || activityT("activity_runtime");
  return activityT("activity_runtime");
}
function activityPresentation(row) {
  const status = activityStatus(row);
  const source = activitySource(row);
  if (status === "error") {
    if (row.type === "llm") return { title: activityT("activity_error_model_title"), detail: activityT("activity_error_model_detail", { source }) };
    if (row.type === "act") return { title: activityT("activity_error_action_title"), detail: activityT("activity_error_action_detail", { source, exit: row.exitCode !== undefined && row.exitCode !== null ? ` (${row.exitCode})` : "" }) };
    return { title: activityT("activity_error_generic_title"), detail: activityT("activity_error_generic_detail") };
  }
  if (status === "running") return { title: row.type === "specialist" ? row.msg : activityT("activity_running_title"), detail: row.type === "specialist" ? (row.ctx || activityT("activity_event_detail")) : activityT("activity_running_detail", { source, purpose: row.purpose || activityT("activity_model_service") }) };
  if (row.type === "specialist") return { title: row.msg || activityT("activity_event_recorded"), detail: row.ctx || activityT("activity_event_detail") };
  if (row.type === "llm") return { title: activityT("activity_llm_success_title"), detail: activityT("activity_llm_success_detail", { source, purpose: row.purpose || activityT("activity_model_service"), duration: row.durationMs ? ` ${fmtDur(row.durationMs)}` : "" }) };
  if (row.type === "act") return { title: activityT("activity_action_success_title"), detail: activityT("activity_action_success_detail", { source, duration: row.durationMs ? ` ${fmtDur(row.durationMs)}` : "" }) };
  if (row.type === "channel") return { title: activityT("activity_channel_title", { source }), detail: row.messageText ? activityT("activity_channel_detail") : activityT("activity_channel_no_text") };
  if (row.type === "speak") return { title: activityT("activity_speak_title", { source }), detail: activityT("activity_speak_detail") };
  if (row.type === "phase") return { title: activityT("activity_phase_title", { source }), detail: row.phaseDetail || activityT("activity_phase_detail") };
  if (row.type === "tick") return { title: row.msg || activityT("activity_tick_fallback_title"), detail: row.ctx || activityT("activity_tick_detail") };
  if (row.type === "sleep") return { title: row.sleepState === "end" ? activityT("activity_sleep_finished") : activityT("activity_sleep_updated"), detail: row.stage ? activityT("activity_sleep_detail", { stage: row.stage }) : activityT("activity_sleep_detail_empty") };
  return { title: row.msg || activityT("activity_event_recorded"), detail: row.ctx || activityT("activity_event_detail") };
}
function diagnoseActivityError(row) {
  const raw = String(row.error || row.ctx || row.msg || activityT("activity_no_error_detail"));
  const text = raw.toLowerCase();
  const guide = (prefix) => ({ cause: activityT(`${prefix}_cause`), steps: [activityT(`${prefix}_1`), activityT(`${prefix}_2`), activityT(`${prefix}_3`)], raw });
  if (/(unauthori[sz]ed|forbidden|api.?key|credential|401|403|authentication)/.test(text)) return guide("activity_error_auth");
  if (/(timeout|timed out|deadline|took too long)/.test(text)) return guide("activity_error_timeout");
  if (/(network|connection|econn|socket|dns|fetch|offline)/.test(text)) return guide("activity_error_network");
  if (/(permission|denied|policy|not allowed|blocked)/.test(text)) return guide("activity_error_permission");
  if (/(not configured|no model|missing model|provider.*missing)/.test(text)) return guide("activity_error_config");
  if (/(not found|404|does not exist|unknown model)/.test(text)) return guide("activity_error_notfound");
  if (row.type === "act" || /(exit code|command|process)/.test(text)) return guide("activity_error_action");
  return guide("activity_error_generic");
}
function activityEvidence(row) {
  const evidence = [];
  if (row.durationMs) evidence.push(activityT("activity_duration", { value: fmtDur(row.durationMs) }));
  if (row.purpose) evidence.push(activityT("activity_purpose", { value: row.purpose }));
  if (row.risk) evidence.push(activityT("activity_risk", { value: row.risk }));
  if (row.reason) evidence.push(activityT("activity_reason", { value: row.reason }));
  if (row.messageText) evidence.push(activityT("activity_incoming", { value: row.messageText }));
  if (row.output) evidence.push(activityT("activity_delivered", { value: row.output }));
  if (row.ctx && !row.fail && !evidence.includes(row.ctx)) evidence.push(row.ctx);
  return evidence;
}
function eventGlyph(status) { return { error: "!", running: "…", success: "✓", recorded: "•" }[status] || "•"; }
function renderActivityInspector(row) {
  const inspector = $("activityInspector");
  if (!row) {
    inspector.innerHTML = `<div class="activity-inspector-empty"><span class="activity-inspector-empty-mark" aria-hidden="true">⌁</span><p class="activity-panel-label">${esc(activityT("activity_event_details"))}</p><h2>${esc(activityT("activity_choose_event"))}</h2><p>${esc(activityT("activity_choose_event_detail"))}</p></div>`;
    return;
  }
  const status = activityStatus(row);
  const present = activityPresentation(row);
  const meta = [[activityT("activity_meta_status"), activityStatusLabel(status)], [activityT("activity_meta_time"), row.t], [activityT("activity_meta_source"), activitySource(row)], [activityT("activity_meta_type"), activityTypeLabel(row)]];
  const metaMarkup = meta.map(([label, value]) => `<div class="activity-detail-meta"><span>${esc(label)}</span><strong>${esc(String(value || "—"))}</strong></div>`).join("");
  if (status === "error") {
    const guide = diagnoseActivityError(row);
    const steps = guide.steps.map((step, index) => `<li><span>${index + 1}</span><p>${esc(step)}</p></li>`).join("");
    inspector.innerHTML = `<div class="activity-inspector-head error"><div class="activity-inspector-icon">!</div><div><p class="activity-panel-label">${esc(activityT("activity_error_report"))}</p><h2>${esc(present.title)}</h2><p>${esc(present.detail)}</p></div></div><div class="activity-detail-meta-grid">${metaMarkup}</div><section class="activity-detail-block"><h3>${esc(activityT("activity_what_caused"))}</h3><p>${esc(guide.cause)}</p></section><section class="activity-detail-block recovery"><div class="activity-detail-title"><h3>${esc(activityT("activity_how_to_correct"))}</h3><span>${esc(activityT("activity_recommended_path"))}</span></div><ol class="activity-recovery-steps">${steps}</ol></section><details class="activity-technical" open><summary>${esc(activityT("activity_technical_detail"))}</summary><pre>${esc(guide.raw)}</pre></details>`;
    return;
  }
  const evidence = activityEvidence(row);
  const label = status === "running" ? activityT("activity_in_progress") : activityT("activity_confirmed_event");
  const outcomeTitle = status === "running" ? activityT("activity_what_doing") : activityT("activity_confirmed_outcome");
  const outcome = status === "running" ? activityT("activity_running_outcome") : activityT("activity_success_outcome");
  inspector.innerHTML = `<div class="activity-inspector-head ${status}"><div class="activity-inspector-icon">${eventGlyph(status)}</div><div><p class="activity-panel-label">${esc(label)}</p><h2>${esc(present.title)}</h2><p>${esc(present.detail)}</p></div></div><div class="activity-detail-meta-grid">${metaMarkup}</div><section class="activity-detail-block"><h3>${esc(outcomeTitle)}</h3><p>${esc(outcome)}</p></section>${evidence.length ? `<section class="activity-detail-block"><h3>${esc(activityT("activity_supporting_detail"))}</h3><ul class="activity-evidence">${evidence.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></section>` : ""}`;
}
function renderActivity() {
  const filter = state.activityFilter;
  const list = $("activityList");
 list.setAttribute("aria-busy", "true");
  list.innerHTML = "";
 const rows = state.activity.filter((r) => activityFilterMatches(r, filter));
 const total = state.activity.length;
 const completed = state.activity.filter((r) => activityStatus(r) === "success").length;
 const attention = state.activity.filter((r) => ["error", "running"].includes(activityStatus(r))).length;
 $("activityTotal").textContent = total;
 $("activitySuccess").textContent = completed;
 $("activityAttention").textContent = attention;
 $("activityCount").textContent = activityT("activity_visible", { n: rows.length });
 if (!state.activitySelected || !state.activity.some((r) => r.id === state.activitySelected)) {
   const firstAttention = state.activity.find((r) => activityStatus(r) === "error") || state.activity.find((r) => activityStatus(r) === "running");
   state.activitySelected = (firstAttention || rows[0] || {}).id || null;
 }
  rows.forEach((r) => {
   const status = activityStatus(r);
   const present = activityPresentation(r);
   const card = document.createElement("article");
   card.className = `activity-card ${status} ${state.activitySelected === r.id ? "selected" : ""}`;
   card.dataset.activityId = r.id;
   card.tabIndex = 0;
   card.setAttribute("role", "button");
   card.setAttribute("aria-pressed", state.activitySelected === r.id ? "true" : "false");
   const recovery = status === "error" ? diagnoseActivityError(r).steps[0] : "";
   card.innerHTML = `<div class="activity-card-status" aria-hidden="true">${eventGlyph(status)}</div><div class="activity-card-main"><div class="activity-card-top"><span class="activity-card-type">${esc(activityTypeLabel(r))}</span><span class="activity-card-time">${esc(r.t)}</span></div><h3>${esc(present.title)}</h3><p>${esc(present.detail)}</p>${recovery ? `<div class="activity-card-recovery"><strong>${esc(activityT("activity_suggested_correction"))}</strong><span>${esc(recovery)}</span></div>` : ""}<div class="activity-card-footer"><span class="activity-card-source">${esc(activitySource(r))}</span><span class="activity-card-state ${status}">${esc(activityStatusLabel(status))}</span></div></div><span class="activity-card-arrow" aria-hidden="true">›</span>`;
   list.appendChild(card);
  });
  const empty = $("activityEmpty");
  if (empty) empty.hidden = rows.length > 0;
 const selected = state.activity.find((r) => r.id === state.activitySelected);
 renderActivityInspector(selected || null);
 list.setAttribute("aria-busy", "false");
}
/* ---------------------------------------------------------- settings */
let cfgData = null;
let permissionsLoaded = false;
function getPath(obj, path) {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
function setPath(obj, path, value) {
  const keys = path.split(".");
  let o = obj;
  for (let i = 0; i < keys.length - 1; i++) {
    if (typeof o[keys[i]] !== "object" || o[keys[i]] === null) o[keys[i]] = {};
    o = o[keys[i]];
  }
  o[keys[keys.length - 1]] = value;
}

async function loadSettings(force = false) {
  if (cfgData && !force) return;
  cfgData = null;
  permissionsLoaded = false;
  workAreasLoaded = false;
  try {
    const [cfgRes, secRes] = await Promise.all([
      fetch("/api/config"),
      fetch("/api/secrets"),
    ]);
    const cfg = await cfgRes.json();
    const sec = await secRes.json();
    cfgData = cfg.data || {};
    state.configYaml = cfg.yaml || "";
    state.configRev = typeof cfg.rev === "number" ? cfg.rev : null;
    state.secrets = sec;
    buildSettings();
  } catch { /* retry on next visit */ }
}

function buildSettings() {
  renderModelCenter();
  renderSecrets(state.secrets || {});
  renderBehavior();
  renderGovernance();
  loadPermissions();
  loadWorkAreas();
  $("configYaml").value = (state.configYaml || "");
  wireBrandingSettings();
  loadBranding();
}

let brandingWired = false;
function wireBrandingSettings() {
  if (brandingWired) return;
  const saveBtn = $("saveBrandName");
  if (!saveBtn) return;
  brandingWired = true;
  const status = $("brandSaveStatus");
  saveBtn.addEventListener("click", () => saveBrandName($("brandNameInput").value));
  $("resetBrandName").addEventListener("click", () => saveBrandName("VIGIL"));
  async function saveBrandName(name) {
    const trimmed = String(name || "").trim();
    if (!trimmed) {
      if (status) status.textContent = t("branding_failed");
      return;
    }
    saveBtn.disabled = true;
    try {
      const res = await fetch("/api/branding", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ display_name: trimmed }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        $("brandNameInput").value = data.display_name;
        if (window.VIGILBrand) window.VIGILBrand.apply(data.display_name);
        if (status) status.textContent = t("branding_saved");
      } else {
        if (status) status.textContent = `${t("branding_failed")} ${data.error || ""}`.trim();
      }
    } catch {
      if (status) status.textContent = t("branding_failed");
    } finally {
      saveBtn.disabled = false;
    }
  }
}

async function loadBranding() {
  const input = $("brandNameInput");
  if (!input) return;
  try {
    const res = await fetch("/api/branding");
    const data = await res.json();
    input.value = data.display_name || window.VIGILBrand?.name || "VIGIL";
  } catch {
    input.value = window.VIGILBrand?.name || "VIGIL";
  }
}

let MODEL_PROVIDERS = [];
let providerCatalog = [];
const PROVIDER_ID_ALIASES = { nim: "nvidia-nim" };
const MODEL_ROLES = [
  ["cortex", "role_cortex", "role_cortex_hint"], ["undercurrent", "role_undercurrent", "role_undercurrent_hint"],
  ["savants", "role_savants", "role_savants_hint"], ["letters", "role_letters", "role_letters_hint"],
];
let modelBindings = {};
let modelCatalog = [];
let modelSwitchingEnabled = false;
let modelCenterWired = false;

let settingsNavigationWired = false;
function splitBinding(value) {
  const [provider, ...rest] = String(value || "").split(":");
  return { provider, model: rest.join(":") };
}
function catalogProviderId(provider) { return PROVIDER_ID_ALIASES[provider] || provider; }
function providerLabel(provider) {
  const item = providerCatalog.find((entry) => entry.id === catalogProviderId(provider));
  return item?.name || provider;
}
function pickerText(key) {
  const keys = { provider: "provider_search", model: "search_models", results: "provider_results", noProvider: "no_provider_matches", noModel: "no_model_matches" };
  return localeCopy(keys[key]);
}
function matchesPickerSearch(query, ...values) {
  const needle = String(query || "").trim().normalize("NFKC").toLocaleLowerCase();
  return !needle || values.join(" ").normalize("NFKC").toLocaleLowerCase().includes(needle);
}
function modelValue(item) { return item?.model || item?.id || ""; }
function modelResultsLabel(shown, total) {
  return pickerText("results").replace("{shown}", shown).replace("{total}", total);
}
function renderProviderOptions(query = "", preferred = "") {
  const provider = $("setProvider");
  if (!provider) return "";
  const previous = catalogProviderId(preferred || provider.value);
  const visible = MODEL_PROVIDERS.filter(([id, label]) => matchesPickerSearch(query, id, label));
  provider.innerHTML = visible.length
    ? visible.map(([id, label]) => `<option value="${esc(id)}">${esc(t(label))}</option>`).join("")
    : `<option value="">${esc(pickerText("noProvider"))}</option>`;
  const next = visible.some(([id]) => id === previous) ? previous : (visible[0]?.[0] || "");
  provider.value = next;
  provider.disabled = !visible.length;
  return next;
}
function setModelPickerMessage(message, { searchable = false, count = "" } = {}) {
  const model = $("setModel"); const search = $("modelSearch"); const note = $("modelNote"); const bind = $("bindModelBtn"); const countNode = $("modelCount");
  if (!model) return;
  model.innerHTML = `<option value="">${esc(message)}</option>`;
  model.disabled = true;
  if (search) search.disabled = !searchable;
  if (countNode) countNode.textContent = count;
  if (bind) bind.disabled = true;
  if (note) note.innerHTML = `<span class="preview-icon">i</span><span>${esc(message)}</span>`;
}
function renderModelOptions(query = "", preferred = "") {
  const model = $("setModel"); const search = $("modelSearch"); const bind = $("bindModelBtn"); const countNode = $("modelCount");
  if (!model) return;
  const previous = preferred || model.value;
  const visible = modelCatalog.filter((item) => matchesPickerSearch(query, modelValue(item), item?.id, item?.tier, item?.context_window));
  if (!visible.length) {
    const message = modelCatalog.length ? pickerText("noModel") : t("no_models");
    setModelPickerMessage(message, { searchable: Boolean(modelCatalog.length), count: modelCatalog.length ? modelResultsLabel(0, modelCatalog.length) : "" });
    return;
  }
  model.innerHTML = visible.map((item) => {
    const value = modelValue(item);
    return `<option value="${esc(value)}" data-context="${item.context_window || ""}" data-tier="${esc(item.tier || "")}">${esc(value)}</option>`;
  }).join("");
  const next = visible.some((item) => modelValue(item) === previous) ? previous : modelValue(visible[0]);
  model.value = next;
  model.disabled = false;
  if (search) search.disabled = false;
  if (countNode) countNode.textContent = modelResultsLabel(visible.length, modelCatalog.length);
  if (bind) bind.disabled = false;
  updateModelPreview();
}
function roleLabel(role) { const item = MODEL_ROLES.find(([id]) => id === role); return item ? t(item[1]) : role; }
function roleHint(role) { const item = MODEL_ROLES.find(([id]) => id === role); return item ? t(item[2]) : ""; }

// The thinking level sits in the same frame as provider/model so the whole
// reasoning setup is configured in one place.  It mirrors core.thinking_level
// and saves immediately; the Behavior section select stays in sync.
function syncThinkingLevelUI() {
  const picker = $("modelThinkingLevel");
  if (!picker) return;
  picker.value = getPath(cfgData || {}, "core.thinking_level") ?? "medium";
  const behaviorSelect = $("cfgThinkingLevel");
  if (behaviorSelect) behaviorSelect.value = picker.value;
}

async function applyThinkingLevel(level) {
  const previous = getPath(cfgData || {}, "core.thinking_level") ?? "medium";
  if (level === previous) return;
  setStatus($("modelSaveStatus"), t("saving"));
  const ok = await saveConfig({ data: { core: { thinking_level: level } } }, $("modelSaveStatus"));
  if (!ok) {
    syncThinkingLevelUI();
    return;
  }
  setPath(cfgData, "core.thinking_level", level);
  const behaviorSelect = $("cfgThinkingLevel");
  if (behaviorSelect) behaviorSelect.value = level;
}

async function renderModelCenter() {
  const purpose = $("setPurpose");
  const provider = $("setProvider");
  if (!purpose || !provider) return;
  const bindingsRes = await fetch("/api/bindings").catch(() => null);
  const bindingsData = bindingsRes ? await bindingsRes.json().catch(() => ({})) : {};
  modelBindings = bindingsData.purposes || {};
  modelSwitchingEnabled = Boolean(bindingsData.model_switching_enabled);
  const providerRes = await fetch("/api/providers").catch(() => null);
  const providerData = providerRes ? await providerRes.json().catch(() => ({})) : {};
  providerCatalog = providerData.providers || [];
  MODEL_PROVIDERS = providerCatalog.map((item) => [item.id, item.name]);
  purpose.innerHTML = MODEL_ROLES.map(([id, label]) => `<option value="${id}">${esc(t(label))}</option>`).join("");
  if (!purpose.value) purpose.value = "cortex";
  const providerSearch = $("providerSearch"); const modelSearch = $("modelSearch");
  if (providerSearch) {
    providerSearch.value = "";
    providerSearch.placeholder = pickerText("provider");
    providerSearch.setAttribute("aria-label", pickerText("provider"));
  }
  if (modelSearch) {
    modelSearch.value = "";
    modelSearch.placeholder = pickerText("model");
    modelSearch.setAttribute("aria-label", pickerText("model"));
  }
  renderProviderOptions();
  renderPurposeCards();
  renderBindingTable();
  syncModelModeUI();
  syncThinkingLevelUI();
  syncModelSelection();
  if (!modelCenterWired) wireModelCenter();
}
function renderPurposeCards() {
  const host = $("purposeCards"); if (!host) return;
  const active = $("setPurpose")?.value || "cortex";
  host.innerHTML = MODEL_ROLES.map(([id]) => {
    const current = splitBinding(modelBindings[id]);
    const configured = current.provider && current.model;
    return `<button type="button" class="purpose-card ${active === id ? "active" : ""}" data-purpose="${id}"><span class="purpose-symbol">${id === "cortex" ? "✦" : id === "undercurrent" ? "◌" : id === "savants" ? "◇" : "▱"}</span><span><b>${esc(roleLabel(id))}</b><small>${esc(roleHint(id))}</small></span><em class="purpose-state ${configured ? "configured" : "missing"}">${configured ? esc(t("role_active")) : esc(t("role_not_configured"))}</em></button>`;
  }).join("");
}
function renderBindingTable() {
  const host = $("bindingTable"); if (!host) return;
  host.innerHTML = MODEL_ROLES.map(([id]) => {
    const current = splitBinding(modelBindings[id]);
    const configured = current.provider && current.model;
    return `<div class="binding-row ${$("setPurpose")?.value === id ? "selected" : ""}" data-purpose="${id}"><span class="binding-role"><b>${esc(roleLabel(id))}</b><small>${esc(roleHint(id))}</small></span><span class="binding-model">${configured ? `<span class="provider-mark">${esc(providerLabel(current.provider))}</span><strong>${esc(current.model)}</strong>` : `<span class="muted">${esc(t("role_not_configured"))}</span>`}</span><button class="ghost-btn binding-edit" data-purpose="${id}" type="button">${esc(t("edit"))}</button></div>`;
  }).join("");
}
function syncModelSelection() {
  const purpose = $("setPurpose")?.value || "cortex";
  const current = splitBinding(modelBindings[purpose]);
  $("currentModelLabel").textContent = current.model ? `${providerLabel(current.provider)} · ${current.model}` : t("role_not_configured");
  $("currentModelMeta").textContent = current.model ? `${roleLabel(purpose)} · ${roleHint(purpose)}` : roleHint(purpose);
  if (current.provider) {
    const providerSearch = $("providerSearch");
    if (providerSearch) providerSearch.value = "";
    renderProviderOptions("", current.provider);
  }
  renderPurposeCards(); renderBindingTable();
  loadProviderModels($("setProvider").value, current.model);
}
async function loadProviderModels(provider, preferred = "") {
  const model = $("setModel"); const note = $("modelNote"); const bind = $("bindModelBtn"); const search = $("modelSearch");
  if (!model) return;
  if (!provider) { modelCatalog = []; setModelPickerMessage(pickerText("noProvider")); return; }
  model.disabled = true; bind.disabled = true; model.innerHTML = `<option>${esc(t("provider_loading"))}</option>`;
  if (search) search.disabled = true;
  note.innerHTML = `<span class="preview-icon">...</span><span>${esc(t("provider_loading"))}</span>`;
  const res = await fetch(`/api/models?provider=${encodeURIComponent(provider)}`).catch(() => null);
  const data = res ? await res.json().catch(() => ({})) : {};
  if (!res || !res.ok || data.error) {
    modelCatalog = [];
    setModelPickerMessage(t("provider_failed"));
    return;
  }
  modelCatalog = data.models || [];
  renderModelOptions(search?.value || "", preferred);
}
function updateModelPreview() {
  const model = $("setModel"); const note = $("modelNote"); const selected = model?.selectedOptions?.[0];
  if (!selected || !model.value) return;
  const meta = [selected.dataset.context ? `${selected.dataset.context} ${t("model_context")}` : "", selected.dataset.tier ? `${t("model_tier")}: ${selected.dataset.tier}` : ""].filter(Boolean).join(" · ");
  note.innerHTML = `<span class="preview-icon success">✓</span><span>${esc(t("model_selected"))}${meta ? ` <small>${esc(meta)}</small>` : ""}</span>`;
}
function setActiveSettingsNavigation(id) {
  document.querySelectorAll("#view-settings [data-settings-jump]").forEach((button) => {
    const active = button.dataset.settingsJump === id;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "location");
    else button.removeAttribute("aria-current");
  });
}
function syncSettingsNavigation() {
  const scrollView = $("view-settings");
  const sections = [...document.querySelectorAll("#view-settings .settings-main > [id]")];
  if (!scrollView || !sections.length) return;
  const trigger = scrollView.getBoundingClientRect().top + Math.min(scrollView.clientHeight * 0.3, 180);
  let activeSection = sections[0];
  for (const section of sections) {
    if (section.getBoundingClientRect().top <= trigger) activeSection = section;
    else break;
  }
  if (scrollView.scrollTop + scrollView.clientHeight >= scrollView.scrollHeight - 2) {
    activeSection = sections.at(-1);
  }
  setActiveSettingsNavigation(activeSection.id);
}
function wireSettingsNavigation() {
  if (settingsNavigationWired) return;
  const scrollView = $("view-settings");
  if (!scrollView) return;
  let animationFrame = 0;
  const scheduleSync = () => {
    if (animationFrame) return;
    animationFrame = requestAnimationFrame(() => {
      animationFrame = 0;
      syncSettingsNavigation();
    });
  };
  document.querySelectorAll("#view-settings [data-settings-jump]").forEach((button) => {
    button.addEventListener("click", () => {
      const section = document.getElementById(button.dataset.settingsJump);
      if (!section) return;
      setActiveSettingsNavigation(section.id);
      section.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
  scrollView.addEventListener("scroll", scheduleSync, { passive: true });
  window.addEventListener("resize", scheduleSync);
  settingsNavigationWired = true;
  scheduleSync();
}
function wireModelCenter() {
  modelCenterWired = true;
  const modelToggle = document.getElementById("modelSwitchingToggle");
  const modelToggleTrack = modelToggle?.nextElementSibling;
  modelToggleTrack?.addEventListener("click", (event) => {
    event.preventDefault();
    modelToggle.click();
  });
  modelToggle?.addEventListener("change", async (e) => {
    const requested = e.target.checked;
    try {
      await applyModelMode(requested);
    } catch (error) {
      e.target.checked = !requested;
      syncModelModeUI();
      console.error("Auto Switch update failed", error);
    }
  });
  $("setPurpose").addEventListener("change", syncModelSelection);
  $("providerSearch").addEventListener("input", (event) => {
    const provider = $("setProvider"); const previous = provider.value;
    const next = renderProviderOptions(event.target.value, previous);
    if (!next) { modelCatalog = []; setModelPickerMessage(pickerText("noProvider")); return; }
    if (next !== previous) {
      const modelSearch = $("modelSearch");
      if (modelSearch) modelSearch.value = "";
      loadProviderModels(next);
    }
  });
  $("modelSearch").addEventListener("input", (event) => renderModelOptions(event.target.value));
  $("setProvider").addEventListener("change", () => {
    const modelSearch = $("modelSearch");
    if (modelSearch) modelSearch.value = "";
    loadProviderModels($("setProvider").value);
  });
  $("setModel").addEventListener("change", updateModelPreview);
  $("modelThinkingLevel").addEventListener("change", (event) => { applyThinkingLevel(event.target.value); });
  $("refreshModelsBtn").addEventListener("click", () => renderModelCenter());
  $("bindModelBtn").addEventListener("click", async () => {
    const button = $("bindModelBtn"); const purpose = $("setPurpose").value; const provider = $("setProvider").value; const model_id = $("setModel").value;
    button.disabled = true; setStatus($("modelSaveStatus"), t("switching"));
    try {
      const res = await fetch("/api/bind", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ purpose, provider, model_id }) });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || t("switch_failed"));
      modelBindings = data.bindings?.purposes || modelBindings; setStatus($("modelSaveStatus"), t("switched"), "ok"); syncModelSelection();
    } catch (err) { setStatus($("modelSaveStatus"), `${t("switch_failed")} — ${err.message}`, "err"); button.disabled = false; }
  });
  wireSettingsNavigation();
  document.addEventListener("click", (e) => {
    const target = e.target.closest("[data-purpose]"); if (!target) return;
    const id = target.dataset.purpose; if (!id || !$("setPurpose")) return;
    $("setPurpose").value = id; syncModelSelection();
  });
}

async function loadYaml() {
  try {
    const res = await fetch("/api/config");
    const data = await res.json();
    state.configYaml = data.yaml || "";
    state.configRev = typeof data.rev === "number" ? data.rev : null;
    $("configYaml").value = state.configYaml;
  } catch { /* ignore */ }
}

/* secrets */
function renderSecrets(sec) {
  const fields = sec.fields || [];
  const providerHost = $("secretProviders");
  const messagingHost = $("secretMessaging");
  providerHost.innerHTML = "";
  messagingHost.innerHTML = "";

  const primaryProviderIds = new Set([
    "openai", "anthropic", "google-ai-studio", "nvidia-nim",
    "mistral", "deepseek", "groq", "openrouter", "perplexity",
    "cohere", "azure-openai", "amazon-bedrock",
  ]);
  const providerFields = fields.filter((field) => field.provider);
  const primaryFields = providerFields.filter((field) =>
    primaryProviderIds.has(field.provider)
  );
  const minorFields = providerFields.filter((field) =>
    !primaryProviderIds.has(field.provider)
  );
  const messagingKeys = new Set([
    "telegram:api_key", "whatsapp:access_token", "whatsapp:phone_number_id",
    "discord:api_key", "wechat:api_key", "wechat:access_token", "wechat:aes_key_b64", "wechat:app_id",
  ]);

  const createRow = (field) => {
    const row = document.createElement("div");
    row.className = "secret-row";
    const badge = field.stored
      ? '<span class="stored-badge">' + t("stored") + "</span>"
      : '<span class="stored-badge missing">' + t("missing") + "</span>";
    const placeholder = field.stored ? "******** (leave blank to keep)" : t("set_value");
    const deleteButton = field.secret && field.stored
      ? '<button class="ghost-btn" data-action="delete">' + t("delete") + "</button>"
      : "";
    row.innerHTML = [
      '<span class="s-label">' + esc(field.label) + "</span>",
      '<input type="' + (field.secret ? "password" : "text") +
        '" placeholder="' + esc(placeholder) + '" data-secret="' + esc(field.key) + '">',
      '<button class="ghost-btn" data-action="save">' + t("save") + "</button>",
      deleteButton,
      badge,
    ].join("");
    return row;
  };

  const wireSecretActions = (host) => {
    host.querySelectorAll("[data-action]").forEach((button) => {
      button.addEventListener("click", async () => {
        const row = button.closest(".secret-row");
        const key = row.querySelector("input").dataset.secret;
        if (button.dataset.action === "delete") {
          await fetch("/api/secrets/" + encodeURIComponent(key), { method: "DELETE" });
          loadSettings(true);
          return;
        }
        const value = row.querySelector("input").value.trim();
        if (!value) return;
        const response = await fetch("/api/secrets", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ key, value }),
        });
        const data = await response.json().catch(() => ({}));
        if (data.ok) loadSettings(true);
      });
    });
  };

  primaryFields.forEach((field) => providerHost.appendChild(createRow(field)));
  if (minorFields.length) {
    const accordion = document.createElement("details");
    accordion.className = "minor-provider-accordion";
    const summary = document.createElement("summary");
    const summaryTitle = document.createElement("span");
    summaryTitle.textContent = t("show_more_providers");
    const summaryCount = document.createElement("small");
    summaryCount.textContent = minorFields.length + " " + t("additional_providers");
    summary.append(summaryTitle, summaryCount);
    const content = document.createElement("div");
    content.className = "minor-provider-content";
    minorFields.forEach((field) => content.appendChild(createRow(field)));
    const resetButton = document.createElement("button");
    resetButton.type = "button";
    resetButton.className = "ghost-btn provider-list-reset";
    resetButton.textContent = t("return_to_compact");
    resetButton.hidden = true;
    resetButton.addEventListener("click", () => {
      accordion.open = false;
      resetButton.hidden = true;
      accordion.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    accordion.addEventListener("toggle", () => {
      resetButton.hidden = !accordion.open;
    });
    accordion.append(summary, content, resetButton);
    providerHost.appendChild(accordion);
  }
  wireSecretActions(providerHost);

  fields
    .filter((field) => !field.provider && messagingKeys.has(field.key))
    .forEach((field) => messagingHost.appendChild(createRow(field)));
  wireSecretActions(messagingHost);

  const backend = sec.backend || "?";
  const note = document.createElement("div");
  note.className = "note-row";
  note.textContent = t("secret_backend") + " " + backend;
  providerHost.appendChild(note);
}

/* behavior form */
// The settings screens keep local edits until their save button is pressed.
// A background refresh (state.sync) must never wipe unsaved edits, so each
// form tracks a dirty flag: while dirty, re-renders are skipped and an
// "unsaved changes" hint is shown instead of silently reverting controls.
let behaviorDirty = false;

function setBehaviorDirty() {
  behaviorDirty = true;
}
function setBehaviorClean() {
  behaviorDirty = false;
}

function renderBehavior() {
  if (behaviorDirty) return;
  const d = cfgData || {};
  $("cfgMetronomeMin").value = getPath(d, "metronome.interval_min_seconds") ?? 2.0;
  $("cfgMetronomeMax").value = getPath(d, "metronome.interval_max_seconds") ?? 60.0;
  $("cfgAckTimeout").value = getPath(d, "gateway.ack.timeout_seconds") ?? 3.5;
  $("cfgRetries").value = getPath(d, "core.parse_retries_cortex") ?? 10;
  $("cfgThinkingLevel").value = getPath(d, "core.thinking_level") ?? "medium";
  $("cfgQuietStart").value = getPath(d, "threshold.quiet_hours.start") ?? "22:00";
  $("cfgQuietEnd").value = getPath(d, "threshold.quiet_hours.end") ?? "08:00";
  $("cfgMaxLetters").value = getPath(d, "threshold.max_daily_letters") ?? 6;
  $("cfgSocialDebt").value = getPath(d, "threshold.social_debt_limit") ?? 3;
  $("cfgNimUrl").value = getPath(d, "providers.nim.base_url") ?? "";
  $("cfgTelegramChats").value = getPath(d, "telegram.allowed_chats") ?? "";

  const toggles = $("ackToggles");
  toggles.innerHTML = "";
  const enabled = getPath(d, "gateway.ack.enabled") || {};
  ["web", "cui", "cli", "telegram", "discord", "whatsapp", "wechat"].forEach((ch) => {
    const label = document.createElement("label");
    label.className = "toggle";
    label.innerHTML = `<input type="checkbox" data-ack="${ch}" ${enabled[ch] === false ? "" : "checked"}> ${ch}`;
    toggles.appendChild(label);
  });

  const behaviorSection = document.getElementById("behavior");
  if (behaviorSection && !behaviorSection.dataset.dirtyWired) {
    behaviorSection.dataset.dirtyWired = "1";
    behaviorSection.addEventListener("input", setBehaviorDirty);
    behaviorSection.addEventListener("change", setBehaviorDirty);
  }

  // Wire the save actions once; renderBehavior runs on every background
  // refresh and duplicate listeners would post the same patch repeatedly.
  if (!$("saveBehavior").dataset.wired) {
    $("saveBehavior").dataset.wired = "1";
    $("saveBehavior").addEventListener("click", async () => {
      // Send ONLY the fields this form manages.  Posting the whole config
      // snapshot would silently revert permissions or model changes that
      // happened elsewhere (CUI, another tab) after this page was loaded.
      const patch = {};
      setPath(patch, "metronome.interval_min_seconds", num($("cfgMetronomeMin").value, 2.0));
      setPath(patch, "metronome.interval_max_seconds", num($("cfgMetronomeMax").value, 60.0));
      setPath(patch, "gateway.ack.timeout_seconds", num($("cfgAckTimeout").value, 3.5));
      setPath(patch, "core.parse_retries_cortex", Math.max(0, Number.parseInt($("cfgRetries").value, 10) || 0));
      setPath(patch, "core.thinking_level", $("cfgThinkingLevel").value || "medium");
      setPath(patch, "threshold.quiet_hours.start", $("cfgQuietStart").value.trim() || "22:00");
      setPath(patch, "threshold.quiet_hours.end", $("cfgQuietEnd").value.trim() || "08:00");
      setPath(patch, "threshold.max_daily_letters", num($("cfgMaxLetters").value, 6));
      setPath(patch, "threshold.social_debt_limit", num($("cfgSocialDebt").value, 3));
      setPath(patch, "providers.nim.base_url", $("cfgNimUrl").value.trim());
      const enabledNew = {};
      document.querySelectorAll("[data-ack]").forEach((cb) => { enabledNew[cb.dataset.ack] = cb.checked; });
      setPath(patch, "gateway.ack.enabled", enabledNew);
      setPath(patch, "telegram.allowed_chats", $("cfgTelegramChats").value.trim());
      const ok = await saveConfig({ data: patch }, $("behaviorSaveStatus"));
      if (ok) setBehaviorClean();
    });

    $("saveTelegramChats").addEventListener("click", async () => {
      const patch = {};
      setPath(patch, "telegram.allowed_chats", $("cfgTelegramChats").value.trim());
      await saveConfig({ data: patch }, $("tgSaveStatus"));
    });
  }
}
function num(v, fallback) {
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : fallback;
}

function renderGovernance() {
  const d = cfgData || {};
  const gov = getPath(d, "governance") || {};
  const box = $("governanceBox");
  box.innerHTML = "";
  ["allow_auto_model_switching", "allow_auto_tuning"].forEach((key) => {
    const item = document.createElement("span");
    item.className = "gov-item";
    item.innerHTML = `<span class="lock">&#128274;</span> ${t(`governance_${key}`)}: <b>${gov[key] === true ? t("enabled") : t("locked_off")}</b>`;
    box.appendChild(item);
  });
}

// --- Permissions ------------------------------------------------------------
// The permission center is rebuilt around one rule: the server snapshot is the
// only source of truth. Load renders it, edits stay local until "apply", and a
// successful apply re-renders from the response so the UI can never drift from
// what the executor is actually enforcing.

async function loadPermissions() {
  if (!cfgData || permissionsLoaded) return;
  try {
    const res = await fetch("/api/permissions");
    if (!res.ok) { markSessionInvalid(); return; }
    const data = await res.json();
    if (!data || data.error || !Array.isArray((data.tools || {}).catalog)) return;
    permissionsLoaded = true;
    renderPermissions(data);
  } catch { /* server may still be starting; retry on next visit */ }
}

let lastPermData = null;
let permDirty = false;

function setPermDirty() {
  if (permDirty) return;
  permDirty = true;
  updatePermDirtyBadge();
}

function setPermClean() {
  permDirty = false;
  updatePermDirtyBadge();
}

function updatePermDirtyBadge() {
  const badge = $("permDirtyBadge");
  if (badge) badge.hidden = !permDirty;
}

function selectedPermissionMode() {
  return $("permModes").querySelector(".perm-mode-btn.active")?.dataset.mode
    || (lastPermData && lastPermData.mode) || "policy";
}

function collectSandboxOverrides() {
  return {
    network_deny: $("permNetDeny").checked,
    allow_destructive: $("permAllowDestructive").checked,
    allow_chaining: $("permAllowChaining").checked,
    allow_workspace_escape: $("permAllowWorkspaceEscape").checked,
    timeout_seconds: num($("permTimeout").value, 30),
  };
}

function renderPermissions(data, { force = false } = {}) {
  if (!data) return;
  lastPermData = data;
  // While the operator has unsaved edits, background refreshes must not
  // flip toggles back: the visible state stays local until "apply".
  if (permDirty && !force) return;
  const mode = data.mode || "policy";
  $("permModes").querySelectorAll(".perm-mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === mode);
    btn.setAttribute("aria-pressed", btn.dataset.mode === mode ? "true" : "false");
  });
  const desc = data.description || {};
  $("permModeDesc").textContent = t(`perm_desc_${mode}`) || desc[mode] || "";

  const sb = data.sandbox_overrides || {};
  $("permNetDeny").checked = sb.network_deny !== false;
  $("permAllowDestructive").checked = !!sb.allow_destructive;
  $("permAllowChaining").checked = !!sb.allow_chaining;
  $("permAllowWorkspaceEscape").checked = !!sb.allow_workspace_escape;
  $("permTimeout").value = sb.timeout_seconds ?? 30;

  renderToolToggles((data.tools || {}).catalog || [], (data.tools || {}).enabled || []);
  setPermClean();
}

function renderToolToggles(catalog, enabled) {
  const grid = $("permToolsGrid");
  if (!grid) return;
  const enabledSet = new Set(enabled || []);
  grid.textContent = "";
  let lastGroup = null;
  let granted = 0;
  catalog.forEach((tool) => {
    const type = tool.type || "";
    const group = tool.group || "";
    if (group !== lastGroup) {
      lastGroup = group;
      const head = document.createElement("div");
      head.className = "perm-tool-group-head";
      head.textContent = t(`tools_group_${group}`) || group;
      grid.appendChild(head);
    }
    const isOn = enabledSet.has(type);
    if (isOn) granted++;
    const field = document.createElement("div");
    field.className = "perm-field perm-tool-field";
    const label = document.createElement("label");
    label.className = "perm-toggle-label";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.tool = type;
    input.checked = isOn;
    const title = document.createElement("span");
    title.className = "perm-tool-title";
    title.textContent = ((TOOL_COPY[state.lang] || TOOL_COPY.en)[type] || {}).label || tool.label || type;
    const desc = document.createElement("span");
    desc.className = "perm-tool-desc";
    desc.textContent = ((TOOL_COPY[state.lang] || TOOL_COPY.en)[type] || {}).description || tool.description || "";
    const toolState = document.createElement("span");
    toolState.className = "perm-tool-state " + (isOn ? "granted" : "denied");
    toolState.textContent = isOn ? t("tools_granted") : t("tools_denied");
    label.appendChild(input);
    label.appendChild(title);
    label.appendChild(desc);
    label.appendChild(toolState);
    field.appendChild(label);
    grid.appendChild(field);
  });
  syncToolsToolbar(catalog.length, granted);
}

function countGrantedTools() {
  const inputs = document.querySelectorAll("#permToolsGrid input[data-tool]");
  return { total: inputs.length, granted: Array.from(inputs).filter((el) => el.checked).length };
}

function syncToolsToolbar(total, granted) {
  const el = $("permToolsCount");
  if (el) el.textContent = `${t("tools_granted")}: ${granted} / ${total}`;
  const grantAllBtn = $("toolsGrantAll");
  const clearAllBtn = $("toolsClearAll");
  if (grantAllBtn) grantAllBtn.disabled = granted === total;
  if (clearAllBtn) clearAllBtn.disabled = granted === 0;
}

$("permToolsGrid").addEventListener("change", (e) => {
  const input = e.target.closest("input[data-tool]");
  if (input) {
    setPermDirty();
    const state = input.closest(".perm-tool-field")?.querySelector(".perm-tool-state");
    if (state) {
      state.className = "perm-tool-state " + (input.checked ? "granted" : "denied");
      state.textContent = input.checked ? t("tools_granted") : t("tools_denied");
    }
  }
  const { total, granted } = countGrantedTools();
  syncToolsToolbar(total, granted);
});

function setAllToolAccess(granted) {
  document.querySelectorAll("#permToolsGrid input[data-tool]").forEach((input) => {
    input.checked = granted;
    const toolState = input.closest(".perm-tool-field")?.querySelector(".perm-tool-state");
    if (toolState) {
      toolState.className = "perm-tool-state " + (granted ? "granted" : "denied");
      toolState.textContent = granted ? t("tools_granted") : t("tools_denied");
    }
  });
  setPermDirty();
  const { total, granted: grantedCount } = countGrantedTools();
  syncToolsToolbar(total, grantedCount);
}

$("toolsGrantAll")?.addEventListener("click", () => setAllToolAccess(true));
$("toolsClearAll")?.addEventListener("click", () => setAllToolAccess(false));

$("savePermissions").addEventListener("click", async () => {
  // An empty grid means the catalog never loaded; sending [] would disable
  // every tool, so omit the selection and keep the current grants instead.
  const toolInputs = document.querySelectorAll("#permToolsGrid input[data-tool]");
  const tools = toolInputs.length
    ? Array.from(toolInputs).filter((el) => el.checked).map((el) => el.dataset.tool)
    : null;
  const payload = {
    mode: selectedPermissionMode(),
    overrides: collectSandboxOverrides(),
    tools,
  };
  const post = () => fetch("/api/permissions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const matchesSavedPayload = (current) => {
    if (!current || current.error || current.mode !== payload.mode) return false;
    const currentOverrides = current.sandbox_overrides || {};
    if (!Object.entries(payload.overrides).every(([key, value]) => currentOverrides[key] === value)) return false;
    if (tools === null) return true;
    const currentTools = Array.isArray((current.tools || {}).enabled)
      ? [...current.tools.enabled].sort()
      : [];
    return JSON.stringify(currentTools) === JSON.stringify([...tools].sort());
  };
  const readBackSavedPermissions = async () => {
    // A successful server-side update can lose only its HTTP response when a
    // localhost keep-alive socket is reset.  Read back the authoritative state
    // before telling the operator that a click failed.
    try {
      const res = await fetch("/api/permissions", { cache: "no-store" });
      if (!res.ok) {
        if (res.status === 401) markSessionInvalid();
        return null;
      }
      const current = await res.json();
      return matchesSavedPayload(current) ? current : null;
    } catch {
      return null;
    }
  };
  $("savePermissions").disabled = true;
  try {
    let data = null;
    let failedResponse = null;
    let uncertainOutcome = false;
    for (let attempt = 0; attempt < 3 && !data; attempt += 1) {
      try {
        const res = await post();
        let response = null;
        try { response = await res.json(); } catch { /* non-JSON error page */ }
        if (res.ok && response && !response.error) {
          data = response;
          break;
        }
        // A malformed or truncated success response is uncertain; a non-2xx
        // response is a definitive server-side rejection and must stay visible.
        if (res.ok) uncertainOutcome = true;
        else failedResponse = { res, response };
        break;
      } catch {
        // This request is idempotent.  Retry transient socket failures, then
        // reconcile with the server in case it committed before the response
        // was interrupted.
        uncertainOutcome = true;
        if (attempt < 2) await new Promise((r) => setTimeout(r, 350 * (attempt + 1)));
      }
    }
    if (data) {
      setStatus($("permSaveStatus"), t("saved_ok"), "ok");
      renderPermissions(data.permissions || data, { force: true });
      return;
    }
    const recovered = uncertainOutcome ? await readBackSavedPermissions() : null;
    if (recovered) {
      setStatus($("permSaveStatus"), t("saved_ok"), "ok");
      renderPermissions(recovered, { force: true });
      return;
    }
    if (failedResponse) {
      const { res, response } = failedResponse;
      const detail = (response && response.error) || `HTTP ${res.status}`;
      setStatus($("permSaveStatus"), `${t("failed")} — ${detail}`, "err");
      if (res.status === 401) markSessionInvalid();
      return;
    }
    setStatus($("permSaveStatus"), `${t("failed")} — ${t("conn_banner")}`, "err");
  } finally {
    $("savePermissions").disabled = false;
  }
});

$("permModes").addEventListener("click", (e) => {
  const btn = e.target.closest(".perm-mode-btn");
  if (!btn || btn.classList.contains("active")) return;
  $("permModes").querySelectorAll(".perm-mode-btn").forEach((b) => {
    b.classList.remove("active");
    b.setAttribute("aria-pressed", "false");
  });
  btn.classList.add("active");
  btn.setAttribute("aria-pressed", "true");
  setPermDirty();
  const desc = (lastPermData || {}).description || {};
  $("permModeDesc").textContent = t(`perm_desc_${btn.dataset.mode}`) || desc[btn.dataset.mode] || "";
});

// Sandbox overrides and the timeout edit locally until "apply" is pressed.
$("permSandboxGrid").addEventListener("change", (e) => {
  if (e.target.closest("input, select")) setPermDirty();
});

// --- Work areas ---------------------------------------------------------------
// The sandbox work-area screen follows the same rule as the permission center:
// the server snapshot is the only source of truth. Every mutation (add, mode
// change, remove) opens a confirmation dialog first and is sent with
// confirm=true; the server rejects any change that arrives without it.

let workAreasLoaded = false;

function confirmWorkArea(title, body) {
  return new Promise((resolve) => {
    let dialog = $("workAreaConfirmDialog");
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.id = "workAreaConfirmDialog";
      dialog.className = "audit-confirm-dialog";
      dialog.innerHTML = '<form method="dialog"><h2 id="workAreaDialogTitle"></h2><p id="workAreaDialogBody"></p><div class="audit-dialog-actions"><button value="cancel" class="ghost-btn" id="workAreaDialogCancel"></button><button value="confirm" class="danger-btn" id="workAreaDialogConfirm"></button></div></form>';
      document.body.appendChild(dialog);
    }
    $("workAreaDialogTitle").textContent = title;
    $("workAreaDialogBody").textContent = body;
    $("workAreaDialogCancel").textContent = t("workarea_dialog_cancel");
    $("workAreaDialogConfirm").textContent = t("workarea_dialog_confirm");
    dialog.onclose = () => resolve(dialog.returnValue === "confirm");
    dialog.showModal();
  });
}

async function loadWorkAreas() {
  if (!cfgData || workAreasLoaded) return;
  try {
    const res = await fetch("/api/work-areas");
    if (!res.ok) { markSessionInvalid(); return; }
    const data = await res.json();
    if (!data || data.error || !Array.isArray(data.areas)) return;
    workAreasLoaded = true;
    renderWorkAreas(data);
  } catch { /* server may still be starting; retry on next visit */ }
}

function renderWorkAreas(data) {
  const list = $("workAreaList");
  if (!list) return;
  list.textContent = "";
  (data.areas || []).forEach((area) => {
    const row = document.createElement("div");
    row.className = "workarea-row";
    const path = document.createElement("code");
    path.className = "workarea-path";
    path.textContent = area.path;
    path.title = area.path;
    if (area.primary) {
      const badge = document.createElement("span");
      badge.className = "workarea-badge";
      badge.textContent = t("workarea_primary");
      path.appendChild(badge);
    }
    const select = document.createElement("select");
    select.className = "workarea-mode";
    select.setAttribute("aria-label", t("workareas_level"));
    [["rw", "workarea_mode_rw"], ["ro", "workarea_mode_ro"]].forEach(([value, key]) => {
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = t(key);
      select.appendChild(opt);
    });
    select.value = area.mode === "ro" ? "ro" : "rw";
    select.dataset.path = area.path;
    const initialMode = select.value;
    select.addEventListener("change", async () => {
      if (select.value === initialMode) return;
      const ok = await confirmWorkArea(
        t("workarea_confirm_mode_title"),
        `${select.dataset.path}\n${t("workarea_confirm_mode_body")}`,
      );
      if (!ok) { select.value = initialMode; return; }
      postWorkArea({ action: "mode", path: select.dataset.path, mode: select.value, confirm: true });
    });
    const del = document.createElement("button");
    del.type = "button";
    del.className = "ghost-btn workarea-remove";
    del.textContent = t("workarea_remove");
    del.dataset.path = area.path;
    del.addEventListener("click", async () => {
      const ok = await confirmWorkArea(
        t("workarea_confirm_remove_title"),
        `${del.dataset.path}\n${t("workarea_confirm_remove_body")}`,
      );
      if (ok) postWorkArea({ action: "remove", path: del.dataset.path, confirm: true });
    });
    row.appendChild(path);
    row.appendChild(select);
    row.appendChild(del);
    list.appendChild(row);
  });
}

async function postWorkArea(payload) {
  $("workAreaAdd").disabled = true;
  try {
    const res = await fetch("/api/work-areas", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => null);
    if (res.ok && data && !data.error && data.work_areas) {
      renderWorkAreas(data.work_areas);
      setStatus($("workAreaStatus"), t("saved_ok"), "ok");
      return true;
    }
    setStatus($("workAreaStatus"), `${t("failed")} — ${(data && data.error) || `HTTP ${res.status}`}`, "err");
    if (res.status === 401) markSessionInvalid();
    return false;
  } catch (err) {
    setStatus($("workAreaStatus"), `${t("failed")} — ${err}`, "err");
    return false;
  } finally {
    $("workAreaAdd").disabled = false;
  }
}

$("workAreaAdd").addEventListener("click", async () => {
  const input = $("workAreaPath");
  const path = input.value.trim();
  if (!path) {
    setStatus($("workAreaStatus"), `${t("failed")} — ${t("workarea_path_required")}`, "err");
    return;
  }
  const mode = $("workAreaMode").value;
  const ok = await confirmWorkArea(
    t("workarea_confirm_add_title"),
    `${path}\n${t(mode === "ro" ? "workarea_confirm_add_body_ro" : "workarea_confirm_add_body_rw")}`,
  );
  if (!ok) return;
  const done = await postWorkArea({ action: "add", path, mode, confirm: true });
  if (done) input.value = "";
});

function setStatus(el, text, kind) {
  if (!el) return;
  el.textContent = text;
  el.className = "save-status" + (kind === "err" ? " err" : "");
  clearTimeout(el._statusT);
  el._statusT = setTimeout(() => {
    el.textContent = "";
    el.className = "save-status";
  }, 6000);
}

async function saveConfig(payload, statusEl) {
  try {
    const res = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => null);
    if (res.status === 409 && data && data.code === "stale_config") {
      // Settings changed elsewhere while this editor was open; applying the
      // stale snapshot would revert those changes, so require a reload.
      setStatus(statusEl, `${t("failed")} — ${t("config_stale_reload")}`, "err");
      return false;
    }
    if (data && data.error) {
      setStatus(statusEl, `${t("failed")} — ${data.error}`, "err");
      return false;
    }
    if (typeof (data || {}).rev === "number") state.configRev = data.rev;
    setStatus(statusEl, t("saved_ok"), "ok");
    return true;
  } catch (err) {
    setStatus(statusEl, `${t("failed")} — ${err}`, "err");
    return false;
  }
}

$("saveYaml").addEventListener("click", async () => {
  const btn = $("saveYaml");
  btn.disabled = true;
  const payload = { yaml: $("configYaml").value };
  // A full-YAML write replaces every key, so guard it with the revision the
  // text was loaded at; a mismatch is refused instead of silently reverting
  // permissions another surface changed in the meantime.
  if (typeof state.configRev === "number") payload.base_rev = state.configRev;
  const ok = await saveConfig(payload, $("yamlSaveStatus"));
  btn.disabled = false;
  if (ok) {
    state.configYaml = $("configYaml").value;
    await loadYaml();
    $("configYaml").value = state.configYaml;
  }
});
$("reloadYaml").addEventListener("click", async () => {
  const ta = $("configYaml");
  if (ta.value !== state.configYaml && !confirm(t("yaml_confirm_discard"))) return;
  await loadYaml();
  setStatus($("yamlSaveStatus"), "");
});

/* ------------------------------------------------------- approvals */
async function pollApprovals() {
  try {
    const res = await fetch("/api/approvals");
    const data = await res.json();
    state.approvals = data.pending || [];
  } catch { state.approvals = []; }
  renderApprovals();
}
function renderApprovals() {
  const toast = $("approvalToast");
  const first = state.approvals[0];
  renderApprovalChip();
  if (!first) {
    toast.hidden = true;
    return;
  }
  toast.hidden = false;
  const params = Object.entries(first.params || {})
    .map(([k, v]) => `${k}: ${v}`)
    .join(" · ");
  $("approvalBody").innerHTML = `
    <b>${esc(first.act_type)}</b> [${esc(first.risk)}] — ${esc(first.reason)}
    ${params ? `<div class="p">${esc(params)}</div>` : ""}
    ${state.approvals.length > 1 ? `<div class="p">${t("approvals_more").replace("{n}", String(state.approvals.length - 1))}</div>` : ""}`;
}
async function decide(ok) {
  const first = state.approvals[0];
  if (!first) return;
  await fetch(`/api/approvals/${encodeURIComponent(first.proposal_id)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision: ok }),
  });
  pollApprovals();
}
$("approveBtn").addEventListener("click", () => decide(true));
$("denyBtn").addEventListener("click", () => decide(false));

/* ------------------------------------------------- status polling */
async function pollStatus() {
  try {
    const res = await fetch("/api/status");
    const st = await res.json();
    state.status = st;
    renderStatus(st);
  } catch { /* server may be starting */ }
}
let sharedServerSyncInFlight = false;
async function refreshSharedServerState() {
  if (sharedServerSyncInFlight) return;
  sharedServerSyncInFlight = true;
  try {
    const i18nRes = await fetch("/api/i18n");
    const i18n = await i18nRes.json();
    if (i18n && i18n.strings) Object.assign(I18N, i18n.strings);
    if (i18n && i18n.lang) state.lang = i18n.lang;
    applyI18n();
    try {
      const brandRes = await fetch("/api/branding");
      const brand = await brandRes.json();
      if (brand && brand.display_name && window.VIGILBrand) window.VIGILBrand.apply(brand.display_name);
    } catch { /* branding is best-effort */ }
    await Promise.all([loadSettings(true), loadTranscript(), pollStatus()]);
  } catch { /* retry on the next shared state update */ }
  finally { sharedServerSyncInFlight = false; }
}
function renderStatus(st) {
  renderPauseControl(Boolean(st.paused));
  if (st.vitals) renderVitals(st.vitals);
  $("vitalsPhase").textContent = (st.phase || {}).name || "–";
  $("vitalsCortex").textContent = st.provider && st.model ? `${st.provider}/${st.model}` : "–";
  $("vitalsTicks").textContent = st.ticks ?? "–";
  $("vitalsLoom").textContent = st.loom ?? "–";
  $("vitalsObsession").textContent = st.vitals && st.vitals.obsession_active ? t("obsession_yes") : t("obsession_no");
  if (st.sleeping) setSleep(true, st.sleep_stage);
  updateAttachAvailability();
  const stageBody = $("stageBody");
  if (stageBody) stageBody.classList.remove("is-loading");
}

/* ------------------------------------------------------------- boot */
function init() {
  loadI18n();
  applyI18n();
  buildChannelGrid();
  applyStageBg();
  connectSSE();
  pollStatus();
  setInterval(pollStatus, 2000);
  setInterval(pollApprovals, 1500);
  setInterval(tickElapsed, 1000);
  setInterval(updateMindTimers, 500);
  renderStream();
  updateMindsEmpty();
  renderApprovalChip();
}
init();

/* ------------------------------------------------------------- util */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}
/* ---------------------------------------------------- reply notifications */
const REPLY_NOTIFICATION_STORAGE_KEY = "vigil-reply-notification-settings";
const REPLY_NOTIFICATION_DEFAULTS = { enabled: true, volume: 65, sound: "notification1", customDataUrl: "" };
const REPLY_NOTIFICATION_BUILTIN_SOUNDS = new Set(["notification1", "notification2", "notification3", "notification4"]);
const REPLY_NOTIFICATION_SOUND_PATHS = Object.freeze({
  notification1: "/sounds/notification-1.mp3",
  notification2: "/sounds/notification-2.mp3",
  notification3: "/sounds/notification-3.mp3",
  notification4: "/sounds/notification-4.mp3",
});
const REPLY_NOTIFICATION_LEGACY_SOUNDS = Object.freeze({
  vigil: "notification1", signal: "notification2", chime: "notification3", bell: "notification4",
  pulse: "notification1", orbit: "notification2", weave: "notification3", halo: "notification4", spark: "notification4",
});
const REPLY_NOTIFICATION_COPY = {

  en: {
    title: "Reply notifications", subtitle: "Make a VIGIL reply noticeable even while you are working in another tab.",
    enabled: "Notify when VIGIL replies", enabled_hint: "Changes the tab icon and plays a sound after a web reply.", volume: "Sound volume", sound: "Notification sound", sound_custom: "My uploaded sound", upload: "Upload a custom sound", test: "Test sound", note: "The first notification sound is the default. Custom audio stays only in this browser.", saved: "Saved", saved_custom: "Custom sound saved", no_custom: "Upload a sound first", file_large: "Choose an audio file smaller than 2 MB", save_failed: "Could not store this audio in the browser"
  },
  ja: {
    title: "\u8fd4\u4fe1\u901a\u77e5", subtitle: "\u5225\u306e\u30bf\u30d6\u3067\u4f5c\u696d\u4e2d\u3067\u3082\u3001VIGIL\u306e\u8fd4\u4fe1\u306b\u6c17\u3065\u3051\u308b\u3088\u3046\u306b\u3057\u307e\u3059\u3002", enabled: "VIGIL\u306e\u8fd4\u4fe1\u3092\u901a\u77e5\u3059\u308b", enabled_hint: "web \u30c1\u30e3\u30f3\u30cd\u30eb\u3067\u306e\u8fd4\u4fe1\u5f8c\u306b\u3001\u30bf\u30d6\u30a2\u30a4\u30b3\u30f3\u306e\u8272\u3092\u5909\u3048\u3066\u52b9\u679c\u97f3\u3092\u9cf4\u3089\u3057\u307e\u3059\u3002", volume: "\u901a\u77e5\u97f3\u306e\u97f3\u91cf", sound: "\u901a\u77e5\u97f3", sound_custom: "\u30a2\u30c3\u30d7\u30ed\u30fc\u30c9\u3057\u305f\u97f3\u58f0", upload: "\u30ab\u30b9\u30bf\u30e0\u97f3\u58f0\u3092\u30a2\u30c3\u30d7\u30ed\u30fc\u30c9", test: "\u8a66\u8074", note: "\u30c7\u30d5\u30a9\u30eb\u30c8\u306f\u901a\u77e5\u97f3 1 \u3067\u3059\u3002\u30ab\u30b9\u30bf\u30e0\u97f3\u58f0\u306f\u3053\u306e\u30d6\u30e9\u30a6\u30b6\u5185\u3060\u3051\u306b\u4fdd\u5b58\u3055\u308c\u307e\u3059\u3002", saved: "\u4fdd\u5b58\u3057\u307e\u3057\u305f", saved_custom: "\u30ab\u30b9\u30bf\u30e0\u97f3\u58f0\u3092\u4fdd\u5b58\u3057\u307e\u3057\u305f", no_custom: "\u5148\u306b\u97f3\u58f0\u30d5\u30a1\u30a4\u30eb\u3092\u30a2\u30c3\u30d7\u30ed\u30fc\u30c9\u3057\u3066\u304f\u3060\u3055\u3044", file_large: "2 MB\u672a\u6e80\u306e\u97f3\u58f0\u30d5\u30a1\u30a4\u30eb\u3092\u9078\u629e\u3057\u3066\u304f\u3060\u3055\u3044", save_failed: "\u3053\u306e\u30d6\u30e9\u30a6\u30b6\u306b\u97f3\u58f0\u3092\u4fdd\u5b58\u3067\u304d\u307e\u305b\u3093\u3067\u3057\u305f"
  }
};
REPLY_NOTIFICATION_COPY.zh = {
  title: "返信通知", subtitle: "別のタブで作業中でも、VIGILの返信に気づけるようにします。",
  enabled: "VIGILの返信を通知する", enabled_hint: "Webチャンネルでの返信後に、タブアイコンの色を変えて効果音を鳴らします。",
  volume: "通知音の音量", sound: "通知音", sound_custom: "アップロードした音声", upload: "カスタム音声をアップロード", test: "試聴",
  note: "4種類の通知音はすべて VIGIL 用にゼロから設計した独自音声です。カスタム音声はブラウザ内だけに保存されます。",
  saved: "保存しました", saved_custom: "カスタム音声を保存しました", no_custom: "先に音声ファイルをアップロードしてください",
  file_large: "2MB未満の音声ファイルを選択してください", save_failed: "ブラウザに音声を保存できませんでした",
  nav_title: "音声通知", nav_hint: "効果音と音量",
  sound_1: "通知音1", sound_2: "通知音2", sound_3: "通知音3", sound_4: "通知音4",
};
Object.assign(REPLY_NOTIFICATION_COPY.en, { nav_title: "Sound notifications", nav_hint: "Alerts and volume", note: "Choose from four built-in effects. Custom audio stays only in this browser." });
Object.assign(REPLY_NOTIFICATION_COPY.ja, { nav_title: "\u97f3\u58f0\u901a\u77e5", nav_hint: "\u52b9\u679c\u97f3\u3068\u97f3\u91cf", note: "\u6a19\u6e96\u306e\u52b9\u679c\u97f3\u306f4\u7a2e\u985e\u304b\u3089\u9078\u3079\u307e\u3059\u3002\u30ab\u30b9\u30bf\u30e0\u97f3\u58f0\u306f\u3053\u306e\u30d6\u30e9\u30a6\u30b6\u5185\u3060\u3051\u306b\u4fdd\u5b58\u3055\u308c\u307e\u3059\u3002" });
Object.assign(REPLY_NOTIFICATION_COPY.zh, { nav_title: "声音通知", nav_hint: "提示音和音量", note: "四种提示音均为 VIGIL 原创设计。自定义音频仅保存在此浏览器中。" });

Object.assign(REPLY_NOTIFICATION_COPY.en, { sound_1: "Notification sound 1", sound_2: "Notification sound 2", sound_3: "Notification sound 3", sound_4: "Notification sound 4", note: "All four sounds are original VIGIL effects, designed from zero. Custom audio stays only in this browser." });
Object.assign(REPLY_NOTIFICATION_COPY.ja, { sound_1: "\u901a\u77e5\u97f3 1", sound_2: "\u901a\u77e5\u97f3 2", sound_3: "\u901a\u77e5\u97f3 3", sound_4: "\u901a\u77e5\u97f3 4", note: "\u6a19\u6e96\u306e4\u7a2e\u985e\u306f\u3059\u3079\u3066 VIGIL \u7528\u306b\u30bc\u30ed\u304b\u3089\u8a2d\u8a08\u3057\u305f\u72ec\u81ea\u97f3\u58f0\u3067\u3059\u3002\u30ab\u30b9\u30bf\u30e0\u97f3\u58f0\u306f\u3053\u306e\u30d6\u30e9\u30a6\u30b6\u5185\u3060\u3051\u306b\u4fdd\u5b58\u3055\u308c\u307e\u3059\u3002" });
Object.assign(REPLY_NOTIFICATION_COPY.zh, { sound_1: "通知音 1", sound_2: "通知音 2", sound_3: "通知音 3", sound_4: "通知音 4", note: "四种提示音均为 VIGIL 从零设计的原创音效。自定义音频仅保存在此浏览器中。" });

function replyNotificationCopy(key) {
  const language = (typeof state !== "undefined" && state.lang) || clientLang();
  return (REPLY_NOTIFICATION_COPY[language] || REPLY_NOTIFICATION_COPY.en)[key] || REPLY_NOTIFICATION_COPY.en[key] || key;
}
function loadReplyNotificationSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem(REPLY_NOTIFICATION_STORAGE_KEY) || "{}");
    const settings = { ...REPLY_NOTIFICATION_DEFAULTS, ...(stored && typeof stored === "object" ? stored : {}) };
    if (settings.sound !== "custom") settings.sound = REPLY_NOTIFICATION_LEGACY_SOUNDS[settings.sound] || (REPLY_NOTIFICATION_BUILTIN_SOUNDS.has(settings.sound) ? settings.sound : REPLY_NOTIFICATION_DEFAULTS.sound);
    return settings;
  } catch { return { ...REPLY_NOTIFICATION_DEFAULTS }; }
}
let replyNotificationSettings = loadReplyNotificationSettings();

let replyNotificationTimer = null;
let replyNotificationPending = false;
let replyNotificationOriginalTitle = document.title || "VIGIL";
const notifiedReplyIds = new Set();
function saveReplyNotificationSettings(statusKey = "saved") {
  try {
    localStorage.setItem(REPLY_NOTIFICATION_STORAGE_KEY, JSON.stringify(replyNotificationSettings));
    const status = $("replyNotificationStatus");
    if (status) status.textContent = replyNotificationCopy(statusKey);
    return true;
  } catch {
    const status = $("replyNotificationStatus");
    if (status) status.textContent = replyNotificationCopy("save_failed");
    return false;
  }
}
function replySoundSource() {
  if (replyNotificationSettings.sound === "custom" && replyNotificationSettings.customDataUrl) return replyNotificationSettings.customDataUrl;
  return REPLY_NOTIFICATION_SOUND_PATHS[replyNotificationSettings.sound] || REPLY_NOTIFICATION_SOUND_PATHS[REPLY_NOTIFICATION_DEFAULTS.sound];
}
function updateReplyNotificationVolumeControl(value) {
  const volume = $("replyNotifyVolume");
  if (!volume) return;
  const min = Number(volume.min || 0);
  const max = Number(volume.max || 100);
  const current = Number(value);
  const progress = max > min ? Math.max(0, Math.min(100, ((current - min) / (max - min)) * 100)) : 0;
  volume.style.setProperty("--volume-progress", String(progress) + "%");
}
function syncReplyNotificationControls() {


  const enabled = $("replyNotifyEnabled");
  const volume = $("replyNotifyVolume");
  const volumeValue = $("replyNotifyVolumeValue");
  const sound = $("replySoundSelect");
  const selectedSound = replyNotificationSettings.sound === "custom" && replyNotificationSettings.customDataUrl ? "custom" : (REPLY_NOTIFICATION_BUILTIN_SOUNDS.has(replyNotificationSettings.sound) ? replyNotificationSettings.sound : REPLY_NOTIFICATION_DEFAULTS.sound);

  if (enabled) enabled.checked = !!replyNotificationSettings.enabled;
  if (volume) { volume.value = String(replyNotificationSettings.volume); updateReplyNotificationVolumeControl(replyNotificationSettings.volume); }
  if (volumeValue) volumeValue.textContent = `${replyNotificationSettings.volume}%`;
  if (sound) sound.value = selectedSound;
}
function applyReplyNotificationI18n() {
  document.querySelectorAll("[data-reply-i18n]").forEach((element) => { element.textContent = replyNotificationCopy(element.dataset.replyI18n); });
}
function setReplyNotificationFavicon(active) {
  const icon = document.querySelector('link[rel="icon"]');
  if (icon) icon.href = active ? "/favicon-reply.svg?v=reply" : "/favicon.svg";
}
function clearReplyNotification() {
  replyNotificationPending = false;
  if (replyNotificationTimer) clearTimeout(replyNotificationTimer);
  replyNotificationTimer = null;
  setReplyNotificationFavicon(false);
  document.title = replyNotificationOriginalTitle;
}

// Keep one media element alive after a user gesture. Chromium permits this
// element to continue playing even when the VIGIL tab is in the background.
let replyNotificationAudio = null;
let replyNotificationAudioSource = "";

function getReplyNotificationAudio() {
  const source = replySoundSource();
  if (!source) return null;
  if (!replyNotificationAudio || replyNotificationAudioSource !== source) {
    if (replyNotificationAudio) {
      replyNotificationAudio.pause();
      replyNotificationAudio = null;
    }
    replyNotificationAudio = new Audio(source);
    replyNotificationAudio.preload = "auto";
    replyNotificationAudioSource = source;
  }
  replyNotificationAudio.volume = Math.max(0, Math.min(1, Number(replyNotificationSettings.volume) / 100));
  return replyNotificationAudio;
}

function playReplyNotificationSound(force = false) {
  if (!force && !replyNotificationSettings.enabled) return;
  const audio = getReplyNotificationAudio();
  if (!audio) return;
  audio.pause();
  audio.currentTime = 0;
  audio.muted = false;
  audio.play().catch(() => {});
}

function primeReplyNotificationSound(force = false) {
  if (!force && !replyNotificationSettings.enabled) return;
  const audio = getReplyNotificationAudio();
  if (!audio) return;
  const originalVolume = audio.volume;
  const originalMuted = audio.muted;
  audio.muted = true;
  const started = audio.play();
  if (started && typeof started.then === "function") {
    started.then(() => {
      audio.pause();
      audio.currentTime = 0;
      audio.muted = originalMuted;
      audio.volume = originalVolume;
    }).catch(() => {
      audio.muted = originalMuted;
      audio.volume = originalVolume;
    });
  } else {
    audio.muted = originalMuted;
  }
}
function triggerReplyNotification() {

  if (!replyNotificationSettings.enabled) return;
  replyNotificationPending = true;
  setReplyNotificationFavicon(true);
  if (!document.title.startsWith("* ")) document.title = `* ${replyNotificationOriginalTitle}`;
  playReplyNotificationSound();
  if (!document.hidden) {
    if (replyNotificationTimer) clearTimeout(replyNotificationTimer);
    replyNotificationTimer = setTimeout(clearReplyNotification, 5000);
  }
}
let replyNotificationReplaying = false;
const originalReplyNotificationHandleEvent = handleEvent;
handleEvent = function (event) {
  const isSnapshot = event && event.type === "snapshot";
  if (isSnapshot) replyNotificationReplaying = true;
  try {
    originalReplyNotificationHandleEvent(event);
  } finally {
    if (isSnapshot) replyNotificationReplaying = false;
  }
  if (replyNotificationReplaying) return;
  const isWebReply = event && event.type === "speak" && (event.channel || "") === "web" && (event.context_key || "").startsWith("web:");
  if (!isWebReply) return;
  const replyId = `${event.at || ""}|${event.context_key || ""}|${event.text || ""}`;
  if (notifiedReplyIds.has(replyId)) return;
  notifiedReplyIds.add(replyId);
  if (notifiedReplyIds.size > 200) notifiedReplyIds.clear();
  triggerReplyNotification();
};
const originalReplyNotificationApplyI18n = applyI18n;
applyI18n = function () { originalReplyNotificationApplyI18n(); applyReplyNotificationI18n(); };
$("replyNotifyEnabled").addEventListener("change", (event) => { replyNotificationSettings.enabled = event.target.checked; saveReplyNotificationSettings(); });
$("replyNotifyVolume").addEventListener("input", (event) => { replyNotificationSettings.volume = Number(event.target.value); updateReplyNotificationVolumeControl(replyNotificationSettings.volume); $("replyNotifyVolumeValue").textContent = `${replyNotificationSettings.volume}%`; saveReplyNotificationSettings(); });
$("replySoundSelect").addEventListener("change", (event) => {
  if (event.target.value === "custom" && !replyNotificationSettings.customDataUrl) { event.target.value = "vigil"; $("replyNotificationStatus").textContent = replyNotificationCopy("no_custom"); return; }
  replyNotificationSettings.sound = event.target.value;
  saveReplyNotificationSettings();
});
$("replySoundFile").addEventListener("change", (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) { $("replyNotificationStatus").textContent = replyNotificationCopy("file_large"); event.target.value = ""; return; }
  const reader = new FileReader();
  reader.onload = () => {
    const previous = replyNotificationSettings.customDataUrl;
    replyNotificationSettings.customDataUrl = String(reader.result || "");
    replyNotificationSettings.sound = "custom";
    if (!saveReplyNotificationSettings("saved_custom")) { replyNotificationSettings.customDataUrl = previous; replyNotificationSettings.sound = "vigil"; syncReplyNotificationControls(); return; }
    syncReplyNotificationControls();
  };
  reader.readAsDataURL(file);
});
$("replySoundTest").addEventListener("click", () => {
  playReplyNotificationSound(true);
});

$("composer").addEventListener("submit", primeReplyNotificationSound);

// Browsers only allow audio playback after a user gesture. Prime the shared
// media element on the first interaction anywhere in the page, so a reply that
// arrives later can actually sound even when the operator did not send a chat
// message from this tab.
let replyNotificationInteractionPrimed = false;
function primeReplyNotificationOnInteraction() {
  if (replyNotificationInteractionPrimed) return;
  if (!replyNotificationSettings.enabled) return;
  replyNotificationInteractionPrimed = true;
  primeReplyNotificationSound();
}
["pointerdown", "keydown", "touchstart"].forEach((type) =>
  document.addEventListener(type, primeReplyNotificationOnInteraction, { passive: true })
);
document.addEventListener("visibilitychange", () => { if (!document.hidden && replyNotificationPending) clearReplyNotification(); });
window.addEventListener("focus", () => { if (replyNotificationPending) clearReplyNotification(); });
applyReplyNotificationI18n();
syncReplyNotificationControls();

/* Operator pause control -------------------------------------------------- */
async function togglePause() {
  const button = $("pauseBtn");
  if (!button) return;
  const desired = !(state.status || {}).paused;
  button.disabled = true;
  try {
    const res = await fetch("/api/pause", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paused: desired }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "pause request failed");
    state.status = { ...(state.status || {}), ...data };
    renderPauseControl(Boolean(data.paused));
  } catch (err) {
    console.error("pause request failed", err);
  } finally {
    button.disabled = false;
  }
}

function renderPauseControl(paused) {
  const button = $("pauseBtn");
  if (!button) return;
  const action = ({ en: paused ? "Resume" : "Pause", ja: paused ? "再開" : "一時停止", zh: paused ? "继续" : "暂停" })[state.lang] || (paused ? "Resume" : "Pause");
  button.title = action + " VIGIL (" + shortcutSequenceLabel(shortcutSettings.pause) + ")";
  button.setAttribute("aria-label", action + " VIGIL");
  const label = button.querySelector(".sr-only");
  if (label) label.textContent = action + " VIGIL";
  const icon = button.querySelector("#pauseBtnIcon");
  if (icon) icon.setAttribute("d", paused ? "M8 5v14l11-7z" : "M7 5h3v14H7zM14 5h3v14h-3z");
  button.setAttribute("aria-pressed", String(paused));
  button.classList.toggle("is-paused", paused);
}

const pauseButton = $("pauseBtn");
if (pauseButton) pauseButton.addEventListener("click", togglePause);


/* Keyboard shortcuts ------------------------------------------------------ */
const SHORTCUT_STORAGE_KEY = "vigil-keyboard-shortcuts-v2";
const SHORTCUT_DEFAULTS = Object.freeze({
  theater: { key: "b", ctrl: true, alt: true },
  chat: { key: "c", ctrl: true, alt: true },
  vitals: { key: "v", ctrl: true, alt: true },
  activity: { key: "a", ctrl: true, alt: true },
  settings: { key: "s", ctrl: true, alt: true },
  composer: { key: "f", ctrl: true, alt: true },
  summary: { key: "q", ctrl: true, alt: true },
  pause: { key: "p", ctrl: true, alt: true },
});
const SHORTCUT_ACTIONS = ["theater", "chat", "vitals", "activity", "settings", "composer", "summary", "pause"];
const SHORTCUT_RESERVED_KEYS = new Set([
  "ctrl+a", "ctrl+b", "ctrl+c", "ctrl+d", "ctrl+f", "ctrl+g", "ctrl+h", "ctrl+i", "ctrl+j", "ctrl+k", "ctrl+l", "ctrl+n", "ctrl+o", "ctrl+p", "ctrl+r", "ctrl+s", "ctrl+t", "ctrl+u", "ctrl+v", "ctrl+w", "ctrl+x", "ctrl+y", "ctrl+z",
  "meta+a", "meta+c", "meta+f", "meta+g", "meta+h", "meta+l", "meta+n", "meta+o", "meta+p", "meta+q", "meta+r", "meta+s", "meta+t", "meta+v", "meta+w", "meta+x", "meta+z",
]);
const SHORTCUT_LOCALE = {
  en: {
    nav_shortcuts: "Keyboard shortcuts", nav_shortcuts_hint: "Modifier combinations", eyebrow: "06 / KEYBOARD", title: "Keyboard shortcuts",
    subtitle: "Use familiar modifier-key combinations for VIGIL actions while avoiding reserved system and browser shortcuts.",
    safe_note_title: "System-aware shortcuts.", safe_note: "Use Control, Command, Option, Alt, Shift, or Super with a letter or number. Reserved system and browser combinations are rejected, and shortcuts do not run while typing in a field.",
    change: "Change", listening: "Listening...", record_prompt: "Press a modifier and a letter or number.", saved: "Shortcut saved.", duplicate: "That combination is already assigned to {action}.", invalid: "Use at least one modifier plus a letter or number.", reserved: "That combination is reserved by the system or browser.", reset: "Restore defaults", reset_done: "Default shortcuts restored.",
    action_theater: "Open Theater", hint_theater: "Switch to the live view", action_chat: "Open Chat", hint_chat: "Switch to the conversation", action_vitals: "Open Vitals", hint_vitals: "Inspect the current state", action_activity: "Open Activity", hint_activity: "Review recent events", action_settings: "Open Settings", hint_settings: "Jump to configuration", action_composer: "Focus composer", hint_composer: "Open Chat and start typing", action_summary: "Toggle session summary", hint_summary: "Open or close the quick panel", action_pause: "Pause or resume VIGIL", hint_pause: "Toggle the operator pause control",
  },
  ja: {
    nav_shortcuts: "\u30ad\u30fc\u30dc\u30fc\u30c9\u30b7\u30e7\u30fc\u30c8\u30ab\u30c3\u30c8", nav_shortcuts_hint: "\u4fee\u98fe\u30ad\u30fc\u306e\u7d44\u307f\u5408\u308f\u305b", eyebrow: "06 / \u30ad\u30fc\u30dc\u30fc\u30c9", title: "\u30ad\u30fc\u30dc\u30fc\u30c9\u30b7\u30e7\u30fc\u30c8\u30ab\u30c3\u30c8",
    subtitle: "システムやブラウザの予約操作を避けながら、わかりやすい修飾キー組み合わせで VIGIL を操作できます。",
    safe_note_title: "OSとブラウザを意識した設計です。", safe_note: "Control、Command、Option、Alt、Shift、Super と英字または数字を組み合わせて使います。OSやブラウザの予約キーは登録できず、入力欄操作中は発動しません。",
    change: "変更", listening: "入力待ち...", record_prompt: "修飾キーと英字または数字を同時に押してください。", saved: "ショートカットを保存しました。", duplicate: "その組み合わせは既に「{action}」に割り当てられています。", invalid: "修飾キーを1つ以上と、英字または数字を組み合わせてください。", reserved: "その組み合わせは OS またはブラウザに予約されています。", reset: "初期設定に戻す", reset_done: "初期ショートカットに戻しました。",
    action_theater: "シアターを開く", hint_theater: "ライブビューに切り替える", action_chat: "チャットを開く", hint_chat: "会話画面に切り替える", action_vitals: "状態を開く", hint_vitals: "現在の状態を確認する", action_activity: "アクティビティを開く", hint_activity: "最近のイベントを確認する", action_settings: "設定を開く", hint_settings: "設定画面へ移動する", action_composer: "入力欄にフォーカス", hint_composer: "チャットを開いて入力を始める", action_summary: "セッション概要を切替", hint_summary: "クイックパネルを開閉する", action_pause: "VIGIL を一時停止・再開", hint_pause: "オペレーター停止を切り替える",
  },
};
SHORTCUT_LOCALE.zh = {
  nav_shortcuts: "键盘快捷键", nav_shortcuts_hint: "修饰键组合", eyebrow: "06 / 键盘", title: "键盘快捷键",
  subtitle: "使用熟悉的修饰键组合操作 VIGIL，同时避开系统和浏览器保留快捷键。",
  safe_note_title: "兼顾系统与浏览器。", safe_note: "将 Control、Command、Option、Alt、Shift 或 Super 与字母或数字组合使用。系统或浏览器保留的组合无法保存，输入时也不会触发。",
  change: "更改", listening: "正在监听...", record_prompt: "请同时按下一个修饰键和字母或数字。", saved: "快捷键已保存。",
  duplicate: "该组合已分配给“{action}”。", invalid: "至少需要一个修饰键加字母或数字。", reserved: "该组合已被系统或浏览器保留。",
  reset: "恢复默认设置", reset_done: "已恢复默认快捷键。",
  action_theater: "打开剧场", hint_theater: "切换到实时视图", action_chat: "打开对话", hint_chat: "切换到对话",
  action_vitals: "打开状态", hint_vitals: "查看当前状态", action_activity: "打开活动", hint_activity: "查看近期事件",
  action_settings: "打开设置", hint_settings: "前往配置", action_composer: "聚焦输入框", hint_composer: "打开对话并开始输入",
  action_summary: "切换会话摘要", hint_summary: "打开或关闭快速面板", action_pause: "暂停或恢复 VIGIL",
  hint_pause: "切换操作员暂停控制", section_notifications: "05 / 通知",
};
let shortcutCapture = null;
function shortcutLocale(key) {
  const language = state.lang || "en";
  return (SHORTCUT_LOCALE[language] || SHORTCUT_LOCALE.en)[key] || SHORTCUT_LOCALE.en[key] || key;
}
function isMacPlatform() { return /mac/i.test(navigator.platform || ""); }
function modifierLabel(modifier) {
  const mac = isMacPlatform();
  return { ctrl: mac ? "Control" : "Ctrl", alt: mac ? "Option" : "Alt", shift: "Shift", meta: mac ? "Command" : "Super" }[modifier];
}
function normalizeShortcutKey(key) {
  const value = String(key || "").trim().toLowerCase();
  return /^[a-z0-9]$/.test(value) ? value : "";
}
function normalizeShortcut(value, fallback) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return { ...fallback };
  const key = normalizeShortcutKey(value.key);
  const normalized = { key, ctrl: Boolean(value.ctrl), alt: Boolean(value.alt), shift: Boolean(value.shift), meta: Boolean(value.meta) };
  return key && (normalized.ctrl || normalized.alt || normalized.shift || normalized.meta) ? normalized : { ...fallback };
}
function loadShortcutSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem(SHORTCUT_STORAGE_KEY) || "{}");
    return Object.fromEntries(Object.entries(SHORTCUT_DEFAULTS).map(([id, value]) => [id, normalizeShortcut(stored[id], value)]));
  } catch { return Object.fromEntries(Object.entries(SHORTCUT_DEFAULTS).map(([id, value]) => [id, { ...value }])); }
}
let shortcutSettings = loadShortcutSettings();
function saveShortcutSettings() {
  try { localStorage.setItem(SHORTCUT_STORAGE_KEY, JSON.stringify(shortcutSettings)); return true; }
  catch { return false; }
}
function shortcutParts(shortcut) {
  return ["ctrl", "alt", "shift", "meta"].filter((modifier) => shortcut[modifier]).concat(shortcut.key);
}
function shortcutSignature(shortcut) { return shortcutParts(shortcut).join("+"); }
function shortcutSequenceLabel(shortcut) { return shortcutParts(shortcut).map((part) => part === shortcut.key ? part.toUpperCase() : modifierLabel(part)).join(" + "); }
function shortcutActionLabel(id) { return shortcutLocale(`action_${id}`); }
function isReservedShortcut(shortcut) {
  const signature = shortcutSignature(shortcut);
  if (SHORTCUT_RESERVED_KEYS.has(signature)) return true;
  return shortcut.meta && !shortcut.alt && !shortcut.shift;
}
function setShortcutStatus(text, isError = false) {
  const status = $("shortcutStatus");
  if (!status) return;
  status.textContent = text;
  status.classList.toggle("err", isError);
}
function captureShortcut(event) {
  const key = normalizeShortcutKey(event.key);
  return { key, ctrl: event.ctrlKey, alt: event.altKey, shift: event.shiftKey, meta: event.metaKey };
}
function renderShortcutKeys(shortcut) {
  return shortcutParts(shortcut).map(function (part) {
    const label = part === shortcut.key ? part.toUpperCase() : modifierLabel(part);
    return "<kbd>" + label + "</kbd>";
  }).join('<span class="shortcut-separator" aria-hidden="true">+</span>');
}
function renderShortcutSettings() {
  const list = $("shortcutList");
  if (!list) return;
  list.innerHTML = SHORTCUT_ACTIONS.map((id) => {
    const shortcut = shortcutSettings[id];
    const recording = shortcutCapture === id;
    return `<div class="shortcut-row" role="listitem"><div><b>${shortcutLocale(`action_${id}`)}</b><small>${shortcutLocale(`hint_${id}`)}</small></div><span class="shortcut-keys">${renderShortcutKeys(shortcut)}</span><button class="ghost-btn shortcut-record${recording ? " is-recording" : ""}" type="button" data-shortcut-record="${id}">${recording ? shortcutLocale("listening") : shortcutLocale("change")}</button></div>`;
  }).join("");
  list.querySelectorAll("[data-shortcut-record]").forEach((button) => button.addEventListener("click", () => beginShortcutCapture(button.dataset.shortcutRecord)));
  const pause = $("pauseBtn");
  if (pause) renderPauseControl(pause.getAttribute("aria-pressed") === "true");
}
function applyShortcutLocale() {
  document.querySelectorAll("[data-shortcut-i18n]").forEach((node) => { node.textContent = shortcutLocale(node.dataset.shortcutI18n); });
  renderShortcutSettings();
}
function beginShortcutCapture(id) {
  shortcutCapture = id;
  setShortcutStatus(shortcutLocale("record_prompt"));
  renderShortcutSettings();
}
function stopShortcutCapture() { shortcutCapture = null; renderShortcutSettings(); }
function setShortcut(id, shortcut) {
  if (isReservedShortcut(shortcut)) { setShortcutStatus(shortcutLocale("reserved"), true); return false; }
  const duplicate = SHORTCUT_ACTIONS.find((action) => action !== id && shortcutSignature(shortcutSettings[action]) === shortcutSignature(shortcut));
  if (duplicate) { setShortcutStatus(shortcutLocale("duplicate").replace("{action}", shortcutActionLabel(duplicate)), true); return false; }
  shortcutSettings = { ...shortcutSettings, [id]: shortcut };
  if (!saveShortcutSettings()) { setShortcutStatus("Could not save this browser setting.", true); return false; }
  setShortcutStatus(shortcutLocale("saved"));
  return true;
}
function isShortcutEditableTarget(target) {
  return target instanceof Element && Boolean(target.closest("input, textarea, select, [contenteditable='true']"));
}
function runShortcutAction(id) {
  if (id === "theater") switchView("theater");
  else if (id === "chat") switchView("chat");
  else if (id === "vitals") switchView("vitals");
  else if (id === "activity") switchView("activity");
  else if (id === "settings") switchView("settings");
  else if (id === "composer") { switchView("chat"); window.requestAnimationFrame(() => composerInput.focus()); }
  else if (id === "summary") { switchView("chat"); toggleQuickPanel(); }
  else if (id === "pause") togglePause();
}
function isBrowserTextShortcut(event) {
  const key = normalizeShortcutKey(event.key);
  const primaryModifier = isMacPlatform() ? event.metaKey : event.ctrlKey;
  return primaryModifier && !event.altKey && ["a", "c", "v", "x", "y", "z"].includes(key);
}

function handleShortcutKeydown(event) {
  if (event.isComposing) return;
  if (shortcutCapture) {
    if (event.key === "Escape") { event.preventDefault(); stopShortcutCapture(); setShortcutStatus(""); return; }
    const shortcut = captureShortcut(event);
    if (!shortcut.key || !(shortcut.ctrl || shortcut.alt || shortcut.shift || shortcut.meta)) { event.preventDefault(); setShortcutStatus(shortcutLocale("invalid"), true); return; }
    event.preventDefault();
    const saved = setShortcut(shortcutCapture, shortcut);
    if (saved) stopShortcutCapture();
    renderShortcutSettings();
    return;
  }
  if (isBrowserTextShortcut(event) || isShortcutEditableTarget(event.target) || (!event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey)) return;
  const shortcut = captureShortcut(event);
  if (!shortcut.key) return;
  const action = SHORTCUT_ACTIONS.find((id) => shortcutSignature(shortcutSettings[id]) === shortcutSignature(shortcut));
  if (!action) return;
  event.preventDefault();
  runShortcutAction(action);
}
$("resetShortcuts").addEventListener("click", () => {
  shortcutSettings = Object.fromEntries(Object.entries(SHORTCUT_DEFAULTS).map(([id, value]) => [id, { ...value }]));
  saveShortcutSettings();
  stopShortcutCapture();
  setShortcutStatus(shortcutLocale("reset_done"));
});
document.addEventListener("keydown", handleShortcutKeydown);
const shortcutApplyI18nBase = applyI18n;
applyI18n = function () { shortcutApplyI18nBase(); applyShortcutLocale(); };
applyShortcutLocale();

// Permission tool copy follows the same three-language selector as the rest of the dashboard.
const TOOL_COPY = {
  en: {
    shell: { label: "shell commands", description: "execute shell commands in the workspace" },
    git: { label: "version control", description: "run git operations (status, log, add, commit, ...)" },
    kill: { label: "cancel background work", description: "terminate a running background deed" },
    read: { label: "read files", description: "read files inside the workspace" },
    edit: { label: "edit files", description: "create and modify files inside the workspace" },
    coding_edit: { label: "apply code changes", description: "apply reviewed code changes inside a coding engagement" },
    coding_test: { label: "run declared tests", description: "run verification commands declared in the coding manifest" },
    speak: { label: "send messages", description: "reply through the active channel" },
    draft_letter: { label: "send letters", description: "compose and send a Threshold letter" },
    remember: { label: "remember experiences", description: "persist a fact or experience to memory" },
    schedule: { label: "schedule tasks", description: "register a delayed task (vow)" },
    spawn_savant: { label: "spawn savants", description: "dispatch a specialist savant agent" },
    delegate_specialist: { label: "delegate to specialist", description: "run a bounded VIGIL product specialist task" },
    spawn_deed: { label: "spawn background work", description: "start a background execution task" },
    sleep: { label: "sleep now", description: "start VIGIL's sleep/consolidation cycle" },
    withhold_reply: { label: "stay silent", description: "deliberately not answer an inbound message" },
  },
  zh: {
    shell: { label: "Shell \u547d\u4ee4", description: "\u5728\u5de5\u4f5c\u533a\u6267\u884c Shell \u547d\u4ee4" },
    git: { label: "\u7248\u672c\u63a7\u5236", description: "\u8fd0\u884c Git \u64cd\u4f5c\uff08status\u3001log\u3001add\u3001commit \u7b49\uff09" },
    kill: { label: "\u53d6\u6d88\u540e\u53f0\u5de5\u4f5c", description: "\u7ec8\u6b62\u6b63\u5728\u8fd0\u884c\u7684\u540e\u53f0\u4efb\u52a1" },
    read: { label: "\u8bfb\u53d6\u6587\u4ef6", description: "\u8bfb\u53d6\u5de5\u4f5c\u533a\u4e2d\u7684\u6587\u4ef6" },
    edit: { label: "\u7f16\u8f91\u6587\u4ef6", description: "\u5728\u5de5\u4f5c\u533a\u521b\u5efa\u548c\u4fee\u6539\u6587\u4ef6" },
    coding_edit: { label: "\u5e94\u7528\u4ee3\u7801\u66f4\u6539", description: "\u5728\u7f16\u7801\u4efb\u52a1\u4e2d\u5e94\u7528\u5df2\u5ba1\u6838\u7684\u4ee3\u7801\u66f4\u6539" },
    coding_test: { label: "\u8fd0\u884c\u58f0\u660e\u7684\u6d4b\u8bd5", description: "\u8fd0\u884c\u7f16\u7801\u6e05\u5355\u58f0\u660e\u7684\u9a8c\u8bc1\u547d\u4ee4" },
    speak: { label: "\u53d1\u9001\u6d88\u606f", description: "\u901a\u8fc7\u5f53\u524d\u9891\u9053\u56de\u590d" },
    draft_letter: { label: "\u53d1\u9001\u4fe1\u4ef6", description: "\u64b0\u5199\u5e76\u53d1\u9001 Threshold \u4fe1\u4ef6" },
    remember: { label: "\u8bb0\u5fc6\u7ecf\u9a8c", description: "\u5c06\u4e8b\u5b9e\u6216\u7ecf\u9a8c\u4fdd\u5b58\u5230\u8bb0\u5fc6\u4e2d" },
    schedule: { label: "\u5b89\u6392\u4efb\u52a1", description: "\u6ce8\u518c\u5ef6\u8fdf\u4efb\u52a1\uff08vow\uff09" },
    spawn_savant: { label: "\u542f\u52a8\u4e13\u5bb6\u4ee3\u7406", description: "\u6d3e\u9063\u4e13\u4e1a savant \u4ee3\u7406" },
    delegate_specialist: { label: "\u59d4\u6d3e\u7ed9\u4e13\u5bb6", description: "\u8fd0\u884c\u6709\u754c\u7684 VIGIL \u4ea7\u54c1\u4e13\u5bb6\u4efb\u52a1" },
    spawn_deed: { label: "\u542f\u52a8\u540e\u53f0\u5de5\u4f5c", description: "\u542f\u52a8\u540e\u53f0\u6267\u884c\u4efb\u52a1" },
    sleep: { label: "\u7acb\u5373\u4f11\u7720", description: "\u5f00\u59cb VIGIL \u7684\u7761\u7720/\u6574\u5408\u5468\u671f" },
    withhold_reply: { label: "\u4fdd\u6301\u6c89\u9ed8", description: "\u6709\u610f\u4e0d\u56de\u590d\u6765\u4fe1\u6d88\u606f" },
  },
  ja: {
    shell: { label: "\u30b7\u30a7\u30eb\u30b3\u30de\u30f3\u30c9", description: "\u30ef\u30fc\u30af\u30b9\u30da\u30fc\u30b9\u5185\u3067\u30b7\u30a7\u30eb\u30b3\u30de\u30f3\u30c9\u3092\u5b9f\u884c" },
    git: { label: "\u30d0\u30fc\u30b8\u30e7\u30f3\u7ba1\u7406", description: "Git \u64cd\u4f5c\uff08status\u3001log\u3001add\u3001commit \u306a\u3069\uff09\u3092\u5b9f\u884c" },
    kill: { label: "\u30d0\u30c3\u30af\u30b0\u30e9\u30a6\u30f3\u30c9\u4f5c\u696d\u3092\u30ad\u30e3\u30f3\u30bb\u30eb", description: "\u5b9f\u884c\u4e2d\u306e\u30d0\u30c3\u30af\u30b0\u30e9\u30a6\u30f3\u30c9\u30bf\u30b9\u30af\u3092\u7d42\u4e86" },
    read: { label: "\u30d5\u30a1\u30a4\u30eb\u3092\u8aad\u3080", description: "\u30ef\u30fc\u30af\u30b9\u30da\u30fc\u30b9\u5185\u306e\u30d5\u30a1\u30a4\u30eb\u3092\u8aad\u3080" },
    edit: { label: "\u30d5\u30a1\u30a4\u30eb\u3092\u7de8\u96c6", description: "\u30ef\u30fc\u30af\u30b9\u30da\u30fc\u30b9\u5185\u3067\u30d5\u30a1\u30a4\u30eb\u3092\u4f5c\u6210\u30fb\u5909\u66f4" },
    coding_edit: { label: "\u30b3\u30fc\u30c9\u5909\u66f4\u3092\u9069\u7528", description: "\u30b3\u30fc\u30c7\u30a3\u30f3\u30b0\u30bf\u30b9\u30af\u5185\u3067\u30ec\u30d3\u30e5\u30fc\u6e08\u307f\u306e\u30b3\u30fc\u30c9\u5909\u66f4\u3092\u9069\u7528" },
    coding_test: { label: "\u5ba3\u8a00\u3055\u308c\u305f\u30c6\u30b9\u30c8\u3092\u5b9f\u884c", description: "\u30b3\u30fc\u30c7\u30a3\u30f3\u30b0\u30de\u30cb\u30d5\u30a7\u30b9\u30c8\u3067\u5ba3\u8a00\u3055\u308c\u305f\u691c\u8a3c\u30b3\u30de\u30f3\u30c9\u3092\u5b9f\u884c" },
    speak: { label: "\u30e1\u30c3\u30bb\u30fc\u30b8\u3092\u9001\u308b", description: "\u73fe\u5728\u306e\u30c1\u30e3\u30f3\u30cd\u30eb\u3092\u901a\u3058\u3066\u8fd4\u4fe1" },
    draft_letter: { label: "\u30ec\u30bf\u30fc\u3092\u9001\u308b", description: "Threshold \u30ec\u30bf\u30fc\u3092\u4f5c\u6210\u3057\u3066\u9001\u4fe1" },
    remember: { label: "\u7d4c\u9a13\u3092\u8a18\u61b6", description: "\u4e8b\u5b9f\u3084\u7d4c\u9a13\u3092\u30e1\u30e2\u30ea\u30fc\u306b\u4fdd\u5b58" },
    schedule: { label: "\u30bf\u30b9\u30af\u3092\u4e88\u7d04", description: "\u9045\u5ef6\u30bf\u30b9\u30af\uff08vow\uff09\u3092\u767b\u9332" },
    spawn_savant: { label: "\u5c02\u9580\u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u3092\u8d77\u52d5", description: "\u5c02\u9580\u306e savant \u30a8\u30fc\u30b8\u30a7\u30f3\u30c8\u3092\u6d3e\u9063" },
    delegate_specialist: { label: "\u5c02\u9580\u5bb6\u306b\u59d4\u8a72", description: "\u5883\u754c\u4ed8\u3051\u3055\u308c\u305f VIGIL \u88fd\u54c1\u5c02\u9580\u30bf\u30b9\u30af\u3092\u5b9f\u884c" },
    spawn_deed: { label: "\u30d0\u30c3\u30af\u30b0\u30e9\u30a6\u30f3\u30c9\u4f5c\u696d\u3092\u8d77\u52d5", description: "\u30d0\u30c3\u30af\u30b0\u30e9\u30a6\u30f3\u30c9\u5b9f\u884c\u30bf\u30b9\u30af\u3092\u958b\u59cb" },
    sleep: { label: "\u4eca\u3059\u304f\u7760\u7720", description: "VIGIL \u306e\u7760\u7720/\u6574\u7406\u30b5\u30a4\u30af\u30eb\u3092\u958b\u59cb" },
    withhold_reply: { label: "\u8fd4\u4fe1\u3057\u306a\u3044", description: "\u53d7\u4fe1\u30e1\u30c3\u30bb\u30fc\u30b8\u306b\u610f\u56f3\u7684\u306b\u8fd4\u4fe1\u3057\u306a\u3044" },
  },
};
function syncModelModeUI(){
const a=modelSwitchingEnabled,q=(id)=>document.getElementById(id);
q("modelSwitchingToggle").checked=a;
q("modelRoleRegion").hidden=q("modelBindingsRegion").hidden=!a;
const modeTitle=q("modelModeTitle"); const modeDescription=q("modelModeDescription");
modeTitle.textContent=a?localeCopy("auto_switch"):localeCopy("single_model");
modeDescription.textContent=a?localeCopy("auto_model_description"):localeCopy("single_model_description");
modeTitle.dataset.dynamicRendered="true"; modeDescription.dataset.dynamicRendered="true";
if(!a)q("setPurpose").value="cortex";
}
async function applyModelMode(enabled){
const r=await fetch("/api/model-mode",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({enabled})});
const d=await r.json();
if(!r.ok||d.error)throw new Error(d.error||"mode update failed");
modelSwitchingEnabled=Boolean(d.model_switching_enabled);
modelBindings=d.purposes||modelBindings;
syncModelModeUI();syncModelSelection();
}
