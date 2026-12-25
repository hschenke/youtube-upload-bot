"""Haupt-Controller der Streamlit Web-App (Top-Bar-Navigation, Account-Switcher & Cookies)."""

from __future__ import annotations

import streamlit as st

from src.__version__ import __version__
from src.ai.metadata_generator import (
    AIBrainVersionInfo,
    fetch_ai_brain_version_status,
    is_ai_brain_configured,
)
from src.config.settings import AppSettings, load_app_settings
from src.domain.exceptions import BotError, GoogleAuthError
from src.domain.models import GoogleAccountRecord
from src.security.google_oauth import GoogleWebOAuthFlow
from src.security.token_expiry import (
    evaluate_token_expiry,
    format_expiry_timestamp_local,
    format_remaining_duration_de,
)
from src.security.web_session import issue_web_session_cookie
from src.storage.repository import SqlBotRepository, create_repository
from src.ui.auth_view import clear_google_login_session, enforce_google_authentication
from src.ui.busy_overlay import sync_busy_overlay
from src.ui.cookie_bridge import flush_pending_cookie_sync, queue_cookie_set
from src.ui.floating_top import render_floating_scroll_top
from src.ui.nav_transition import render_nav_transition_bridge, render_page_marker
from src.ui.state import (
    ensure_app_cache_version,
    get_cached_ai_brain_version_status,
    get_cached_bootstrap_data,
    get_cached_google_accounts,
    get_cached_runtime_settings,
    invalidate_app_cache,
    peek_cached_ai_brain_version_status,
)
from src.ui.styles import inject_global_styles
from src.ui.swr_cache import render_swr_poller, trigger_background_page_warmup
from src.ui.views.history_view import render_history_view
from src.ui.views.queue_view import render_queue_view
from src.ui.views.settings_view import render_settings_view
from src.ui.views.test_mode_view import render_test_mode_view

_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"
_JUST_LOGGED_OUT_KEY = "ytbot_just_logged_out"
_OAUTH_FLASH_KEY = "ytbot_oauth_flash"
_OAUTH_NEXT_VIEW_KEY = "ytbot_oauth_next_view"
_LOGIN_AUTH_URL_KEY = "ytbot_login_auth_url"
_ACCOUNT_SWITCHER_KEY = "ytbot_account_switcher"
_LAST_SYNCED_ACCOUNT_KEY = "ytbot_last_synced_account_id"
_NAV_STATE_KEY = "ytbot_nav_tabs"
_LAST_NAV_PAGE_KEY = "ytbot_last_nav_page"
_LAST_QUERY_VIEW_KEY = "ytbot_last_query_view"
_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"

_NAV_PAGES = ("🎬 Queue", "📺 Historie", "🛠️ YT-Verwaltung", "⚙️ Settings")
_VIEW_TO_PAGE: dict[str, str] = {
    "queue": "🎬 Queue",
    "history": "📺 Historie",
    "manage": "🛠️ YT-Verwaltung",
    "test": "🛠️ YT-Verwaltung",
    "settings": "⚙️ Settings",
}
_PAGE_TO_VIEW: dict[str, str] = {
    "🎬 Queue": "queue",
    "📺 Historie": "history",
    "🛠️ YT-Verwaltung": "manage",
    "⚙️ Settings": "settings",
}


@st.cache_resource
def _get_shared_repository(base_settings: AppSettings, app_version: str) -> SqlBotRepository:
    """Hält die Datenbankverbindung (inkl. Turso Keep-Alive) pro App-Version warm."""
    _ = app_version
    return create_repository(base_settings)


def _resolve_fresh_repository(base_settings: AppSettings) -> SqlBotRepository:
    """Erkennt Hot-Reloaded Klasseninstanzen aus `@st.cache_resource` und erneuert sie sauber."""
    repository = _get_shared_repository(base_settings, __version__)
    if not isinstance(repository, SqlBotRepository):
        _get_shared_repository.clear()
        repository = _get_shared_repository(base_settings, __version__)
    return repository


def _format_account_option(account: GoogleAccountRecord) -> str:
    channel = (account.youtube_channel_title or "").strip()
    if channel:
        return f"📺 {channel} • {account.email}"
    return f"👤 {account.email}"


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
        st.session_state.pop(_JUST_LOGGED_OUT_KEY, None)
        st.session_state.pop(_LOGIN_AUTH_URL_KEY, None)
        st.session_state.pop("ytbot_queue_picker_session", None)

        session_id, cookie_token = issue_web_session_cookie(
            settings,
            repository,
            account.account_id,
        )
        st.session_state[_WEB_SESSION_ID_KEY] = session_id
        queue_cookie_set(cookie_token)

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


