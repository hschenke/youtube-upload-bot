"""Instant text-first navigation shell and accessible semantic loading skeletons."""

from __future__ import annotations

import contextlib
import html
import logging
from dataclasses import dataclass
from typing import Any

import streamlit as st

from src.ui.nav_transition_js import NAV_BRIDGE_CSS, NAV_BRIDGE_HTML, NAV_BRIDGE_JS

logger = logging.getLogger(__name__)

_NAV_COMPONENT_NAME = "ytbot_nav_transition_bridge"
_NAV_MOUNT_KEY = "ytbot_nav_transition_bridge"
_NAV_COMPONENT: Any = None


@dataclass(frozen=True)
class PageShellMeta:
    """Static heading metadata rendered instantly on top navigation clicks."""

    view_key: str
    nav_label: str
    title: str
    subtitle: str
    variant: str


PAGE_SHELL_META: dict[str, PageShellMeta] = {
    "queue": PageShellMeta(
        view_key="queue",
        nav_label="🎬 Queue",
        title="🎬 Queue",
        subtitle="Videos hinzufügen, Zeitplan prüfen und Uploads steuern.",
        variant="queue",
    ),
    "history": PageShellMeta(
        view_key="history",
        nav_label="📺 Historie",
        title="📺 Historie",
        subtitle="Hochgeladene Videos, Aufrufzahlen und letzte Bot-Läufe.",
        variant="history",
    ),
    "manage": PageShellMeta(
        view_key="manage",
        nav_label="🛠️ YT-Verwaltung",
        title="🛠️ YT-Verwaltung",
        subtitle="AI-Brain Free vs. Paid Vergleich ohne YouTube-Upload.",
        variant="manage",
    ),
    "settings": PageShellMeta(
        view_key="settings",
        nav_label="⚙️ Settings",
        title="⚙️ Settings",
        subtitle="Google-Konten, Upload-Zeitplan, AI-Brain und Resend-Key.",
        variant="settings",
    ),
}

_SKELETON_VARIANTS: dict[str, str] = {
    "queue": (
        '<div class="ytbot-sk-panel">'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div>'
        '<div class="ytbot-sk-btn"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--mid"></div></div>'
        '<div class="ytbot-sk-panel">'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div>'
        '<div class="ytbot-sk-btn-row">'
        '<div class="ytbot-sk-btn"></div><div class="ytbot-sk-btn"></div><div class="ytbot-sk-btn"></div>'
        "</div></div>"
        '<div class="ytbot-sk-row"><div class="ytbot-sk-thumb"></div>'
        '<div class="ytbot-sk-col"><div class="ytbot-sk-line ytbot-sk-line--mid"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div></div></div>'
    ),
    "queue_list": (
        '<div class="ytbot-sk-row"><div class="ytbot-sk-thumb"></div>'
        '<div class="ytbot-sk-col"><div class="ytbot-sk-line ytbot-sk-line--mid"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div></div></div>'
        '<div class="ytbot-sk-row"><div class="ytbot-sk-thumb"></div>'
        '<div class="ytbot-sk-col"><div class="ytbot-sk-line"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div></div></div>'
    ),
    "history": (
        '<div class="ytbot-sk-panel">'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div>'
        '<div class="ytbot-sk-row"><div class="ytbot-sk-thumb ytbot-sk-thumb--sm"></div>'
        '<div class="ytbot-sk-col"><div class="ytbot-sk-line ytbot-sk-line--mid"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div></div></div>'
        '<div class="ytbot-sk-row"><div class="ytbot-sk-thumb ytbot-sk-thumb--sm"></div>'
        '<div class="ytbot-sk-col"><div class="ytbot-sk-line"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div></div></div></div>'
        '<div class="ytbot-sk-panel"><div class="ytbot-sk-table-head"></div>'
        '<div class="ytbot-sk-line"></div><div class="ytbot-sk-line ytbot-sk-line--mid"></div></div>'
    ),
    "manage": (
        '<div class="ytbot-sk-panel">'
        '<div class="ytbot-sk-line ytbot-sk-line--mid"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div>'
        '<div class="ytbot-sk-btn"></div>'
        '<div class="ytbot-sk-btn"></div></div>'
    ),
    "settings": (
        '<div class="ytbot-sk-panel">'
        '<div class="ytbot-sk-line ytbot-sk-line--short"></div>'
        '<div class="ytbot-sk-line ytbot-sk-line--mid"></div>'
        '<div class="ytbot-sk-btn-row ytbot-sk-btn-row--2">'
        '<div class="ytbot-sk-btn"></div><div class="ytbot-sk-btn"></div></div>'
        '<div class="ytbot-sk-btn"></div></div>'
    ),
}


def render_page_skeleton_html(variant: str) -> str:
    """Returns accessible semantic skeleton markup with zero dynamic user input."""
    body = _SKELETON_VARIANTS.get(variant, _SKELETON_VARIANTS["settings"])
    return (
        '<p class="ytbot-sk-status" role="status"></p>'
        f'<section class="ytbot-sk-wrap" aria-busy="true" inert aria-hidden="true">{body}</section>'
    )


def render_page_marker(view_key: str) -> None:
    """Emits a hidden page-identity marker used to dismiss the instant transition shell."""
    safe_key = html.escape(view_key, quote=True)
    with contextlib.suppress(TypeError):
        st.html(
            f'<span class="ytbot-page-marker ytbot-page-marker--{safe_key}" data-page="{safe_key}" hidden></span>'
        )


def _build_bridge_payload(active_view: str) -> dict[str, Any]:
    return {
        "activeView": active_view,
        "meta": {
            key: {
                "title": meta.title,
                "subtitle": meta.subtitle,
                "variant": meta.variant,
            }
            for key, meta in PAGE_SHELL_META.items()
        },
        "labelToView": {meta.nav_label: key for key, meta in PAGE_SHELL_META.items()},
        "skeletons": dict(_SKELETON_VARIANTS),
    }


def _get_nav_bridge_component() -> Any:
    global _NAV_COMPONENT
    if _NAV_COMPONENT is None and hasattr(st, "components") and hasattr(st.components, "v2"):
        _NAV_COMPONENT = st.components.v2.component(
            _NAV_COMPONENT_NAME,
            html=NAV_BRIDGE_HTML,
            css=NAV_BRIDGE_CSS,
            js=NAV_BRIDGE_JS,
            isolate_styles=False,
        )
    return _NAV_COMPONENT


def render_nav_transition_bridge(active_view: str) -> None:
    """Mounts the idempotent Components v2 instant page-shell bridge."""
    component = _get_nav_bridge_component()
    if component is None:
        return
    try:
        component(
            key=_NAV_MOUNT_KEY,
            data=_build_bridge_payload(active_view),
            height="content",
        )
    except Exception as exc:
        logger.debug("Nav transition bridge could not be mounted: %s", exc)
