"""Reines Google-OAuth-Login-Gate für die Streamlit Web-App (ohne App-Passwort)."""

from __future__ import annotations

import html
import time

import streamlit as st

from src.config.settings import AppSettings
from src.domain.exceptions import GoogleAuthError
from src.domain.models import GoogleAccountRecord
from src.security.google_oauth import GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository

_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_LOGIN_AUTH_URL_KEY = "ytbot_login_auth_url"
_LOGIN_AUTH_URL_TS_KEY = "ytbot_login_auth_url_ts"
_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"


def clear_google_login_session() -> None:
    """Meldet den Nutzer lokal in der Streamlit-Session ab."""
    for key in (_LOGGED_IN_ACCOUNT_KEY, _LOGIN_AUTH_URL_KEY, _LOGIN_AUTH_URL_TS_KEY):
        st.session_state.pop(key, None)


def enforce_google_authentication(
    settings: AppSettings,
    repository: SqlBotRepository,
) -> GoogleAccountRecord:
    """Erzwingt einen gültigen Google-OAuth-Login vor jedem Zugriff auf App-Daten."""
    logged_in_id = str(st.session_state.get(_LOGGED_IN_ACCOUNT_KEY) or "").strip()
    if logged_in_id:
        account = repository.get_google_account(logged_in_id)
        if account is not None and (
            not settings.allowed_google_emails
            or account.email.lower() in settings.allowed_google_emails
        ):
            return account
        clear_google_login_session()

    _, center_col, _ = st.columns([1, 2.2, 1])
    with center_col, st.container(border=True):
        st.subheader("🎬 YouTube-Upload-Bot")
        st.write(
            "Melde dich mit deinem autorisierten Google-Konto an, um Videos aus Google Fotos "
            "zu importieren, die Upload-Queue zu verwalten oder Shorts direkt hochzuladen."
        )

        if not settings.has_google_client_configured or not settings.has_oauth_encryption_configured:
            st.error(
                "Google OAuth ist noch nicht vollständig konfiguriert "
                "(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET oder OAUTH_ENCRYPTION_KEY fehlt)."
            )
            st.stop()

        redirect_uri = settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
        next_view = str(st.query_params.get("view") or "").strip()

        now_ts = time.monotonic()
        cached_url = str(st.session_state.get(_LOGIN_AUTH_URL_KEY) or "")
        cached_ts = float(st.session_state.get(_LOGIN_AUTH_URL_TS_KEY) or 0.0)
        if not cached_url.startswith("https://accounts.google.com/") or (now_ts - cached_ts) > 300:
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

        escaped_url = html.escape(cached_url, quote=True)
        st.markdown(
            f'<a href="{escaped_url}" target="_top" class="ytbot-link-primary">'
            "🔐 Mit Google anmelden</a>",
            unsafe_allow_html=True,
        )
        st.caption(
            "Der Zugang wird über die in Google Cloud freigegebenen Konten "
            "sowie optional über die erlaubten Login-E-Mails geschützt."
        )

    st.stop()
    raise RuntimeError("Unreachable after st.stop()")
