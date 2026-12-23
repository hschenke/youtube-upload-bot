"""Client-side Components v2 JavaScript for instant text-first page transitions."""

from __future__ import annotations

NAV_BRIDGE_HTML = '<div class="ytbot-nav-bridge" aria-hidden="true"></div>'
NAV_BRIDGE_CSS = ".ytbot-nav-bridge { display: none !important; height: 0 !important; }"

NAV_BRIDGE_JS = """
export default function(component) {
  const { data, parentElement } = component;

  try {
    const c = parentElement?.closest?.('[data-testid="stElementContainer"]');
    if (c) {
      c.style.display = "none";
      c.style.margin = "0";
      c.style.padding = "0";
      c.style.height = "0";
    }
  } catch (_) {}

  const payload = data && typeof data === "object" ? data : {};
  window.__ytbotNavActiveView = String(payload.activeView || "");
  window.__ytbotNavCfg = {
    meta: payload.meta || {},
    skeletons: payload.skeletons || {},
    labelToView: payload.labelToView || {},
  };

  function getShell() {
    let el = document.getElementById("ytbot-nav-transition-shell");
    if (el) return el;
    el = document.createElement("div");
    el.id = "ytbot-nav-transition-shell";
    el.setAttribute("hidden", "");
    el.innerHTML =
      '<div class="ytbot-nav-shell-inner">' +
      '<p class="ytbot-sk-status" id="ytbot-nav-shell-status" role="status"></p>' +
      '<div class="ytbot-nav-shell-heading" id="ytbot-nav-shell-title"></div>' +
      '<div class="ytbot-nav-shell-subtitle" id="ytbot-nav-shell-sub"></div>' +
      '<section class="ytbot-sk-wrap" id="ytbot-nav-shell-sk" aria-busy="true" inert aria-hidden="true"></section>' +
      "</div>";
    document.body.appendChild(el);
    return el;
  }

  getShell();

  if (window.__ytbotNavBridgeBound) {
    if (typeof window.__ytbotNavSyncReady === "function") window.__ytbotNavSyncReady();
    return;
  }
  window.__ytbotNavBridgeBound = true;

  const state = { target: null, startedAt: 0, timer: null, observer: null, lastStatus: "", lastTop: null };

  function positionShell(el) {
    const nav = document.querySelector(".st-key-ytbot_nav_tabs");
    if (nav) {
      const navRect = nav.getBoundingClientRect();
      if (navRect.height > 0 && navRect.bottom > 0) {
        state.lastTop = Math.max(0, Math.round(navRect.bottom + 8));
      }
    }
    const topPx = state.lastTop !== null ? state.lastTop : 120;
    el.style.top = `${topPx}px`;
    const main = document.querySelector('section[data-testid="stMain"]');
    el.style.left = "0px";
    el.style.width = main && main.clientWidth > 0 ? `${main.clientWidth}px` : "100%";
  }

  function clearPendingButtons() {
    const marked = document.querySelectorAll(".ytbot-nav-pending-active, .ytbot-nav-pending-prev");
    for (let i = 0; i < marked.length; i += 1) {
      marked[i].classList.remove("ytbot-nav-pending-active", "ytbot-nav-pending-prev");
    }
  }

  function announce(msg) {
    const statusEl = document.getElementById("ytbot-nav-shell-status");
    if (!statusEl) return;
    setTimeout(() => {
      if (state.target === null) return;
      const next = msg === state.lastStatus ? `${msg}\\u00A0` : msg;
      state.lastStatus = next;
      statusEl.textContent = next;
    }, 80);
  }

  function hideShell(keepStreaming) {
    const el = document.getElementById("ytbot-nav-transition-shell");
    if (el) el.setAttribute("hidden", "");
    const statusEl = document.getElementById("ytbot-nav-shell-status");
    if (statusEl) statusEl.textContent = "";
    document.documentElement.classList.remove("ytbot-nav-switching");
    if (!keepStreaming) document.documentElement.classList.remove("ytbot-nav-streaming");
    clearPendingButtons();
    state.target = null;
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
    if (state.observer) { state.observer.disconnect(); state.observer = null; }
  }

  function isTargetReady(viewKey) {
    const nodes = document.querySelectorAll('[data-testid="stMainBlockContainer"] .ytbot-page-marker');
    for (let i = 0; i < nodes.length; i += 1) {
      const n = nodes[i];
      const matches =
        n.getAttribute("data-page") === viewKey ||
        n.classList.contains(`ytbot-page-marker--${viewKey}`);
      if (matches && !n.closest('[data-stale="true"]')) return true;
    }
    return false;
  }

  function isScriptRunning() {
    return !!document.querySelector('[data-testid="stStatusWidgetRunningIcon"], [data-test-script-state="running"]');
  }

  function checkCompletion() {
    if (!state.target) {
      if (!isScriptRunning()) document.documentElement.classList.remove("ytbot-nav-streaming");
      return;
    }
    if (document.querySelector('[data-testid="stException"]') || (Date.now() - state.startedAt) > 12000) {
      hideShell(false);
      return;
    }
    if (isTargetReady(state.target)) {
      hideShell(isScriptRunning());
      if (isScriptRunning()) {
        const streamWatch = setInterval(() => {
          if (!isScriptRunning() || document.querySelector('[data-testid="stException"]')) {
            document.documentElement.classList.remove("ytbot-nav-streaming");
            clearInterval(streamWatch);
          }
        }, 120);
      }
    }
  }

  window.__ytbotNavSyncReady = checkCompletion;

  function resolveViewKey(btn, labelMap) {
    const raw = (btn.innerText || btn.textContent || "").trim();
    if (raw && labelMap[raw]) return labelMap[raw];
    if (raw.indexOf("Queue") !== -1) return "queue";
    if (raw.indexOf("Historie") !== -1) return "history";
    if (raw.indexOf("YT-Verwaltung") !== -1) return "manage";
    if (raw.indexOf("Settings") !== -1) return "settings";
    return null;
  }

  document.addEventListener("click", (ev) => {
    if (document.body && document.body.classList.contains("ytbot-upload-locking")) return;
    const target = ev.target;
    const btn = target && target.closest ? target.closest(".st-key-ytbot_nav_tabs button") : null;
    if (!btn || btn.disabled) return;
    const cfg = window.__ytbotNavCfg;
    if (!cfg || !cfg.meta) return;
    const key = resolveViewKey(btn, cfg.labelToView || {});
    if (!key || !cfg.meta[key]) return;
    if (window.__ytbotNavActiveView === key) return;

    clearPendingButtons();
    const prevActive = document.querySelector(
      '.st-key-ytbot_nav_tabs button[aria-pressed="true"], .st-key-ytbot_nav_tabs button[aria-checked="true"], .st-key-ytbot_nav_tabs button[kind="segmented_controlActive"]'
    );
    if (prevActive && prevActive !== btn) prevActive.classList.add("ytbot-nav-pending-prev");
    btn.classList.add("ytbot-nav-pending-active");

    const meta = cfg.meta[key];
    const shell = getShell();
    positionShell(shell);
    const titleEl = document.getElementById("ytbot-nav-shell-title");
    const subEl = document.getElementById("ytbot-nav-shell-sub");
    const skEl = document.getElementById("ytbot-nav-shell-sk");
    if (titleEl) titleEl.textContent = meta.title || "";
    if (subEl) subEl.textContent = meta.subtitle || "";
    if (skEl) skEl.innerHTML = (cfg.skeletons && cfg.skeletons[meta.variant]) || "";

    state.target = key;
    state.startedAt = Date.now();
    document.documentElement.classList.add("ytbot-nav-switching", "ytbot-nav-streaming");
    shell.removeAttribute("hidden");
    announce(`Lade ${meta.title || key}`);

    if (state.observer) state.observer.disconnect();
    state.observer = new MutationObserver(checkCompletion);
    const root =
      document.querySelector(".st-key-ytbot_page_body") ||
      document.querySelector('[data-testid="stMainBlockContainer"]') ||
      document.body;
    state.observer.observe(root, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["data-stale"],
    });
    if (state.timer) clearInterval(state.timer);
    state.timer = setInterval(() => {
      if (state.target) positionShell(shell);
      checkCompletion();
    }, 80);
  }, true);

  window.addEventListener("resize", () => {
    if (state.target) positionShell(getShell());
  });
  window.addEventListener("scroll", () => {
    if (state.target) positionShell(getShell());
  }, { passive: true });
}
"""
