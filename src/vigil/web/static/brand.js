/* VIGIL — localhost display-name branding (dashboard + specialists surfaces) */
"use strict";
(() => {
  const DEFAULT_BRAND = "VIGIL";
  const BRAND_ATTRS = ["title", "placeholder", "aria-label", "alt", "aria-description"];
  const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEXTAREA", "CODE", "PRE"]);
  const SKIP_ROOTS = ["#chatScroll"];

  let current = (typeof window.__VIGIL_BRAND__ === "string" && window.__VIGIL_BRAND__.trim()) || DEFAULT_BRAND;
  // Every name ever applied; older names must keep resolving to the current
  // one after a live rename so re-rendered UI never regresses.
  const known = new Set([DEFAULT_BRAND, current]);

  const pattern = () => {
    const sources = [...known].sort((a, b) => b.length - a.length).map(escapeRegExp);
    return new RegExp(`(?<![A-Za-z0-9_])(?:${sources.join("|")})(?![A-Za-z0-9_])`, "g");
  };

  function escapeRegExp(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function brandText(text) {
    const re = pattern();
    re.lastIndex = 0;
    return text.replace(re, current);
  }

  function skipped(node) {
    for (let el = node; el && el !== document; el = el.parentNode) {
      if (el.nodeType !== Node.ELEMENT_NODE) continue;
      if (SKIP_TAGS.has(el.tagName)) return true;
      for (const root of SKIP_ROOTS) {
        if (el.matches && el.matches(root)) return true;
      }
    }
    return false;
  }

  function walk(root) {
    if (!root || skipped(root)) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => (skipped(node) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const edits = [];
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const next = brandText(node.nodeValue || "");
      if (next !== node.nodeValue) edits.push([node, next]);
    }
    for (const [node, next] of edits) node.nodeValue = next;
    if (root.nodeType === Node.ELEMENT_NODE) {
      for (const attr of BRAND_ATTRS) {
        if (!root.hasAttribute || !root.hasAttribute(attr)) continue;
        const next = brandText(root.getAttribute(attr) || "");
        if (next !== root.getAttribute(attr)) root.setAttribute(attr, next);
      }
      for (const child of root.querySelectorAll(BRAND_ATTRS.map((a) => `[${a}]`).join(","))) {
        for (const attr of BRAND_ATTRS) {
          if (!child.hasAttribute(attr)) continue;
          const next = brandText(child.getAttribute(attr) || "");
          if (next !== child.getAttribute(attr)) child.setAttribute(attr, next);
        }
      }
    }
  }

  function applyTitle() {
    const next = brandText(document.title || "");
    if (next && next !== document.title) document.title = next;
  }

  // CSS pseudo-elements (e.g. the chat bubble sender label) cannot be reached
  // by DOM text replacement, so mirror the current name into a custom property
  // that style.css consumes via content: var(--brand-name, "VIGIL").
  function applyBrandProperty() {
    const cssString = `"${current.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
    document.documentElement.style.setProperty("--brand-name", cssString);
  }

  let observer = null;
  let pending = null;
  const schedule = () => {
    if (pending) return;
    pending = window.setTimeout(() => {
      pending = null;
      applyAll();
    }, 100);
  };

  function applyAll() {
    if (observer) observer.disconnect();
    try {
      applyBrandProperty();
      applyTitle();
      walk(document.body);
    } finally {
      if (observer) observer.observe(document.documentElement, {
        childList: true,
        characterData: true,
        subtree: true,
        attributeFilter: BRAND_ATTRS,
      });
    }
  }

  window.VIGILBrand = {
    get name() { return current; },
    apply(name) {
      const next = String(name || "").trim();
      if (!next || next === current) return current;
      known.add(next);
      current = next;
      try { window.__VIGIL_BRAND__ = next; } catch { /* shell global is best-effort */ }
      applyAll();
      return current;
    },
  };

  applyBrandProperty();
  applyTitle();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      applyAll();
      observer = new MutationObserver(schedule);
      observer.observe(document.documentElement, {
        childList: true,
        characterData: true,
        subtree: true,
        attributeFilter: BRAND_ATTRS,
      });
    });
  } else {
    applyAll();
    observer = new MutationObserver(schedule);
    observer.observe(document.documentElement, {
      childList: true,
      characterData: true,
      subtree: true,
      attributeFilter: BRAND_ATTRS,
    });
  }
})();
