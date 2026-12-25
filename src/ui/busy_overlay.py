"""Clientseitiges Busy-Overlay, 500-MB-Batch-Schutz & Upload-Lock im Browser."""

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
const ALERT_ID = "ytbot-batch-limit-alert";
const LOCK_CLASS = "ytbot-upload-locking";
const FAILSAFE_TIMEOUT_MS = 30000;
const UPLOAD_LOCK_FAILSAFE_MS = 180000;
const MAX_LOCAL_BATCH_BYTES = 500 * 1024 * 1024;
const COUNTDOWN_REFRESH_MS = 15000;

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

function clearUploadLockTimer() {{
    if (window.__ytbotUploadLockTimer) {{
        clearTimeout(window.__ytbotUploadLockTimer);
        window.__ytbotUploadLockTimer = null;
    }}
}}

function setUploadLock(active) {{
    clearUploadLockTimer();
    if (!document.body) return;
    if (active) {{
        document.body.classList.add(LOCK_CLASS);
        window.__ytbotUploadLockTimer = setTimeout(() => {{
            if (document.body) document.body.classList.remove(LOCK_CLASS);
            window.__ytbotUploadLockTimer = null;
        }}, UPLOAD_LOCK_FAILSAFE_MS);
    }} else {{
        document.body.classList.remove(LOCK_CLASS);
    }}
}}

function removeBatchLimitAlert() {{
    if (window.__ytbotBatchAlertTimer) {{
        clearTimeout(window.__ytbotBatchAlertTimer);
        window.__ytbotBatchAlertTimer = null;
    }}
    const existing = document.getElementById(ALERT_ID);
    if (existing) existing.remove();
}}

function showBatchLimitAlert(totalBytes) {{
    removeBatchLimitAlert();
    const totalMb = (totalBytes / (1024 * 1024)).toFixed(1);
    const box = document.createElement("div");
    box.id = ALERT_ID;
    box.setAttribute("role", "alert");

    const msg = document.createElement("span");
    msg.textContent =
        "Auswahl zu groß (" +
        totalMb +
        " MB > 500 MB). Bitte kleinere Batches wählen oder Videos direkt in Google Drive hochladen.";

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "ytbot-batch-alert-close";
    closeBtn.setAttribute("aria-label", "Hinweis schließen");
    closeBtn.textContent = "✕";
    closeBtn.addEventListener("click", removeBatchLimitAlert);

    box.appendChild(msg);
    box.appendChild(closeBtn);
    document.body.appendChild(box);
    window.__ytbotBatchAlertTimer = setTimeout(removeBatchLimitAlert, 12000);
}}

function sumFileSizes(fileList) {{
    let total = 0;
    for (let i = 0; i < fileList.length; i += 1) {{
        total += Number(fileList[i] && fileList[i].size) || 0;
    }}
    return total;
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
    window.__ytbotShowBusyOverlay = showBusyOverlay;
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

function isQueueAutoUploader(el) {{
    return Boolean(el && el.closest && el.closest('[class*="st-key-ytbot_pc_files_"]'));
}}

function bindUploadGuardOnce() {{
    if (window.__ytbotUploadGuardBound) return;
    window.__ytbotUploadGuardBound = true;

    document.addEventListener(
        "change",
        (event) => {{
            const target = event.target;
            if (!target || !target.matches || !target.matches('input[type="file"]')) return;
            if (!target.closest('[data-testid="stFileUploader"]')) return;
            const files = target.files;
            if (!files || files.length === 0) return;
            const totalBytes = sumFileSizes(files);
            if (totalBytes > MAX_LOCAL_BATCH_BYTES) {{
                event.preventDefault();
                event.stopImmediatePropagation();
                target.value = "";
                showBatchLimitAlert(totalBytes);
                return;
            }}
            removeBatchLimitAlert();
            setUploadLock(isQueueAutoUploader(target));
        }},
        true
    );

    document.addEventListener(
        "drop",
        (event) => {{
            const target = event.target;
            const dropzone = target && target.closest ? target.closest('[data-testid="stFileUploaderDropzone"]') : null;
            if (!dropzone) return;
            const files = event.dataTransfer && event.dataTransfer.files;
            if (!files || files.length === 0) return;
            const totalBytes = sumFileSizes(files);
            if (totalBytes > MAX_LOCAL_BATCH_BYTES) {{
                event.preventDefault();
                event.stopImmediatePropagation();
                showBatchLimitAlert(totalBytes);
                return;
            }}
            removeBatchLimitAlert();
            setUploadLock(isQueueAutoUploader(dropzone));
        }},
        true
    );
}}

function formatCountdownText(targetMs) {{
    const deltaSec = Math.floor((targetMs - Date.now()) / 1000);
    if (deltaSec <= 0) {{
        return "(fällig)";
    }}
    const totalMins = Math.ceil(deltaSec / 60);
    const hours = Math.floor(totalMins / 60);
    const mins = totalMins % 60;
    return "(in " + String(hours).padStart(2, "0") + ":" + String(mins).padStart(2, "0") + ")";
}}

function updateUploadCountdowns() {{
    if (document.hidden) return;
    const nodes = document.querySelectorAll(".ytbot-upload-timer[data-ytbot-upload-ts]");
    const nowMs = Date.now();
    for (let i = 0; i < nodes.length; i += 1) {{
        const node = nodes[i];
        const targetMs = Number(node.getAttribute("data-ytbot-upload-ts"));
        if (!Number.isFinite(targetMs)) continue;
        const nextText = formatCountdownText(targetMs);
        if (node.textContent !== nextText) {{
            node.textContent = nextText;
        }}
        node.classList.toggle("ytbot-upload-timer--due", targetMs <= nowMs);
    }}
}}

function bindUploadCountdownOnce() {{
    if (window.__ytbotUploadCountdownBound) return;
    window.__ytbotUploadCountdownBound = true;
    setInterval(updateUploadCountdowns, COUNTDOWN_REFRESH_MS);
    document.addEventListener("visibilitychange", () => {{
        if (!document.hidden) {{
            updateUploadCountdowns();
        }}
    }});
}}

export default function(component) {{
    bindClickListenerOnce();
    bindUploadGuardOnce();
    bindUploadCountdownOnce();
    updateUploadCountdowns();
    const data = component && component.data;
    if (!data || data.op !== "sync") return;
    if (data.nonce !== window.__ytbotLastReleaseNonce) {{
        window.__ytbotLastReleaseNonce = data.nonce;
        setUploadLock(false);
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
    """Bindet Klick-Schutz & Upload-Guard im Client und gibt Sperren nach Rerun wieder frei."""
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
