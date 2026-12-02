"""Streamlit Components v2 Bridge zum sicheren Lesen, Setzen und Löschen des Session-Cookies."""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

from src.config.constants import WEB_SESSION_COOKIE_NAME, WEB_SESSION_TTL_SECONDS

logger = logging.getLogger(__name__)
_PENDING_COOKIE_OP_KEY = "ytbot_pending_cookie_sync"
_COOKIE_COMPONENT_NAME = "ytbot_cookie_bridge"
_COMPONENT_RENDERER: Any = None

_COOKIE_BRIDGE_JS = """
export default function(component) {
    const { data } = component;
    if (!data || !data.op || !data.name) return;
    const isHttps = window.location.protocol === "https:";
    const attrs = "; path=/; SameSite=Lax" + (isHttps ? "; Secure" : "");
    if (data.op === "set" && typeof data.value === "string" && data.value.length > 0) {
        const maxAge = Number(data.maxAge) > 0 ? Math.floor(Number(data.maxAge)) : 2592000;
        document.cookie = encodeURIComponent(data.name) + "=" + encodeURIComponent(data.value) + "; max-age=" + maxAge + attrs;
    } else if (data.op === "delete") {
        document.cookie = encodeURIComponent(data.name) + "=; max-age=0; expires=Thu, 01 Jan 1970 00:00:00 GMT" + attrs;
    }
}
"""
_COOKIE_BRIDGE_CSS = (
    ":host { display: none !important; height: 0 !important; margin: 0 !important; padding: 0 !important; }"
)


def _get_cookie_component() -> Any:
    global _COMPONENT_RENDERER
    if _COMPONENT_RENDERER is None:
        _COMPONENT_RENDERER = st.components.v2.component(
            _COOKIE_COMPONENT_NAME,
            html="",
            css=_COOKIE_BRIDGE_CSS,
            js=_COOKIE_BRIDGE_JS,
        )
    return _COMPONENT_RENDERER


def read_browser_session_cookie() -> str:
    """Liest das verschlüsselte Session-Cookie nativ über `st.context.cookies`."""
    try:
        return str(st.context.cookies.get(WEB_SESSION_COOKIE_NAME) or "").strip()
    except Exception:
        return ""


def queue_cookie_set(
    token: str,
    max_age_seconds: int = WEB_SESSION_TTL_SECONDS,
) -> None:
    """Merkt das Schreiben des Session-Cookies für den nächsten Render nach `st.rerun()` vor."""
    clean = (token or "").strip()
    if not clean:
        return
    st.session_state[_PENDING_COOKIE_OP_KEY] = {
        "op": "set",
        "name": WEB_SESSION_COOKIE_NAME,
        "value": clean,
        "maxAge": int(max_age_seconds),
    }


def queue_cookie_delete() -> None:
    """Merkt das Löschen des Browser-Cookies beim Abmelden vor."""
    st.session_state[_PENDING_COOKIE_OP_KEY] = {
        "op": "delete",
        "name": WEB_SESSION_COOKIE_NAME,
        "value": "",
        "maxAge": 0,
    }


def flush_pending_cookie_sync() -> None:
    """Führt eine ausstehende Cookie-Synchronisation im Browser aus."""
    payload = st.session_state.pop(_PENDING_COOKIE_OP_KEY, None)
    if not isinstance(payload, dict):
        return
    try:
        renderer = _get_cookie_component()
        renderer(key="ytbot_cookie_sync", data=payload)
    except Exception as exc:
        logger.debug("Cookie-Sync konnte im aktuellen Kontext nicht gerendert werden: %s", exc)
