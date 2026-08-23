(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const tx = (id) => ($(id)?.textContent || "").trim();
  const language = () => (document.documentElement.getAttribute("lang") || "en").split("-")[0];
  const cp = (...values) => ({ en: values[1], zh: values[2], ja: values[0] })[language()] || values[1];
  const el = (tag, cls, html = "") => { const n = document.createElement(tag); n.className = cls; n.innerHTML = html; return n; };

  function labels() {
    const values = {
      openCui: cp("CUIを開く", "Open CUI", "打开 CUI"),
      themeToggle: cp("表示テーマを切り替える", "Switch display theme", "切换显示主题"),
      accentBtn: cp("アクセントカラーを選ぶ", "Choose accent color", "选择主题颜色"),
      pauseBtn: cp("VIGILを一時停止または再開", "Pause or resume VIGIL", "暂停或恢复 VIGIL"),
      activityClear: cp("アクティビティを消去（確認が必要）", "Clear activity (confirmation required)", "清除活动（需要确认）")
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
      box.setAttribute("aria-label", cp("運用状況の要約", "Operational status summary", "运营状态摘要"));
      box.innerHTML = `<div class="audit-ops-status" id="auditOpsStatus"><p>${cp("現在の状態", "Current state", "当前状态")}</p><strong id="auditOpsPhase">—</strong><span id="auditOpsIntent"></span></div><div class="audit-ops-stat"><p>${cp("実行中の役割", "Active roles", "活跃角色")}</p><strong id="auditOpsMinds">0</strong></div><div class="audit-ops-stat"><p>${cp("シグナル", "Signal", "信号")}</p><strong id="auditOpsSignal">—</strong></div><div class="audit-ops-stat"><p>${cp("最新のイベント", "Latest event", "最新事件")}</p><strong id="auditOpsEvent">—</strong></div>`;
      theater.insertBefore(box, body);
    }
    const phase = tx("stagePhase") || tx("stageContextPhase") || cp("待機中", "Waiting", "等待中");
    $("auditOpsPhase").textContent = phase;
    $("auditOpsIntent").textContent = tx("stageIntent") || cp("ループの状態を待っています", "Waiting for loop status", "正在等待循环状态");
    $("auditOpsMinds").textContent = tx("activeMindsCount") || tx("stageContextMinds") || "0";
    $("auditOpsSignal").textContent = tx("stageContextSignalText") || cp("不明", "Unknown", "未知");
    $("auditOpsEvent").textContent = (document.querySelector("#streamList .stream-line .msg")?.textContent || cp("イベントはまだありません", "No events yet", "暂无事件")).trim().slice(0, 42);
    $("auditOpsStatus").dataset.level = !$("stageErr")?.hidden ? "danger" : /idle|待機|等待/i.test(phase) ? "attention" : "ok";
  }

  function theater() {
    [[".stage-context-kicker", cp("ライブ状態", "LIVE STATUS", "实时状态")], [".stage-context-caption", cp("現在のループ", "CURRENT LOOP", "当前循环")]].forEach(([q, v]) => { const n = document.querySelector(q); if (n) n.textContent = v; });
    document.querySelectorAll(".context-stat span").forEach((n) => { if (/MINDS|実行|角色/.test(n.textContent)) n.textContent = cp("実行中の役割", "ACTIVE ROLES", "活跃角色"); if (/SIGNAL|シグナル|信号/.test(n.textContent)) n.textContent = cp("シグナル", "SIGNAL", "信号"); });
    const filters = $("streamFilters");
    if (filters) filters.setAttribute("aria-disabled", document.querySelector("#streamList .stream-line") ? "false" : "true");
  }

  function chat() {
    const head = document.querySelector(".chat-head");
    if (head && !$("auditChatContext")) {
      const context = el("div", "audit-chat-context", `<span class="audit-context-chip">${cp("チャンネル: Web", "Channel: Web", "频道：Web")}</span><span class="audit-context-chip">${cp("権限: 確認モード", "Permissions: review mode", "权限：确认模式")}</span><span class="audit-context-chip" id="auditChatModel">${cp("モデル: 読み込み中", "Model: loading", "模型：加载中")}</span>`);
      context.id = "auditChatContext";
      head.append(context);
    }
    const model = tx("vitalsCortex");
    const chip = $("auditChatModel");
    if (chip && model && model !== "–") chip.textContent = `${cp("モデル", "Model", "模型")}: ${model.split("/").at(-1)}`;
    document.querySelectorAll(".msg.user").forEach((node) => {
      if (node.textContent.trim().length <= 420 || node.dataset.auditMessage) return;
      node.dataset.auditMessage = "true";
      node.classList.add("audit-long");
      const button = el("button", "ghost-btn audit-expand-message", cp("依頼全文を表示", "Show full request", "显示完整请求"));
      button.type = "button";
      button.onclick = () => { const closed = node.classList.toggle("audit-long"); button.textContent = closed ? cp("依頼全文を表示", "Show full request", "显示完整请求") : cp("依頼を折りたたむ", "Collapse request", "收起请求"); };
      node.insertAdjacentElement("afterend", button);
    });
  }

  function vitals() {
    const core = $("vitalsCortex");
    if (core && core.textContent.includes("/") && !core.dataset.auditFull) { core.dataset.auditFull = core.textContent.trim(); core.title = core.dataset.auditFull; core.textContent = core.dataset.auditFull.split("/").at(-1).replace(/-instruct$/i, ""); }
    const interval = $("bigIntervalV");
    const host = interval?.closest(".bigbar");
    if (host && ["", "–", "-"].includes(interval.textContent.trim()) && !host.querySelector(".audit-data-note")) host.append(el("p", "audit-data-note", cp("ティック間隔はまだ取得されていません。ループ開始後に更新されます。", "Tick interval is not available yet. It updates after the loop starts.", "尚未获取节拍间隔。循环开始后会更新。")));
  }

  function activity() {
    const empty = $("activityEmpty");
    const layout = document.querySelector(".activity-layout");
    if (!empty || !layout) return;
    layout.classList.toggle("audit-empty", !empty.hidden);
    if (!empty.hidden && !empty.querySelector(".audit-empty-actions")) {
      const actions = el("div", "audit-empty-actions", `<button class="primary-btn" type="button">${cp("最初のメッセージを送る", "Send the first message", "发送第一条消息")}</button><button class="ghost-btn" type="button">${cp("記録されるイベントを見る", "What is recorded?", "记录哪些内容？")}</button>`);
      const [start, learn] = actions.querySelectorAll("button");
      start.onclick = () => $("tab-chat")?.click();
      learn.onclick = () => alert(cp("メッセージ、モデル処理、システムサイクル、実行アクションがここに時系列で記録されます。", "Messages, model work, system cycles, and actions are recorded here in time order.", "消息、模型处理、系统周期和执行操作会按时间顺序记录在这里。"));
      empty.append(actions);
    }
  }

  function settings() {
    const layout = document.querySelector(".settings-layout");
    if (!layout) return;
    if (ja()) {
      const eyebrow = document.querySelector(".settings-hero .eyebrow");
      if (eyebrow) eyebrow.textContent = `${window.VIGILBrand?.name || "VIGIL"} / 設定センター`;
      if (language() !== "en") {
        const card = document.querySelector(".shortcut-card");
        if (card && !$("auditShortcutHint")) { const hint = el("p", "audit-data-note", language() === "zh" ? "在 macOS 上可能与 Command 组合键冲突。每个快捷键都可以更改。" : "macOSでは Command キーの組み合わせと競合することがあります。各ショートカットは変更できます。"); hint.id = "auditShortcutHint"; card.prepend(hint); }
      }
    }
  }

  function safety() {
    const section = $("permissions");
    const card = section?.querySelector(".permission-card");
    if (!card) return;
    let brief = $("auditSafetyBrief");
    if (!brief) { brief = el("aside", "audit-safety-brief"); brief.id = "auditSafetyBrief"; card.before(brief); }
    const risks = [
      [$("permAllowDestructive")?.checked, cp("破壊的コマンド", "Destructive commands", "破坏性命令"), cp("ファイルや環境を変更する可能性があります。", "May alter files or the environment.", "可能修改文件或环境。")],
      [$("permAllowWorkspaceEscape")?.checked, cp("ワークスペース外へのアクセス", "Workspace escape", "访问工作区外"), cp("対象範囲が現在のプロジェクトを超えます。", "Expands scope beyond the project.", "范围会超出当前项目。")],
      [$("permAllowChaining")?.checked, cp("コマンド連結", "Command chaining", "命令连接"), cp("一回の承認で複数操作が連続する可能性があります。", "Can run multiple operations per approval.", "一次确认可能连续执行多个操作。")],
      [document.querySelector("#permModes .active")?.dataset.mode === "god", cp("完全制御", "Full control", "完全控制"), cp("個別の承認を省略します。", "Bypasses per-action review.", "跳过逐项确认。")]
    ].filter(([on]) => on);
    brief.innerHTML = `<h3>${risks.length ? cp(`${risks.length}件の高リスク設定が有効です`, `${risks.length} high-risk setting(s) enabled`, `${risks.length} 项高风险设置已启用`) : cp("安全な確認モードです", "Review mode is active", "当前为安全的确认模式")}</h3><p>${risks.length ? cp("適用前に影響範囲を確認してください。変更は次の操作から反映されます。", "Review the scope before applying. Changes affect subsequent actions.", "应用前请确认影响范围。变更会影响后续操作。") : cp("実行前の確認を優先します。", "Per-action review is prioritized.", "优先逐项确认后再执行。")}</p>${risks.length ? `<div class="audit-risk-list">${risks.map(([, name, detail]) => `<div class="audit-risk-item"><span>!</span><div><b>${name}</b><span>${detail}</span></div></div>`).join("")}</div>` : ""}`;
  }

  function dialog() {
    let d = $("auditConfirmDialog");
    if (!d) { d = el("dialog", "audit-confirm-dialog", `<form method="dialog"><h2 id="auditDialogTitle"></h2><p id="auditDialogBody"></p><div class="audit-dialog-actions"><button value="cancel" class="ghost-btn">${cp("キャンセル", "Cancel", "取消")}</button><button value="confirm" class="danger-btn">${cp("続行", "Continue", "继续")}</button></div></form>`); d.id = "auditConfirmDialog"; document.body.append(d); }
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
    confirm($("activityClear"), cp("アクティビティ履歴を消去しますか？", "Clear activity history?", "清除活动历史记录？"), cp("現在のセッションの表示イベントを消去します。この操作は元に戻せない場合があります。", "This removes visible session events and may not be reversible.", "将清除当前会话中显示的事件，此操作可能无法撤销。"));
    confirm($("savePermissions"), cp("権限設定を適用しますか？", "Apply permission settings?", "应用权限设置？"), cp("権限の変更は次のVIGIL操作から即時に有効になります。許可範囲と影響を再確認してください。", "Permission changes apply to subsequent actions. Review scope and impact first.", "权限更改会立即影响后续 VIGIL 操作。请再次确认许可范围和影响。"));
    document.querySelectorAll("#secretProviders button, #secretMessaging button").forEach((button) => { if (/delete|削除|删除/i.test(button.textContent)) confirm(button, cp("保存済みシークレットを削除しますか？", "Delete saved secret?", "删除已保存的凭据？"), cp("この接続の認証情報を削除します。接続が利用できなくなる可能性があります。", "This deletes the saved credential and may disable the connection.", "将删除该连接的认证信息，连接可能因此不可用。")); });
  }

  function refresh() { labels(); theater(); chat(); vitals(); activity(); settings(); safety(); confirmations(); }
  document.addEventListener("DOMContentLoaded", refresh, { once: true });
  setTimeout(refresh, 0);
  setInterval(refresh, 1500);
  new MutationObserver(refresh).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
})();
