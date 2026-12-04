"""Clientseitiges Busy-Overlay ("Grauschleier") während Queue-Mutationen & Umsortierungen."""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

logger = logging.getLogger(__name__)
_BUSY_OVERLAY_COMPONENT_NAME = "ytbot_busy_overlay"
_BUSY_OVERLAY_NONCE_KEY = "ytbot_busy_overlay_nonce"
_OVERLAY_RENDERER: Any = None

_BUSY_OVERLAY_KEY_PATTERN = (
    r"/\bst-key-(q_skipday_|q_unskip_|q_up_|q_dn_|q_del_|q_clear_all_confirm\b|q_req_|q_idel_)/"
)

_BUSY_OVERLAY_JS = f"""
const MUTATION_KEY_RE = {_BUSY_OVERLAY_KEY_PATTERN};
const OVERLAY_ID = "ytbot-busy-overlay";
const FAILSAFE_TIMEOUT_MS = 30000;

function clearTimers() {{
    if (window.__ytbotBusyFailsafeTimer) {{
        clearTimeout(window.__ytbotBusyFailsafeTimer);
        window.__ytbotBusyFailsafeTimer = null;
    }}
    if (window.__ytbotBusyHideTimer) {{
        clearTimeout(window.__ytbotBusyHideTimer);
        window.__ytbotBusyHideTimer = null;
    }}
}}

function showBusyOverlay() {{
    clearTimers();
    let overlay = document.getElementById(OVERLAY_ID);
    if (!overlay) {{
        overlay = document.createElement("div");
        overlay.id = OVERLAY_ID;
        overlay.setAttribute("aria-busy", "true");
        overlay.setAttribute("role", "status");
        const card = document.createElement("div");
        card.className = "ytbot-busy-card";
        const spinner = document.createElement("div");
        spinner.className = "ytbot-busy-spinner";
        const text = document.createElement("span");
        text.className = "ytbot-busy-text";
        text.textContent = "Wird aktualisiert\u2026";
        card.appendChild(spinner);
        card.appendChild(text);
        overlay.appendChild(card);
        document.body.appendChild(overlay);
    }} else {{
        overlay.classList.remove("ytbot-busy-hiding");
    }}
    window.__ytbotBusyFailsafeTimer = setTimeout(() => {{
        hideBusyOverlay(true);
    }}, FAILSAFE_TIMEOUT_MS);
}}

function hideBusyOverlay(immediate) {{
    if (window.__ytbotBusyFailsafeTimer) {{
        clearTimeout(window.__ytbotBusyFailsafeTimer);
        window.__ytbotBusyFailsafeTimer = null;
    }}
    const overlay = document.getElementById(OVERLAY_ID);
    if (!overlay) return;
    if (immediate) {{
        overlay.remove();
        return;
    }}
    overlay.classList.add("ytbot-busy-hiding");
    if (window.__ytbotBusyHideTimer) {{
        clearTimeout(window.__ytbotBusyHideTimer);
    }}
    window.__ytbotBusyHideTimer = setTimeout(() => {{
        const current = document.getElementById(OVERLAY_ID);
        if (current) current.remove();
        window.__ytbotBusyHideTimer = null;
    }}, 160);
}}

function bindClickListenerOnce() {{
    if (window.__ytbotBusyOverlayBound) return;
    window.__ytbotBusyOverlayBound = true;
    document.addEventListener(
        "click",
        (event) => {{
            const target = event.target;
            const btn = target && target.closest ? target.closest("button") : null;
            if (!btn || btn.disabled || btn.getAttribute("aria-disabled") === "true") {{
                return;
            }}
            const wrapper = btn.closest('[class*="st-key-q_"]');
            if (!wrapper || !MUTATION_KEY_RE.test(wrapper.className || "")) {{
                return;
            }}
            showBusyOverlay();
        }},
        true
    );
}}

export default function(component) {{
    bindClickListenerOnce();
    const data = component && component.data;
    if (!data || data.op !== "sync") return;
    if (data.nonce !== window.__ytbotLastReleaseNonce) {{
        window.__ytbotLastReleaseNonce = data.nonce;
        hideBusyOverlay(false);
    }}
}}
"""

_BUSY_OVERLAY_CSS = (
    ":host { display: block; width: 0; height: 0; overflow: hidden; margin: 0; padding: 0; }"
)


def _get_busy_overlay_component() -> Any:
    global _OVERLAY_RENDERER
    if _OVERLAY_RENDERER is None:
        _OVERLAY_RENDERER = st.components.v2.component(
            _BUSY_OVERLAY_COMPONENT_NAME,
            html="<span></span>",
            css=_BUSY_OVERLAY_CSS,
            js=_BUSY_OVERLAY_JS,
        )
    return _OVERLAY_RENDERER


def sync_busy_overlay() -> None:
    """Bindet den Queue-Klick-Schutz im Client und gibt ein aktives Overlay nach Rerun wieder frei."""
    nonce = int(st.session_state.get(_BUSY_OVERLAY_NONCE_KEY) or 0) + 1
    st.session_state[_BUSY_OVERLAY_NONCE_KEY] = nonce
    try:
        renderer = _get_busy_overlay_component()
        renderer(
            key="ytbot_busy_overlay_bridge",
            data={"op": "sync", "nonce": nonce},
        )
    except Exception as exc:
        logger.debug("Busy-Overlay konnte im aktuellen Kontext nicht gerendert werden: %s", exc)
