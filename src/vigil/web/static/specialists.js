(() => {
  "use strict";

  const qs = (selector, parent = document) => parent.querySelector(selector);
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const state = { catalog: null, domains: new Map() };
  const bootstrapToken = new URLSearchParams(window.location.search).get("token") || "";
  if (bootstrapToken) history.replaceState({}, document.title, window.location.pathname);
  const language = () => (document.documentElement.getAttribute("lang") || "en").split("-")[0];
  const COPY = {
    en: {
      dashboard: "← Dashboard", brand_suffix: "SPECIALIST WORKSPACE", title: "Specialist workspace",
      intro_prefix: "Choose a focused workflow and prepare a reviewable draft.",
      intro_boundary_suffix: "never sends, changes, or executes external work from this workspace.",
      checking: "Checking availability…", available_work: "Available work:",
      available_chat: "Available in chat", use_workspace: "Use this workspace", no_warnings: "No warnings.",
      ready: "Ready", unavailable: "Unavailable", no_work: "No work yet.", approve: "Approve", deny: "Deny",
      no_reviews: "No pending reviews.", start_title: "Start a workflow", area: "Area", workflow: "Workflow",
      review_level: "Review level", low: "low", medium: "medium", high: "high", critical: "critical",
      local_profile_note: "This workspace uses your standard local profile. Clinical support requires an authenticated clinical integration and cannot be enabled from here.",
      request_details: "Request details", request_placeholder: "Describe the outcome, context, and constraints.",
      advanced: "Advanced workflow details", input_json: "Workflow details (JSON)", evidence_json: "Evidence (JSON array; source, excerpt, locator)",
      start_workflow: "Start workflow", recent_work: "Recent work", waiting_reviews: "Reviews waiting for you",
      result: "Result", review_required: "review required", completed: "completed", output: "Workflow output",
      notes: "Important notes", request_review_summary: "Request documented review", task_id: "Task ID",
      review_type: "Review type", review_payload: "Review details (JSON)", request_review: "Request review",
      unavailable_title: "Specialist workspace unavailable", not_included: "Not included:", sources_needed: "Sources needed for:",
      in_chat: "In chat:", default_boundary: "This workflow prepares a draft. Review it before taking any external action.",
      check_advanced: "Check the advanced workflow details and sources, then try again.", preparing_workflow: "Preparing your workflow…",
      workflow_ready: "Workflow ready. Review the notes before taking any next step.", check_review_details: "Check the review details, then try again.",
      approval_created_prefix: "Approval request created:", approval_created_suffix: "A different actor must decide it.",
      approval_recorded: "Approval decision recorded.", approval_unavailable: "Approval was not available.", load_failed: "This workspace could not be loaded",
      review_required_result: "review required", completed_result: "completed",
    },
    zh: {
      dashboard: "← 返回仪表板", brand_suffix: "专家工作区", title: "专家工作区",
      intro_prefix: "选择一个聚焦工作流，并准备可审核的草稿。",
      intro_boundary_suffix: "不会从此工作区发送、更改或执行外部操作。",
      checking: "正在检查可用性…", available_work: "可用任务：",
      available_chat: "可在对话中使用", use_workspace: "在此工作区使用", no_warnings: "没有警告。",
      ready: "就绪", unavailable: "不可用", no_work: "暂无任务。", approve: "同意", deny: "拒绝",
      no_reviews: "没有待审核项。", start_title: "启动工作流", area: "领域", workflow: "工作流",
      review_level: "审核级别", low: "低", medium: "中", high: "高", critical: "关键",
      local_profile_note: "此工作区使用标准本地配置。临床支持需要已认证的临床集成，无法从这里启用。",
      request_details: "请求详情", request_placeholder: "描述目标成果、上下文和限制条件。",
      advanced: "高级工作流详情", input_json: "工作流详情（JSON）", evidence_json: "证据（JSON 数组；source、excerpt、locator）",
      start_workflow: "启动工作流", recent_work: "最近任务", waiting_reviews: "等待你审核",
      result: "结果", review_required: "需要审核", completed: "已完成", output: "工作流输出",
      notes: "重要提示", request_review_summary: "申请记录审核", task_id: "任务 ID",
      review_type: "审核类型", review_payload: "审核详情（JSON）", request_review: "申请审核",
      unavailable_title: "专家工作区不可用", not_included: "不包含：", sources_needed: "以下需要证据：",
      in_chat: "对话中：", default_boundary: "此工作流会准备草稿。请先审核，再采取任何外部操作。",
      check_advanced: "检查高级工作流详情和信息源，然后重试。", preparing_workflow: "正在准备工作流…",
      workflow_ready: "工作流已就绪。执行下一步前，请先查看提示。", check_review_details: "检查审核详情后重试。",
      approval_created_prefix: "已创建审批请求：", approval_created_suffix: "必须由其他角色决定。",
      approval_recorded: "已记录审批决定。", approval_unavailable: "审批不可用。", load_failed: "无法加载此工作区",
      review_required_result: "需要审核", completed_result: "已完成",
    },
    ja: {
      dashboard: "← ダッシュボード", brand_suffix: "スペシャリストワークスペース", title: "スペシャリストワークスペース",
      intro_prefix: "焦点を絞ったワークフローを選び、確認可能な下書きを準備します。",
      intro_boundary_suffix: "は、このワークスペースから外部送信・変更・実行を行いません。",
      checking: "利用可能性を確認中…", available_work: "利用できるタスク：",
      available_chat: "チャットで利用可能", use_workspace: "このワークスペースで利用", no_warnings: "警告はありません。",
      ready: "準備完了", unavailable: "利用できません", no_work: "まだタスクはありません。", approve: "承認", deny: "却下",
      no_reviews: "保留中のレビューはありません。", start_title: "ワークフローを開始", area: "領域", workflow: "ワークフロー",
      review_level: "レビューレベル", low: "低", medium: "中", high: "高", critical: "重大",
      local_profile_note: "このワークスペースは標準のローカルプロファイルを使います。臨床支援には認証済みの臨床統合が必要で、ここからは有効化できません。",
      request_details: "依頼内容", request_placeholder: "期待する結果、文脈、制約を書いてください。",
      advanced: "高度なワークフロー詳細", input_json: "ワークフロー詳細（JSON）", evidence_json: "エビデンス（JSON配列；source、excerpt、locator）",
      start_workflow: "ワークフローを開始", recent_work: "最近の作業", waiting_reviews: "あなたの承認待ち",
      result: "結果", review_required: "レビューが必要", completed: "完了", output: "ワークフロー出力",
      notes: "重要な注意点", request_review_summary: "記録済みレビューを申請", task_id: "タスクID",
      review_type: "レビュー種別", review_payload: "レビュー詳細（JSON）", request_review: "レビューを申請",
      unavailable_title: "スペシャリストワークスペースを利用できません", not_included: "対象外：", sources_needed: "次に情報源が必要：",
      in_chat: "チャット内：", default_boundary: "このワークフローは下書きを作成します。外部操作の前に必ず確認してください。",
      check_advanced: "高度なワークフロー詳細と情報源を確認してから再試行してください。", preparing_workflow: "ワークフローを準備中…",
      workflow_ready: "ワークフローの準備ができました。次の操作の前に注意点を確認してください。", check_review_details: "レビュー詳細を確認してから再試行してください。",
      approval_created_prefix: "承認申請を作成しました:", approval_created_suffix: "別のアクターが判断する必要があります。",
      approval_recorded: "承認決定を記録しました。", approval_unavailable: "承認を利用できませんでした。", load_failed: "このワークスペースを読み込めませんでした",
      review_required_result: "レビューが必要", completed_result: "完了",
    },
  };
  const tx = (key) => COPY[language()]?.[key] || COPY.en[key] || key;

  async function api(path, method = "GET", body) {
    const headers = { "Content-Type": "application/json" };
    if (bootstrapToken) headers["X-VIGIL-Token"] = bootstrapToken;
    const response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }

  function currentDomain() {
    return state.domains.get(qs("#specialistDomain").value);
  }

  function setStatus(text, level = "") {
    const node = qs("#specialistStatus");
    if (!node) return;
    node.textContent = text;
    node.dataset.level = level;
  }

  function humanize(value) {
    return String(value || "").replaceAll("_", " ");
  }

  function defaultInput(domain) {
    const task = qs("#specialistTask")?.value || "";
    if (domain.id === "cybersecurity" && task === "threat_hunt") {
      return { query: "", data_source: "siem", start_at: "", end_at: "", max_rows: 100 };
    }
    if (domain.id === "sales" && task === "proposal_draft") {
      return { unit_price: 0, quantity: 1, approved_discount_percent: 0, currency: "JPY" };
    }
    if (domain.id === "medical") return { free_text: "", clinician_approved: false };
    return {};
  }

  function renderCatalogCards(catalog) {
    return catalog.specialists.map((domain) => {
      const available = domain.core_available ? tx("available_chat") : tx("use_workspace");
      const statusClass = domain.core_available ? "" : " blocked";
      const reason = domain.blocked_reason ? `<p>${escape(domain.blocked_reason)}</p>` : "";
      return `<article class="specialist-catalog-card">
        <h3>${escape(language() === "ja" ? domain.label_ja : domain.label)} <code>${escape(domain.id)}</code></h3>
        <p>${escape(domain.purpose)}</p>
        <p><b>${escape(tx("available_work"))}</b> ${domain.tasks.map(humanize).map(escape).join(", ")}</p>
        <span class="catalog-status${statusClass}">${escape(available)}</span>
        ${reason}
      </article>`;
    }).join("");
  }

  function renderTaskOptions({ preserveInput = false } = {}) {
    const domain = currentDomain();
    if (!domain) return;
    const taskSelect = qs("#specialistTask");
    taskSelect.innerHTML = domain.tasks.map((task) => `<option value="${escape(task)}">${escape(humanize(task))}</option>`).join("");
    const boundary = [
      domain.forbidden.length ? `${tx("not_included")} ${domain.forbidden.join(", ")}.` : "",
      domain.evidence_required_for.length ? `${tx("sources_needed")} ${domain.evidence_required_for.map(humanize).join(", ")}.` : "",
      domain.blocked_reason ? `${tx("in_chat")} ${domain.blocked_reason}.` : "",
    ].filter(Boolean).join(" ");
    qs("#specialistBoundary").textContent = boundary || tx("default_boundary");
    if (!preserveInput) { qs("#specialistInput").value = JSON.stringify(defaultInput(domain), null, 2); qs("#specialistBrief").value = ""; }
  }

  function renderResult(data) {
    qs("#specialistResult").hidden = false;
    qs("#specialistResultMeta").innerHTML = `<span>${escape(data.task_id)}</span><span class="specialist-pill ${data.review_required ? "review" : "ok"}">${data.review_required ? escape(tx("review_required_result")) : escape(tx("completed_result"))}</span>`;
    qs("#specialistOutput").textContent = JSON.stringify(data.output, null, 2);
    qs("#specialistWarnings").innerHTML = (data.warnings || []).map((warning) => `<li>${escape(warning)}</li>`).join("") || `<li>${escape(tx("no_warnings"))}</li>`;
    qs("#specialistApprovalTask").value = data.task_id;
  }

  function renderSnapshot(data) {
    qs("#specialistEnabled").textContent = data.enabled ? tx("ready") : tx("unavailable");
    const tasks = data.tasks || [];
    qs("#specialistTasks").innerHTML = tasks.length ? tasks.slice(0, 8).map((task) => `
      <button class="specialist-task-row" data-task="${escape(task.task_id)}" type="button">
        <span class="specialist-domain">${escape(task.domain)}</span>
        <span>${escape(task.task_type)}</span>
        <span class="specialist-pill ${escape(task.status)}">${escape(humanize(task.status))}</span>
      </button>`).join("") : `<p class="specialist-empty">${escape(tx("no_work"))}</p>`;
    qs("#specialistApprovals").innerHTML = (data.pending_approvals || []).map((approval) => `
      <article class="specialist-approval"><div><b>${escape(approval.action_type)}</b><small>${escape(approval.task_id)}</small></div>
      <div class="specialist-approval-actions"><button data-approval="${escape(approval.approval_id)}" data-decision="true" type="button">${escape(tx("approve"))}</button><button data-approval="${escape(approval.approval_id)}" data-decision="false" class="specialist-deny" type="button">${escape(tx("deny"))}</button></div></article>`).join("") || `<p class="specialist-empty">${escape(tx("no_reviews"))}</p>`;
  }

  async function refresh() {
    try {
      const data = await api("/api/specialists");
      renderSnapshot(data);
    } catch (error) {
      setStatus(error.message, "error");
    }
  }

  async function runTask() {
    let input;
    let evidence;
    try {
      input = JSON.parse(qs("#specialistInput").value || "{}");
      evidence = JSON.parse(qs("#specialistEvidence").value || "[]");
    } catch {
      setStatus(tx("check_advanced"), "error");
      return;
    }
    const brief = qs("#specialistBrief")?.value.trim();
    if (brief) input.request = brief;
    const button = qs("#specialistRun");
    button.disabled = true;
    setStatus(tx("preparing_workflow"));
    try {
      const result = await api("/api/specialists/tasks", "POST", {
        domain: qs("#specialistDomain").value,
        task_type: qs("#specialistTask").value,
        input,
        evidence,
        risk_level: qs("#specialistRisk").value,
      });
      renderResult(result);
      setStatus(tx("workflow_ready"), "ok");
      await refresh();
    } catch (error) {
      setStatus(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  async function requestApproval() {
    let payload;
    try { payload = JSON.parse(qs("#specialistApprovalPayload").value || "{}"); }
    catch { setStatus(tx("check_review_details"), "error"); return; }
    try {
      const result = await api("/api/specialists/approvals", "POST", {
        task_id: qs("#specialistApprovalTask").value.trim(),
        action_type: qs("#specialistApprovalAction").value.trim(),
        payload,
      });
      setStatus(`${tx("approval_created_prefix")} ${result.approval_id}. ${tx("approval_created_suffix")}`, "ok");
      await refresh();
    } catch (error) { setStatus(error.message, "error"); }
  }

  async function decideApproval(button) {
    try {
      const result = await api("/api/specialists/approvals/decision", "POST", {
        approval_id: button.dataset.approval,
        approved: button.dataset.decision === "true",
      });
      setStatus(result.decided ? tx("approval_recorded") : tx("approval_unavailable"), result.decided ? "ok" : "error");
      await refresh();
    } catch (error) { setStatus(error.message, "error"); }
  }

  function render(host, catalog) {
    const brand = (window.VIGILBrand && window.VIGILBrand.name) || "VIGIL";
    host.innerHTML = `
      <section id="specialistsConsole" class="specialists-console">
        <header class="specialists-header"><div><p class="eyebrow">${escape(brand)} / ${escape(tx("brand_suffix"))}</p><h1>${escape(tx("title"))}</h1><p>${escape(tx("intro_prefix"))} ${escape(brand)} ${escape(tx("intro_boundary_suffix"))}</p></div><span id="specialistEnabled" class="specialist-enabled">${escape(tx("checking"))}</span></header>
        <section class="specialist-catalog" aria-label="${escape(tx("title"))}">${renderCatalogCards(catalog)}</section>
        <div class="specialists-grid">
          <section class="specialist-panel specialist-runner"><h2>${escape(tx("start_title"))}</h2><p id="specialistBoundary" class="specialist-boundary"></p>
            <div class="specialist-form-grid"><label>${escape(tx("area"))}<select id="specialistDomain">${catalog.specialists.map((domain) => `<option value="${escape(domain.id)}">${escape(language() === "ja" ? domain.label_ja : domain.label)} — ${escape(domain.id)}</option>`).join("")}</select></label><label>${escape(tx("workflow"))}<select id="specialistTask"></select></label><label>${escape(tx("review_level"))}<select id="specialistRisk"><option value="low">${escape(tx("low"))}</option><option selected value="medium">${escape(tx("medium"))}</option><option value="high">${escape(tx("high"))}</option><option value="critical">${escape(tx("critical"))}</option></select></label></div>
            <p class="specialist-boundary">${escape(tx("local_profile_note"))}</p>
            <label class="specialist-request">${escape(tx("request_details"))}<textarea id="specialistBrief" rows="5" spellcheck="true" placeholder="${escape(tx("request_placeholder"))}"></textarea></label><details class="specialist-advanced-input"><summary>${escape(tx("advanced"))}</summary><label>${escape(tx("input_json"))}<textarea id="specialistInput" rows="10" spellcheck="false"></textarea></label><label>${escape(tx("evidence_json"))}<textarea id="specialistEvidence" rows="6" spellcheck="false">[]</textarea></label></details><div class="specialist-run-actions"><button id="specialistRun" class="primary-btn" type="button">${escape(tx("start_workflow"))}</button><span id="specialistStatus" class="save-status" aria-live="polite"></span></div>
          </section>
          <section class="specialist-panel"><h2>${escape(tx("recent_work"))}</h2><div id="specialistTasks" class="specialist-tasks"></div><h2>${escape(tx("waiting_reviews"))}</h2><div id="specialistApprovals" class="specialist-approvals"></div></section>
        </div>
        <section id="specialistResult" class="specialist-result" hidden><div class="specialist-result-heading"><div><h2>${escape(tx("result"))}</h2><div id="specialistResultMeta" class="specialist-result-meta"></div></div></div><div class="specialist-result-grid"><div><h3>${escape(tx("output"))}</h3><pre id="specialistOutput"></pre></div><div><h3>${escape(tx("notes"))}</h3><ul id="specialistWarnings"></ul><details><summary>${escape(tx("request_review_summary"))}</summary><label>${escape(tx("task_id"))}<input id="specialistApprovalTask"></label><label>${escape(tx("review_type"))}<input id="specialistApprovalAction" value="reviewed_external_action"></label><label>${escape(tx("review_payload"))}<textarea id="specialistApprovalPayload" rows="4">{}</textarea></label><button id="specialistRequestApproval" type="button">${escape(tx("request_review"))}</button></details></div></div></section>
      </section>`;
    qs("#specialistDomain").addEventListener("change", () => renderTaskOptions());
    qs("#specialistTask").addEventListener("change", () => renderTaskOptions({ preserveInput: false }));
    qs("#specialistRun").addEventListener("click", runTask);
    qs("#specialistRequestApproval").addEventListener("click", requestApproval);
    qs("#specialistTasks").addEventListener("click", async (event) => {
      const id = event.target.closest("[data-task]")?.dataset.task;
      if (!id) return;
      try {
        const data = await api(`/api/specialists/tasks/${encodeURIComponent(id)}`);
        qs("#specialistResult").hidden = false;
        qs("#specialistResultMeta").textContent = data.task_id;
        qs("#specialistOutput").textContent = JSON.stringify(data.output_json, null, 2);
      } catch (error) { setStatus(error.message, "error"); }
    });
    qs("#specialistApprovals").addEventListener("click", (event) => {
      const button = event.target.closest("[data-approval]");
      if (button) decideApproval(button);
    });
    renderTaskOptions();
    refresh();
    window.setInterval(refresh, 12000);
  }

  async function mount() {
    const host = qs("[data-specialists-host]");
    if (!host || qs("#specialistsConsole")) return;
    try {
      const catalog = await api("/api/specialists/catalog");
      if (catalog.schema_version !== "specialist-catalog/v2" || !Array.isArray(catalog.specialists)) {
        throw new Error(tx("load_failed"));
      }
      state.catalog = catalog;
      state.domains = new Map(catalog.specialists.map((domain) => [domain.id, domain]));
      render(host, catalog);
    } catch (error) {
      host.innerHTML = `<section class="specialists-error"><h1>${escape(tx("unavailable_title"))}</h1><p>${escape(error.message)}</p></section>`;
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
