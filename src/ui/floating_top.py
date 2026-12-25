"""Floating back-to-top button for long scrollable views (Desktop & Mobile)."""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

logger = logging.getLogger(__name__)
_COMPONENT_NAME = "ytbot_floating_top"
_MOUNT_KEY = "ytbot_floating_top_bridge"
_COMPONENT_RENDERER: Any = None

_FLOATING_TOP_HTML = '<div class="ytbot-floating-top-bridge" aria-hidden="true"></div>'
_FLOATING_TOP_CSS = ".ytbot-floating-top-bridge { display: none !important; height: 0 !important; }"

_FLOATING_TOP_JS = """
const BTN_ID = "ytbot-scroll-top-btn";
const SHOW_AFTER_PX = 260;

function hideMountContainer(parentElement) {
  try {
    const c = parentElement?.closest?.('[data-testid="stElementContainer"]');
    if (c) {
      c.style.display = "none";
      c.style.margin = "0";
      c.style.padding = "0";
      c.style.height = "0";
    }
  } catch (_) {}
}

function getScrollTargets() {
  const targets = [window, document.documentElement, document.body];
  const selectors = [
    '[data-testid="stMain"]',
    '[data-testid="stAppViewContainer"]',
    'section.main',
  ];
  for (let i = 0; i < selectors.length; i += 1) {
    const el = document.querySelector(selectors[i]);
    if (el) targets.push(el);
  }
  return targets;
}

function getMaxScrollTop() {
  let maxTop = Number(window.scrollY || window.pageYOffset || 0);
  const targets = getScrollTargets();
  for (let i = 0; i < targets.length; i += 1) {
    const t = targets[i];
    if (t && typeof t.scrollTop === "number" && t.scrollTop > maxTop) {
      maxTop = t.scrollTop;
    }
  }
  return maxTop;
}

function createButton() {
  let btn = document.getElementById(BTN_ID);
  if (btn) return btn;
  btn = document.createElement("button");
  btn.id = BTN_ID;
  btn.type = "button";
  btn.setAttribute("aria-label", "Nach oben scrollen");
  btn.setAttribute("title", "Nach oben");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "20");
  svg.setAttribute("height", "20");
  svg.setAttribute("fill", "none");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M12 19V5M5 12l7-7 7 7");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "2.2");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.appendChild(path);
  btn.appendChild(svg);

  btn.addEventListener("click", () => {
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const behavior = reduced ? "auto" : "smooth";
    try {
      window.scrollTo({ top: 0, behavior });
    } catch (_) {
      window.scrollTo(0, 0);
    }
    const targets = getScrollTargets();
    for (let i = 0; i < targets.length; i += 1) {
      const t = targets[i];
      if (!t || t === window) continue;
      if (typeof t.scrollTo === "function") {
        try {
          t.scrollTo({ top: 0, behavior });
        } catch (_) {
          t.scrollTop = 0;
        }
      } else if (typeof t.scrollTop === "number") {
        t.scrollTop = 0;
      }
    }
  });
  document.body.appendChild(btn);
  return btn;
}

function updateVisibility() {
  const btn = createButton();
  btn.classList.toggle("is-visible", getMaxScrollTop() > SHOW_AFTER_PX);
}

export default function(component) {
  hideMountContainer(component && component.parentElement);
  createButton();
  updateVisibility();

  if (window.__ytbotScrollTopBound) return;
  window.__ytbotScrollTopBound = true;

  let rafPending = false;
  const scheduleUpdate = () => {
    if (rafPending) return;
    rafPending = true;
    window.requestAnimationFrame(() => {
      rafPending = false;
      updateVisibility();
    });
  };

  window.addEventListener("scroll", scheduleUpdate, { passive: true });
  document.addEventListener("scroll", scheduleUpdate, { passive: true, capture: true });
  window.addEventListener("resize", scheduleUpdate, { passive: true });
  setInterval(updateVisibility, 600);
}
"""


def _get_floating_top_component() -> Any:
    global _COMPONENT_RENDERER
    if _COMPONENT_RENDERER is None and hasattr(st, "components") and hasattr(st.components, "v2"):
        _COMPONENT_RENDERER = st.components.v2.component(
            _COMPONENT_NAME,
            html=_FLOATING_TOP_HTML,
            css=_FLOATING_TOP_CSS,
            js=_FLOATING_TOP_JS,
            isolate_styles=False,
        )
    return _COMPONENT_RENDERER


def render_floating_scroll_top() -> None:
    """Mounts the floating back-to-top button once per page."""
    component = _get_floating_top_component()
    if component is None:
        return
    try:
        component(key=_MOUNT_KEY, data={"active": True}, height="content")
    except Exception as exc:
        logger.debug("Floating scroll-top button could not be mounted: %s", exc)
