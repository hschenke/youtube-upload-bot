"""Minimalistisches Google-OAuth-Login-Gate mit 30-Tage-Browser-Session (`localStorage` + Cookie)."""

from __future__ import annotations

import time

import streamlit as st

from src.config.settings import AppSettings
from src.domain.exceptions import GoogleAuthError
from src.domain.models import GoogleAccountRecord
from src.security.google_oauth import GoogleWebOAuthFlow
from src.security.web_session import decrypt_web_session_id, resolve_web_session_cookie
from src.storage.repository import SqlBotRepository
from src.ui.cookie_bridge import (
    clear_browser_read_state,
    flush_pending_cookie_sync,
    queue_cookie_delete,
    read_browser_session_cookie,
    read_browser_storage_token,
)
from src.ui.state import get_cached_google_accounts

_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"
_JUST_LOGGED_OUT_KEY = "ytbot_just_logged_out"
_LOGIN_AUTH_URL_KEY = "ytbot_login_auth_url"
_LOGIN_AUTH_URL_TS_KEY = "ytbot_login_auth_url_ts"
_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_LOGIN_LINK_REFRESH_SECONDS = 600


def clear_google_login_session(
    repository: SqlBotRepository | None = None,
    *,
    settings: AppSettings | None = None,
) -> None:
    """Meldet den Nutzer lokal ab, widerruft die Server-Session und löscht Browser-Daten."""
    session_id = str(st.session_state.get(_WEB_SESSION_ID_KEY) or "").strip()
    if not session_id and settings is not None:
        raw_cookie = read_browser_session_cookie()
        decoded = decrypt_web_session_id(raw_cookie, settings)
        if decoded is not None:
            session_id = decoded[0]

    if repository is not None and session_id:
        repository.revoke_web_session(session_id)

    for key in (
        _LOGGED_IN_ACCOUNT_KEY,
        _WEB_SESSION_ID_KEY,
        _LOGIN_AUTH_URL_KEY,
        _LOGIN_AUTH_URL_TS_KEY,
        "ytbot_queue_picker_session",
    ):
        st.session_state.pop(key, None)

    clear_browser_read_state()
    st.session_state[_JUST_LOGGED_OUT_KEY] = True
    queue_cookie_delete()


def enforce_google_authentication(
    settings: AppSettings,
    repository: SqlBotRepository,
) -> GoogleAccountRecord:
    """Erzwingt eine gültige Session (Memory, `st.context.cookies` oder `localStorage`)."""
    logged_in_id = str(st.session_state.get(_LOGGED_IN_ACCOUNT_KEY) or "").strip()
    if logged_in_id:
        accounts = get_cached_google_accounts(repository)
        account = next((acc for acc in accounts if acc.account_id == logged_in_id), None)
        if account is None:
            account = repository.get_google_account(logged_in_id)
        if account is not None and (
            not settings.allowed_google_emails
            or account.email.lower() in settings.allowed_google_emails
        ):
            return account
        clear_google_login_session(repository, settings=settings)

    just_logged_out = bool(st.session_state.pop(_JUST_LOGGED_OUT_KEY, False))
    stored_token: str | None = None
    if not just_logged_out:
        raw_cookie = read_browser_session_cookie()
        if raw_cookie:
            resolved = resolve_web_session_cookie(raw_cookie, settings, repository)
            if resolved is not None:
                session_rec, account = resolved
                st.session_state[_LOGGED_IN_ACCOUNT_KEY] = account.account_id
                st.session_state[_WEB_SESSION_ID_KEY] = session_rec.session_id
                return account

        stored_token = read_browser_storage_token()
        if isinstance(stored_token, str) and stored_token.strip():
            resolved = resolve_web_session_cookie(stored_token, settings, repository)
            if resolved is not None:
                session_rec, account = resolved
                st.session_state[_LOGGED_IN_ACCOUNT_KEY] = account.account_id
                st.session_state[_WEB_SESSION_ID_KEY] = session_rec.session_id
                st.rerun()
            else:
                queue_cookie_delete()

    gate_key = (
        "ytbot_auth_login_gate"
        if (not just_logged_out and stored_token is None)
        else "ytbot_auth_login_ready"
    )
    _, center_col, _ = st.columns([1, 2.2, 1])
    with center_col, st.container(border=True, key=gate_key):
        st.subheader("🎬 YouTube-Upload-Bot")
        st.caption(
            "Multi-Account Creator Studio: Videos sammeln, per Drag & Drop sortieren "
            "und täglich automatisch auf YouTube veröffentlichen."
        )

        if not settings.has_google_client_configured or not settings.has_oauth_encryption_configured:
            st.error(
                "Google OAuth ist noch nicht vollständig konfiguriert "
                "(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET oder OAUTH_ENCRYPTION_KEY fehlt)."
            )
            flush_pending_cookie_sync()
            st.stop()

        redirect_uri = settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
        next_view = str(st.query_params.get("view") or "").strip()

        @st.fragment(run_every=_LOGIN_LINK_REFRESH_SECONDS)
        def _render_fresh_login_button() -> None:
            now_ts = time.monotonic()
            cached_url = str(st.session_state.get(_LOGIN_AUTH_URL_KEY) or "")
            cached_ts = float(st.session_state.get(_LOGIN_AUTH_URL_TS_KEY) or 0.0)
            if (
                not cached_url.startswith("https://accounts.google.com/")
                or (now_ts - cached_ts) >= _LOGIN_LINK_REFRESH_SECONDS
            ):
                try:
                    cached_url = GoogleWebOAuthFlow(settings).build_stateless_authorization_url(
                        redirect_uri=redirect_uri,
                        next_view=next_view,
                    )
                    st.session_state[_LOGIN_AUTH_URL_KEY] = cached_url
                    st.session_state[_LOGIN_AUTH_URL_TS_KEY] = now_ts
                except GoogleAuthError as exc:
                    st.error(f"Google-Login konnte nicht vorbereitet werden: {exc}")
                    st.stop()

            st.link_button(
                "🔐 Mit Google anmelden",
                cached_url,
                type="primary",
                width="stretch",
            )

        _render_fresh_login_button()

    flush_pending_cookie_sync()
    st.stop()
    raise RuntimeError("Unreachable after st.stop()")
