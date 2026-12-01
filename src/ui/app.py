"""Haupt-Controller der Streamlit Web-App (reine Präsentationsschicht mit Resource-Caching)."""

from __future__ import annotations

import streamlit as st

from src.__version__ import __version__
from src.config.settings import AppSettings, load_app_settings
from src.domain.exceptions import GoogleAuthError
from src.security.google_oauth import GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository, create_repository
from src.ui.auth_view import clear_google_login_session, enforce_google_authentication
from src.ui.state import (
    get_cached_active_account,
    get_cached_runtime_settings,
    invalidate_app_cache,
)
from src.ui.styles import inject_global_styles
from src.ui.views.history_view import render_history_view
from src.ui.views.profiles_view import render_profiles_view
from src.ui.views.queue_view import render_queue_view
from src.ui.views.settings_view import render_settings_view
from src.ui.views.wizard_view import render_upload_wizard_view

_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_OAUTH_FLASH_KEY = "ytbot_oauth_flash"
_OAUTH_NEXT_VIEW_KEY = "ytbot_oauth_next_view"
_LOGIN_AUTH_URL_KEY = "ytbot_login_auth_url"


@st.cache_resource
def _get_shared_repository(base_settings: AppSettings) -> SqlBotRepository:
    """Hält die Datenbankverbindung (inkl. Turso Keep-Alive) pro Prozess warm."""
    return create_repository(base_settings)


def _handle_google_oauth_callback(settings: AppSettings, repository: SqlBotRepository) -> None:
    """Verarbeitet Google-OAuth-Redirects (`?code=...&state=...`) vor dem Login-Gate."""
    if "error" in st.query_params and "state" in st.query_params:
        err = str(st.query_params.get("error") or "access_denied")
        st.query_params.clear()
        st.session_state.pop(_LOGIN_AUTH_URL_KEY, None)
        st.session_state[_OAUTH_FLASH_KEY] = ("info", f"Google-Anmeldung abgebrochen ({err}).")
        st.rerun()

    code = str(st.query_params.get("code") or "").strip()
    state = str(st.query_params.get("state") or "").strip()
    if not code or not state:
        return

    try:
        account, next_view = GoogleWebOAuthFlow(settings).handle_callback(
            code=code,
            state=state,
            repository=repository,
        )
        invalidate_app_cache()
        st.session_state[_LOGGED_IN_ACCOUNT_KEY] = account.account_id
        st.session_state.pop(_LOGIN_AUTH_URL_KEY, None)
        if next_view:
            st.session_state[_OAUTH_NEXT_VIEW_KEY] = next_view
        st.session_state[_OAUTH_FLASH_KEY] = ("toast", f"Angemeldet als {account.email}")
    except GoogleAuthError as exc:
        st.session_state.pop(_LOGIN_AUTH_URL_KEY, None)
        msg = str(exc)
        if "abgelaufen" in msg.lower() or "bereits verwendet" in msg.lower():
            st.session_state[_OAUTH_FLASH_KEY] = (
                "info",
                "Anmeldelink abgelaufen – bitte einfach nochmal auf Anmelden klicken.",
            )
        else:
            st.session_state[_OAUTH_FLASH_KEY] = ("error", f"Google-Login fehlgeschlagen: {msg}")
    finally:
        st.query_params.clear()
    st.rerun()


def run_streamlit_app() -> None:
    """Initialisiert Seite, OAuth-Callback, Google-Login, Navigation und Teilansicht."""
    st.set_page_config(
        page_title="YouTube-Upload-Bot",
        page_icon="🎬",
        layout="wide",
    )
    inject_global_styles()

    base_settings = load_app_settings()
    repository = _get_shared_repository(base_settings)
    settings = get_cached_runtime_settings(base_settings, repository)
    _handle_google_oauth_callback(settings, repository)

    flash = st.session_state.pop(_OAUTH_FLASH_KEY, None)
    if isinstance(flash, tuple) and len(flash) == 2:
        level, msg = flash
        if level == "toast":
            st.toast(msg, icon="✅")
        elif level == "info":
            st.info(msg)
        else:
            st.error(msg)

    logged_in_account = enforce_google_authentication(settings, repository)
    active_account = get_cached_active_account(repository)

    with st.sidebar:
        st.title("🎬 YouTube-Upload-Bot")
        st.caption(f"v{__version__}")

        next_view = str(st.session_state.pop(_OAUTH_NEXT_VIEW_KEY, "") or "").strip()
        default_view = next_view or str(st.query_params.get("view", "")).strip()
        pages = [
            "🚀 Upload-Wizard",
            "🎬 Queue",
            "🎛️ Profile",
            "📺 Historie",
            "⚙️ Settings",
        ]
        default_idx = 3 if default_view == "history" else 0
        selected_page = st.radio("Navigation", options=pages, index=default_idx)

        st.divider()
        display_identity = (
            (active_account.youtube_channel_title or active_account.email)
            if active_account is not None
            else logged_in_account.email
        )
        st.caption(f"📺 **{display_identity}**")
        if st.button("🚪 Abmelden", use_container_width=True):
            clear_google_login_session()
            invalidate_app_cache()
            st.rerun()

    if selected_page == "🚀 Upload-Wizard":
        render_upload_wizard_view(settings, repository)
    elif selected_page == "🎬 Queue":
        render_queue_view(settings, repository)
    elif selected_page == "🎛️ Profile":
        render_profiles_view(settings, repository)
    elif selected_page == "📺 Historie":
        render_history_view(repository)
    else:
        render_settings_view(settings, repository)
