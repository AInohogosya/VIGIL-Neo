(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const tx = (id) => ($(id)?.textContent || "").trim();
  const ja = () => document.documentElement.lang.startsWith("ja");
  const cp = (j, e) => ja() ? j : e;
  const el = (tag, cls, html = "") => { const n = document.createElement(tag); n.className = cls; n.innerHTML = html; return n; };

  function labels() {
    const values = {
      openCui: cp("CUIを開く", "Open CUI"),
      themeToggle: cp("表示テーマを切り替える", "Switch display theme"),
      accentBtn: cp("アクセントカラーを選ぶ", "Choose accent color"),
      pauseBtn: cp("VIGILを一時停止または再開", "Pause or resume VIGIL"),
      activityClear: cp("アクティビティを消去（確認が必要）", "Clear activity (confirmation required)")
    };
    Object.entries(values).forEach(([id, label]) => { const n = $(id); if (n) { n.title = label; n.setAttribute("aria-label", label); } });
  }

  function opsSummary() {
    const theater = $("view-theater");
    const body = theater?.querySelector(".theater-body");
    if (!body) return;
    let box = $("auditOpsSummary");
    if (!box) {
      box = el("section", "audit-ops-summary");
      box.id = "auditOpsSummary";
      box.setAttribute("aria-label", cp("運用状況の要約", "Operational status summary"));
      box.innerHTML = `<div class="audit-ops-status" id="auditOpsStatus"><p>${cp("現在の状態", "Current state")}</p><strong id="auditOpsPhase">—</strong><span id="auditOpsIntent"></span></div><div class="audit-ops-stat"><p>${cp("実行中の役割", "Active roles")}</p><strong id="auditOpsMinds">0</strong></div><div class="audit-ops-stat"><p>${cp("シグナル", "Signal")}</p><strong id="auditOpsSignal">—</strong></div><div class="audit-ops-stat"><p>${cp("最新のイベント", "Latest event")}</p><strong id="auditOpsEvent">—</strong></div>`;
      theater.insertBefore(box, body);
    }
    const phase = tx("stagePhase") || tx("stageContextPhase") || cp("待機中", "Waiting");
    $("auditOpsPhase").textContent = phase;
    $("auditOpsIntent").textContent = tx("stageIntent") || cp("ループの状態を待っています", "Waiting for loop status");
    $("auditOpsMinds").textContent = tx("activeMindsCount") || tx("stageContextMinds") || "0";
    $("auditOpsSignal").textContent = tx("stageContextSignalText") || cp("不明", "Unknown");
    $("auditOpsEvent").textContent = (document.querySelector("#streamList .stream-line .msg")?.textContent || cp("イベントはまだありません", "No events yet")).trim().slice(0, 42);
    $("auditOpsStatus").dataset.level = !$("stageErr")?.hidden ? "danger" : /idle|待機/i.test(phase) ? "attention" : "ok";
  }

  function theater() {
    [[".stage-context-kicker", cp("ライブ状態", "LIVE STATUS")], [".stage-context-caption", cp("現在のループ", "CURRENT LOOP")]].forEach(([q, v]) => { const n = document.querySelector(q); if (n) n.textContent = v; });
    document.querySelectorAll(".context-stat span").forEach((n) => { if (/MINDS|実行/.test(n.textContent)) n.textContent = cp("実行中の役割", "ACTIVE ROLES"); if (/SIGNAL|シグナル/.test(n.textContent)) n.textContent = cp("シグナル", "SIGNAL"); });
    const filters = $("streamFilters");
    if (filters) filters.setAttribute("aria-disabled", document.querySelector("#streamList .stream-line") ? "false" : "true");
  }

  function chat() {
    const head = document.querySelector(".chat-head");
    if (head && !$("auditChatContext")) {
      const context = el("div", "audit-chat-context", `<span class="audit-context-chip">${cp("チャンネル: Web", "Channel: Web")}</span><span class="audit-context-chip">${cp("権限: 確認モード", "Permissions: review mode")}</span><span class="audit-context-chip" id="auditChatModel">${cp("モデル: 読み込み中", "Model: loading")}</span>`);
      context.id = "auditChatContext";
      head.append(context);
    }
    const model = tx("vitalsCortex");
    const chip = $("auditChatModel");
    if (chip && model && model !== "–") chip.textContent = `${cp("モデル", "Model")}: ${model.split("/").at(-1)}`;
    document.querySelectorAll(".msg.user").forEach((node) => {
      if (node.textContent.trim().length <= 420 || node.dataset.auditMessage) return;
      node.dataset.auditMessage = "true";
      node.classList.add("audit-long");
      const button = el("button", "ghost-btn audit-expand-message", cp("依頼全文を表示", "Show full request"));
      button.type = "button";
      button.onclick = () => { const closed = node.classList.toggle("audit-long"); button.textContent = closed ? cp("依頼全文を表示", "Show full request") : cp("依頼を折りたたむ", "Collapse request"); };
      node.insertAdjacentElement("afterend", button);
    });
  }

  function vitals() {
    const core = $("vitalsCortex");
    if (core && core.textContent.includes("/") && !core.dataset.auditFull) { core.dataset.auditFull = core.textContent.trim(); core.title = core.dataset.auditFull; core.textContent = core.dataset.auditFull.split("/").at(-1).replace(/-instruct$/i, ""); }
    const interval = $("bigIntervalV");
    const host = interval?.closest(".bigbar");
    if (host && ["", "–", "-"].includes(interval.textContent.trim()) && !host.querySelector(".audit-data-note")) host.append(el("p", "audit-data-note", cp("ティック間隔はまだ取得されていません。ループ開始後に更新されます。", "Tick interval is not available yet. It updates after the loop starts.")));
  }

  function activity() {
    const empty = $("activityEmpty");
    const layout = document.querySelector(".activity-layout");
    if (!empty || !layout) return;
    layout.classList.toggle("audit-empty", !empty.hidden);
    if (!empty.hidden && !empty.querySelector(".audit-empty-actions")) {
      const actions = el("div", "audit-empty-actions", `<button class="primary-btn" type="button">${cp("最初のメッセージを送る", "Send the first message")}</button><button class="ghost-btn" type="button">${cp("記録されるイベントを見る", "What is recorded?")}</button>`);
      const [start, learn] = actions.querySelectorAll("button");
      start.onclick = () => $("tab-chat")?.click();
      learn.onclick = () => alert(cp("メッセージ、モデル処理、システムサイクル、実行アクションがここに時系列で記録されます。", "Messages, model work, system cycles, and actions are recorded here in time order."));
      empty.append(actions);
    }
  }

  function settings() {
    const layout = document.querySelector(".settings-layout");
    if (layout && !$("auditSettingsModebar")) {
      const bar = el("nav", "audit-settings-modebar", `<p>${cp("初回は「セットアップ」だけで開始できます。高リスク設定は管理用に分けています。", "Start with setup. High-risk settings are kept in administration.")}</p><button type="button" class="active" data-target="model-center">${cp("セットアップ", "Setup")}</button><button type="button" data-target="behavior">${cp("日常の調整", "Daily tuning")}</button><button type="button" data-target="permissions">${cp("安全と管理", "Safety & admin")}</button>`);
      bar.id = "auditSettingsModebar";
      layout.before(bar);
      $("advanced")?.setAttribute("data-audit-level", "advanced");
      $("permissions")?.setAttribute("data-audit-level", "advanced");
      bar.onclick = (event) => { const btn = event.target.closest("button[data-target]"); if (!btn) return; bar.querySelectorAll("button").forEach((n) => n.classList.toggle("active", n === btn)); $(btn.dataset.target)?.scrollIntoView({ behavior: "smooth", block: "start" }); };
    }
    if (ja()) {
      const eyebrow = document.querySelector(".settings-hero .eyebrow");
      if (eyebrow) eyebrow.textContent = `${window.VIGILBrand?.name || "VIGIL"} / 設定センター`;
      const card = document.querySelector(".shortcut-card");
      if (card && !$("auditShortcutHint")) { const hint = el("p", "audit-data-note", "macOSでは Command キーの組み合わせと競合することがあります。各ショートカットは変更できます。"); hint.id = "auditShortcutHint"; card.prepend(hint); }
    }
  }

  function safety() {
    const section = $("permissions");
    const card = section?.querySelector(".permission-card");
    if (!card) return;
    let brief = $("auditSafetyBrief");
    if (!brief) { brief = el("aside", "audit-safety-brief"); brief.id = "auditSafetyBrief"; card.before(brief); }
    const risks = [
      [$("permAllowDestructive")?.checked, cp("破壊的コマンド", "Destructive commands"), cp("ファイルや環境を変更する可能性があります。", "May alter files or the environment.")],
      [$("permAllowWorkspaceEscape")?.checked, cp("ワークスペース外へのアクセス", "Workspace escape"), cp("対象範囲が現在のプロジェクトを超えます。", "Expands scope beyond the project.")],
      [$("permAllowChaining")?.checked, cp("コマンド連結", "Command chaining"), cp("一回の承認で複数操作が連続する可能性があります。", "Can run multiple operations per approval.")],
      [document.querySelector("#permModes .active")?.dataset.mode === "god", cp("完全制御", "Full control"), cp("個別の承認を省略します。", "Bypasses per-action review.")]
    ].filter(([on]) => on);
    brief.innerHTML = `<h3>${risks.length ? cp(`${risks.length}件の高リスク設定が有効です`, `${risks.length} high-risk setting(s) enabled`) : cp("安全な確認モードです", "Review mode is active")}</h3><p>${risks.length ? cp("適用前に影響範囲を確認してください。変更は次の操作から反映されます。", "Review the scope before applying. Changes affect subsequent actions.") : cp("実行前の確認を優先します。", "Per-action review is prioritized.")}</p>${risks.length ? `<div class="audit-risk-list">${risks.map(([, name, detail]) => `<div class="audit-risk-item"><span>!</span><div><b>${name}</b><span>${detail}</span></div></div>`).join("")}</div>` : ""}`;
  }

  function dialog() {
    let d = $("auditConfirmDialog");
    if (!d) { d = el("dialog", "audit-confirm-dialog", `<form method="dialog"><h2 id="auditDialogTitle"></h2><p id="auditDialogBody"></p><div class="audit-dialog-actions"><button value="cancel" class="ghost-btn">${cp("キャンセル", "Cancel")}</button><button value="confirm" class="danger-btn">${cp("続行", "Continue")}</button></div></form>`); d.id = "auditConfirmDialog"; document.body.append(d); }
    return d;
  }

  function confirm(button, title, body) {
    if (!button || button.dataset.auditConfirm) return;
    button.dataset.auditConfirm = "true";
    button.addEventListener("click", (event) => {
      if (button.dataset.auditPass) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const d = dialog();
      $("auditDialogTitle").textContent = title;
      $("auditDialogBody").textContent = body;
      d.showModal();
      d.addEventListener("close", () => { if (d.returnValue === "confirm") { button.dataset.auditPass = "true"; button.click(); setTimeout(() => delete button.dataset.auditPass, 0); } }, { once: true });
    }, true);
  }

  function confirmations() {
    confirm($("activityClear"), cp("アクティビティを消去しますか？", "Clear activity history?"), cp("現在のセッションの表示イベントを消去します。この操作は元に戻せない場合があります。", "This removes visible session events and may not be reversible."));
    confirm($("savePermissions"), cp("高リスク設定を適用しますか？", "Apply permission settings?"), cp("権限の変更は次のVIGIL操作から即時に有効になります。許可範囲と影響を再確認してください。", "Permission changes apply to subsequent actions. Review scope and impact first."));
    document.querySelectorAll("#secretProviders button, #secretMessaging button").forEach((button) => { if (/delete|削除/i.test(button.textContent)) confirm(button, cp("保存済みシークレットを削除しますか？", "Delete saved secret?"), cp("この接続の認証情報を削除します。接続が利用できなくなる可能性があります。", "This deletes the saved credential and may disable the connection.")); });
  }

  function refresh() { labels(); theater(); chat(); vitals(); activity(); settings(); safety(); confirmations(); }
  document.addEventListener("DOMContentLoaded", refresh, { once: true });
  setTimeout(refresh, 0);
  setInterval(refresh, 1500);
  new MutationObserver(refresh).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
})();