def _resolve_initial_nav_page() -> None:
    next_view = str(st.session_state.pop(_OAUTH_NEXT_VIEW_KEY, "") or "").strip().lower()
    query_view = str(st.query_params.get("view", "")).strip().lower()
    last_query_view = str(st.session_state.get(_LAST_QUERY_VIEW_KEY, "")).strip().lower()

    if next_view in _VIEW_TO_PAGE:
        page = _VIEW_TO_PAGE[next_view]
        desired_view = _PAGE_TO_VIEW[page]
        st.session_state[_NAV_STATE_KEY] = page
        if query_view != desired_view:
            st.query_params["view"] = desired_view
        st.session_state[_LAST_QUERY_VIEW_KEY] = desired_view
        return

    nav_missing = (
        _NAV_STATE_KEY not in st.session_state
        or st.session_state[_NAV_STATE_KEY] not in _NAV_PAGES
    )
    query_changed_externally = bool(query_view) and query_view != last_query_view
    if (nav_missing or query_changed_externally) and query_view in _VIEW_TO_PAGE:
        st.session_state[_NAV_STATE_KEY] = _VIEW_TO_PAGE[query_view]
    elif nav_missing:
        st.session_state[_NAV_STATE_KEY] = "🎬 Queue"


def _render_top_shell(
    global_settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> tuple[str, GoogleAccountRecord]:
    col_brand, col_switcher, col_logout = st.columns(
        [1.8, 2.5, 0.9],
        vertical_alignment="center",
    )
    col_brand.markdown(
        f'<div class="ytbot-brand">'
        f'<span class="ytbot-brand-mark" aria-hidden="true">▶</span>'
        f'<span>YouTube-Upload-Bot</span>'
        f'<span class="ytbot-ver">v{__version__}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    account_ids = [acc.account_id for acc in accounts] or [current_account.account_id]
    account_map = {acc.account_id: acc for acc in accounts}
    account_map.setdefault(current_account.account_id, current_account)

    switcher_val = st.session_state.get(_ACCOUNT_SWITCHER_KEY)
    last_synced = st.session_state.get(_LAST_SYNCED_ACCOUNT_KEY)
    if (
        switcher_val not in account_ids
        or last_synced != current_account.account_id
    ):
        st.session_state[_ACCOUNT_SWITCHER_KEY] = current_account.account_id
        st.session_state[_LAST_SYNCED_ACCOUNT_KEY] = current_account.account_id

    selected_account_id = col_switcher.selectbox(
        "Aktives Konto",
        options=account_ids,
        format_func=lambda aid: _format_account_option(account_map[aid]),
        label_visibility="collapsed",
        key=_ACCOUNT_SWITCHER_KEY,
    )
    logout_clicked = col_logout.button(
        "🚪 Abmelden",
        width="stretch",
        key="ytbot_top_logout_btn",
    )

    if logout_clicked:
        clear_google_login_session(repository, settings=global_settings)
        invalidate_app_cache()
        st.rerun()

    active_account = current_account
    if selected_account_id and selected_account_id != current_account.account_id:
        active_account = account_map[selected_account_id]
        st.session_state[_LOGGED_IN_ACCOUNT_KEY] = selected_account_id
        st.session_state[_LAST_SYNCED_ACCOUNT_KEY] = selected_account_id
        session_id = str(st.session_state.get(_WEB_SESSION_ID_KEY) or "").strip()
        if session_id:
            repository.update_web_session_account(session_id, selected_account_id)
        repository.set_active_google_account(selected_account_id)
        st.session_state.pop("ytbot_queue_picker_session", None)
        st.session_state.pop("ytbot_queue_confirm_clear_all", None)
        st.session_state.pop("ytbot_test_mode_state", None)

    _resolve_initial_nav_page()
    selected_page = st.segmented_control(
        "Navigation",
        options=list(_NAV_PAGES),
        selection_mode="single",
        required=True,
        label_visibility="collapsed",
        width="stretch",
        key=_NAV_STATE_KEY,
    )
    resolved_page = str(selected_page or "🎬 Queue")
    desired_view = _PAGE_TO_VIEW.get(resolved_page, "queue")
    if str(st.query_params.get("view", "")).strip().lower() != desired_view:
        st.query_params["view"] = desired_view
    st.session_state[_LAST_QUERY_VIEW_KEY] = desired_view
    return resolved_page, active_account


def _render_token_expiry_banner(
    global_settings: AppSettings,
    account_settings: AppSettings,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    """Zeigt über die volle Breite einen Hinweis, wenn ein Google-Refresh-Token bald abläuft."""
    ordered_accounts: list[GoogleAccountRecord] = [current_account]
    seen_ids = {current_account.account_id}
    for acc in accounts:
        if acc.account_id not in seen_ids:
            ordered_accounts.append(acc)
            seen_ids.add(acc.account_id)

    expired_lines: list[str] = []
    warning_lines: list[str] = []
    tz_name = account_settings.schedule_timezone
    for acc in ordered_accounts:
        status = evaluate_token_expiry(acc)
        if not (status.is_expired or status.is_expiring_soon) or status.expires_at_utc is None:
            continue
        label = (
            f"{acc.youtube_channel_title} ({acc.email})"
            if (acc.youtube_channel_title or "").strip()
            else acc.email
        )
        expires_str = format_expiry_timestamp_local(status.expires_at_utc, tz_name)
        if status.is_expired:
            expired_lines.append(f"**{label}** (abgelaufen am {expires_str})")
        else:
            remaining_str = format_remaining_duration_de(status.remaining_seconds or 0)
            warning_lines.append(f"**{label}** ({remaining_str}, bis {expires_str})")

    if not expired_lines and not warning_lines:
        return

    if expired_lines:
        st.error(
            "🚨 Google-Anmeldung abgelaufen – bitte neu verbinden, damit Uploads wieder laufen: "
            + " | ".join(expired_lines)
        )
    if warning_lines:
        st.warning(
            "⏰ Google-Anmeldung läuft bald ab – bitte rechtzeitig neu verbinden: "
            + " | ".join(warning_lines)
        )

    redirect_uri = global_settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
    try:
        auth_url = GoogleWebOAuthFlow(global_settings).build_stateless_authorization_url(
            redirect_uri=redirect_uri,
            next_view=str(st.query_params.get("view", "") or "queue"),
        )
        st.link_button(
            "🔗 Google-Konto jetzt neu verbinden",
            auth_url,
            type="primary",
            width="stretch",
        )
    except BotError:
        pass


def _resolve_ai_brain_version_status(cache_key: str | None = None) -> AIBrainVersionInfo | None:
    """Liest den gecachten AI-Brain-Versionsstatus nur bei konfiguriertem `AI_BRAIN_KEY`."""
    if not is_ai_brain_configured():
        return None
    return get_cached_ai_brain_version_status(
        fetch_ai_brain_version_status,
        cache_key=cache_key,
    )


def _render_ai_brain_version_warning(
    version_info: AIBrainVersionInfo | None,
    slot: object | None = None,
) -> None:
    """Zeigt bei veraltetem AI-Brain-Container einen vollbreiten Reboot-Hinweis."""
    if version_info is not None and version_info.warning:
        if slot is not None:
            slot.warning(version_info.warning)  # type: ignore[attr-defined]
        else:
            st.warning(version_info.warning)


def run_streamlit_app() -> None:
    """Initialisiert Seite, OAuth-Callback, Cookie-Login, Top-Navigation und Teilansicht."""
    st.set_page_config(
        page_title="YouTube-Upload-Bot",
        page_icon="🎬",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    inject_global_styles()

    base_settings = load_app_settings()
    ensure_app_cache_version(__version__)
    repository = _resolve_fresh_repository(base_settings)
    cache_key = repository.cache_identity
    stored_settings, bootstrap_accounts = get_cached_bootstrap_data(
        repository,
        base_settings=base_settings,
    )
    global_settings = get_cached_runtime_settings(
        base_settings,
        repository,
        stored_settings=stored_settings,
    )
    _handle_google_oauth_callback(global_settings, repository)

    flash = st.session_state.pop(_OAUTH_FLASH_KEY, None)
    if isinstance(flash, tuple) and len(flash) == 2:
        level, msg = flash
        if level == "toast":
            st.toast(msg, icon="✅")
        elif level == "info":
            st.info(msg)
        else:
            st.error(msg)

    current_account = enforce_google_authentication(global_settings, repository)
    flush_pending_cookie_sync()

    accounts = bootstrap_accounts or get_cached_google_accounts(repository) or [current_account]
    with st.container(key="ytbot_top_shell"):
        selected_page, current_account = _render_top_shell(
            global_settings,
            repository,
            current_account,
            accounts,
        )
    account_settings = get_cached_runtime_settings(
        base_settings,
        repository,
        account_id=current_account.account_id,
        stored_settings=stored_settings,
        account_record=current_account,
    )
    st.session_state[_LAST_NAV_PAGE_KEY] = selected_page
    active_view = _PAGE_TO_VIEW.get(selected_page, "queue")
    render_nav_transition_bridge(active_view)

    with st.container(key="ytbot_page_body"):
        _render_token_expiry_banner(global_settings, account_settings, current_account, accounts)

        ai_warning_slot = st.empty()
        cached_version, version_hit = (
            peek_cached_ai_brain_version_status(cache_key=cache_key)
            if is_ai_brain_configured()
            else (None, True)
        )
        if version_hit:
            _render_ai_brain_version_warning(cached_version, slot=ai_warning_slot)

        if selected_page == "🎬 Queue":
            render_queue_view(
                account_settings,
                repository,
                current_account,
                accounts,
                base_settings=base_settings,
            )
        elif selected_page == "📺 Historie":
            render_history_view(
                repository,
                current_account,
                tz_name=account_settings.schedule_timezone,
                settings=account_settings,
                base_settings=base_settings,
            )
        elif selected_page == "🛠️ YT-Verwaltung":
            render_test_mode_view(account_settings, repository, current_account)
        else:
            render_settings_view(
                account_settings,
                repository,
                current_account,
                accounts,
                base_settings=base_settings,
            )

        render_page_marker(active_view)

    # Text-first: AI-Brain-Versionsprüfung erst nach dem Hauptinhalt nachladen.
    if not version_hit:
        _render_ai_brain_version_warning(
            _resolve_ai_brain_version_status(cache_key=cache_key),
            slot=ai_warning_slot,
        )

    trigger_background_page_warmup(
        base_settings,
        cache_key,
        current_account.account_id,
        __version__,
    )
    render_swr_poller()
    render_floating_scroll_top()
    sync_busy_overlay()
