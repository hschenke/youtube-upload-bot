"""Streamlit Components v2 Bridge zum Lesen, Setzen & Löschen der Browser-Session."""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

from src.config.constants import WEB_SESSION_COOKIE_NAME, WEB_SESSION_TTL_SECONDS

logger = logging.getLogger(__name__)
_PENDING_COOKIE_OP_KEY = "ytbot_pending_cookie_sync"
_BROWSER_READ_STATE_KEY = "ytbot_browser_session_read"
_COOKIE_COMPONENT_NAME = "ytbot_cookie_bridge"
_COMPONENT_RENDERER: Any = None

_COOKIE_BRIDGE_JS = """
function readCookieValue(name) {
    const encodedName = encodeURIComponent(name) + "=";
    const parts = document.cookie ? document.cookie.split(";") : [];
    for (let i = 0; i < parts.length; i += 1) {
        const item = parts[i].trim();
        if (item.startsWith(encodedName)) {
            try {
                return decodeURIComponent(item.slice(encodedName.length));
            } catch (_err) {
                return item.slice(encodedName.length);
            }
        }
    }
    return "";
}

export default function(component) {
    const { data, state, setStateValue } = component;
    if (!data || !data.op || !data.name) return;
    const isHttps = window.location.protocol === "https:";
    const attrs = "; path=/; SameSite=Lax" + (isHttps ? "; Secure" : "");

    if (data.op === "set" && typeof data.value === "string" && data.value.length > 0) {
        try {
            window.localStorage.setItem(data.name, data.value);
        } catch (_err) {
            // Fallback auf Cookie wenn localStorage gesperrt ist
        }
        const maxAge = Number(data.maxAge) > 0 ? Math.floor(Number(data.maxAge)) : 2592000;
        document.cookie = encodeURIComponent(data.name) + "=" + encodeURIComponent(data.value) + "; max-age=" + maxAge + attrs;
    } else if (data.op === "delete") {
        try {
            window.localStorage.removeItem(data.name);
        } catch (_err) {
            // Ignorieren
        }
        document.cookie = encodeURIComponent(data.name) + "=; max-age=0; expires=Thu, 01 Jan 1970 00:00:00 GMT" + attrs;
    } else if (data.op === "read" && typeof setStateValue === "function") {
        let val = "";
        try {
            val = window.localStorage.getItem(data.name) || "";
        } catch (_err) {
            val = "";
        }
        if (!val) {
            val = readCookieValue(data.name) || "";
        }
        const prev = state && typeof state.token !== "undefined" ? state.token : null;
        if (prev !== val) {
            setStateValue("token", val);
        }
    }
}
"""
_COOKIE_BRIDGE_CSS = (
    ":host { display: block; width: 0; height: 0; overflow: hidden; margin: 0; padding: 0; }"
)


def _noop_callback() -> None:
    return None


def _get_cookie_component() -> Any:
    global _COMPONENT_RENDERER
    if _COMPONENT_RENDERER is None:
        _COMPONENT_RENDERER = st.components.v2.component(
            _COOKIE_COMPONENT_NAME,
            html="<span></span>",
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


def read_browser_storage_token() -> str | None:
    """Liest die verschlüsselte Session bidirektional aus `localStorage` / `document.cookie`."""
    try:
        renderer = _get_cookie_component()
        result = renderer(
            key=_BROWSER_READ_STATE_KEY,
            data={"op": "read", "name": WEB_SESSION_COOKIE_NAME},
            default={"token": None},
            on_token_change=_noop_callback,
        )
        if result is None:
            return None
        token_val = result.get("token")
        return str(token_val) if token_val is not None else None
    except Exception as exc:
        logger.debug("Browser-Storage konnte nicht gelesen werden: %s", exc)
        return None


def clear_browser_read_state() -> None:
    """Setzt den gelesenen Component-State beim Logout zurück."""
    st.session_state.pop(_BROWSER_READ_STATE_KEY, None)


def queue_cookie_set(
    token: str,
    max_age_seconds: int = WEB_SESSION_TTL_SECONDS,
) -> None:
    """Merkt das Schreiben der Session in `localStorage` & Cookie nach `st.rerun()` vor."""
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
    """Merkt das Löschen der Session aus `localStorage` & Browser-Cookie vor."""
    st.session_state[_PENDING_COOKIE_OP_KEY] = {
        "op": "delete",
        "name": WEB_SESSION_COOKIE_NAME,
        "value": "",
        "maxAge": 0,
    }


def flush_pending_cookie_sync() -> None:
    """Führt eine ausstehende Browser-Storage-Synchronisation im Client aus."""
    payload = st.session_state.pop(_PENDING_COOKIE_OP_KEY, None)
    if not isinstance(payload, dict):
        return
    try:
        renderer = _get_cookie_component()
        renderer(key="ytbot_cookie_sync", data=payload)
    except Exception as exc:
        logger.debug("Cookie-Sync konnte im aktuellen Kontext nicht gerendert werden: %s", exc)
