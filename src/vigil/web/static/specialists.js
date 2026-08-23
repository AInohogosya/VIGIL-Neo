(() => {
  "use strict";

  const qs = (selector, parent = document) => parent.querySelector(selector);
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const state = { catalog: null, domains: new Map() };
  const bootstrapToken = new URLSearchParams(window.location.search).get("token") || "";
  if (bootstrapToken) history.replaceState({}, document.title, window.location.pathname);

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
      const available = domain.core_available ? "Available in chat" : "Use this workspace";
      const statusClass = domain.core_available ? "" : " blocked";
      const reason = domain.blocked_reason ? `<p>${escape(domain.blocked_reason)}</p>` : "";
      return `<article class="specialist-catalog-card">
        <h3>${escape(domain.label_ja || domain.label)} <code>${escape(domain.id)}</code></h3>
        <p>${escape(domain.purpose)}</p>
        <p><b>Available work:</b> ${domain.tasks.map(humanize).map(escape).join(", ")}</p>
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
      domain.forbidden.length ? `Not included: ${domain.forbidden.join(", ")}.` : "",
      domain.evidence_required_for.length ? `Sources needed for: ${domain.evidence_required_for.map(humanize).join(", ")}.` : "",
      domain.blocked_reason ? `In chat: ${domain.blocked_reason}.` : "",
    ].filter(Boolean).join(" ");
    qs("#specialistBoundary").textContent = boundary || "This workflow prepares a draft. Review it before taking any external action.";
    if (!preserveInput) { qs("#specialistInput").value = JSON.stringify(defaultInput(domain), null, 2); qs("#specialistBrief").value = ""; }
  }

  function renderResult(data) {
    qs("#specialistResult").hidden = false;
    qs("#specialistResultMeta").innerHTML = `<span>${escape(data.task_id)}</span><span class="specialist-pill ${data.review_required ? "review" : "ok"}">${data.review_required ? "review required" : "completed"}</span>`;
    qs("#specialistOutput").textContent = JSON.stringify(data.output, null, 2);
    qs("#specialistWarnings").innerHTML = (data.warnings || []).map((warning) => `<li>${escape(warning)}</li>`).join("") || "<li>No warnings.</li>";
    qs("#specialistApprovalTask").value = data.task_id;
  }

  function renderSnapshot(data) {
    qs("#specialistEnabled").textContent = data.enabled ? "Ready" : "Unavailable";
    const tasks = data.tasks || [];
    qs("#specialistTasks").innerHTML = tasks.length ? tasks.slice(0, 8).map((task) => `
      <button class="specialist-task-row" data-task="${escape(task.task_id)}" type="button">
        <span class="specialist-domain">${escape(task.domain)}</span>
        <span>${escape(task.task_type)}</span>
        <span class="specialist-pill ${escape(task.status)}">${escape(humanize(task.status))}</span>
      </button>`).join("") : "<p class=\"specialist-empty\">No work yet.</p>";
    qs("#specialistApprovals").innerHTML = (data.pending_approvals || []).map((approval) => `
      <article class="specialist-approval"><div><b>${escape(approval.action_type)}</b><small>${escape(approval.task_id)}</small></div>
      <div class="specialist-approval-actions"><button data-approval="${escape(approval.approval_id)}" data-decision="true" type="button">Approve</button><button data-approval="${escape(approval.approval_id)}" data-decision="false" class="specialist-deny" type="button">Deny</button></div></article>`).join("") || "<p class=\"specialist-empty\">No pending reviews.</p>";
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
      setStatus("Check the advanced workflow details and sources, then try again.", "error");
      return;
    }
    const brief = qs("#specialistBrief")?.value.trim();
    if (brief) input.request = brief;
    const button = qs("#specialistRun");
    button.disabled = true;
    setStatus("Preparing your workflow…");
    try {
      const result = await api("/api/specialists/tasks", "POST", {
        domain: qs("#specialistDomain").value,
        task_type: qs("#specialistTask").value,
        input,
        evidence,
        risk_level: qs("#specialistRisk").value,
      });
      renderResult(result);
      setStatus("Workflow ready. Review the notes before taking any next step.", "ok");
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
    catch { setStatus("Check the review details, then try again.", "error"); return; }
    try {
      const result = await api("/api/specialists/approvals", "POST", {
        task_id: qs("#specialistApprovalTask").value.trim(),
        action_type: qs("#specialistApprovalAction").value.trim(),
        payload,
      });
      setStatus(`Approval request ${result.approval_id} created. A different actor must decide it.`, "ok");
      await refresh();
    } catch (error) { setStatus(error.message, "error"); }
  }

  async function decideApproval(button) {
    try {
      const result = await api("/api/specialists/approvals/decision", "POST", {
        approval_id: button.dataset.approval,
        approved: button.dataset.decision === "true",
      });
      setStatus(result.decided ? "Approval decision recorded." : "Approval was not available.", result.decided ? "ok" : "error");
      await refresh();
    } catch (error) { setStatus(error.message, "error"); }
  }

  function render(host, catalog) {
    const brand = (window.VIGILBrand && window.VIGILBrand.name) || "VIGIL";
    host.innerHTML = `
      <section id="specialistsConsole" class="specialists-console">
        <header class="specialists-header"><div><p class="eyebrow">${escape(brand)} / SPECIALIST WORKSPACE</p><h1>Specialist workspace</h1><p>Choose a focused workflow and prepare a reviewable draft. ${escape(brand)} never sends, changes, or executes external work from this workspace.</p></div><span id="specialistEnabled" class="specialist-enabled">Checking availability…</span></header>
        <section class="specialist-catalog" aria-label="Available workflows">${renderCatalogCards(catalog)}</section>
        <div class="specialists-grid">
          <section class="specialist-panel specialist-runner"><h2>Start a workflow</h2><p id="specialistBoundary" class="specialist-boundary"></p>
            <div class="specialist-form-grid"><label>Area<select id="specialistDomain">${catalog.specialists.map((domain) => `<option value="${escape(domain.id)}">${escape(domain.label_ja || domain.label)} — ${escape(domain.id)}</option>`).join("")}</select></label><label>Workflow<select id="specialistTask"></select></label><label>Review level<select id="specialistRisk"><option value="low">low</option><option selected value="medium">medium</option><option value="high">high</option><option value="critical">critical</option></select></label></div>
            <p class="specialist-boundary">This workspace uses your standard local profile. Clinical support requires an authenticated clinical integration and cannot be enabled from here.</p>
            <label class="specialist-request">Request details<textarea id="specialistBrief" rows="5" spellcheck="true" placeholder="Describe the outcome, context, and constraints."></textarea></label><details class="specialist-advanced-input"><summary>Advanced workflow details</summary><label>Workflow details (JSON)<textarea id="specialistInput" rows="10" spellcheck="false"></textarea></label><label>Evidence (JSON array; source, excerpt, locator)<textarea id="specialistEvidence" rows="6" spellcheck="false">[]</textarea></label></details><div class="specialist-run-actions"><button id="specialistRun" class="primary-btn" type="button">Start workflow</button><span id="specialistStatus" class="save-status" aria-live="polite"></span></div>
          </section>
          <section class="specialist-panel"><h2>Recent work</h2><div id="specialistTasks" class="specialist-tasks"></div><h2>Reviews waiting for you</h2><div id="specialistApprovals" class="specialist-approvals"></div></section>
        </div>
        <section id="specialistResult" class="specialist-result" hidden><div class="specialist-result-heading"><div><h2>Result</h2><div id="specialistResultMeta" class="specialist-result-meta"></div></div></div><div class="specialist-result-grid"><div><h3>Workflow output</h3><pre id="specialistOutput"></pre></div><div><h3>Important notes</h3><ul id="specialistWarnings"></ul><details><summary>Request documented review</summary><label>Task ID<input id="specialistApprovalTask"></label><label>Review type<input id="specialistApprovalAction" value="reviewed_external_action"></label><label>Review details (JSON)<textarea id="specialistApprovalPayload" rows="4">{}</textarea></label><button id="specialistRequestApproval" type="button">Request review</button></details></div></div></section>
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
        throw new Error("This workspace could not be loaded");
      }
      state.catalog = catalog;
      state.domains = new Map(catalog.specialists.map((domain) => [domain.id, domain]));
      render(host, catalog);
    } catch (error) {
      host.innerHTML = `<section class="specialists-error"><h1>Specialist workspace unavailable</h1><p>${escape(error.message)}</p></section>`;
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
