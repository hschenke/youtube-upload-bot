"""Session-State-Caching für schnelle Streamlit-Reruns ohne redundante Turso-Queries."""

from __future__ import annotations

import time

import streamlit as st

from src.config.settings import AppSettings
from src.domain.models import GoogleAccountRecord
from src.storage.repository import SqlBotRepository

_RUNTIME_SETTINGS_CACHE_KEY = "ytbot_cached_runtime_settings_map"
_RUNTIME_SETTINGS_TS_KEY = "ytbot_cached_runtime_settings_ts"
_RUNTIME_SETTINGS_TTL_SECONDS = 30.0
_ACCOUNTS_CACHE_KEY = "ytbot_cached_google_accounts"
_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_cached_active_account"
_HAS_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_has_cached_active_account"
_APP_VERSION_CACHE_KEY = "ytbot_cached_app_version"


def ensure_app_cache_version(app_version: str) -> None:
    """Invalidiert den Session-Cache automatisch nach einem Code-/Deploy-Update."""
    if st.session_state.get(_APP_VERSION_CACHE_KEY) != app_version:
        invalidate_app_cache()
        st.session_state[_APP_VERSION_CACHE_KEY] = app_version


def invalidate_app_cache() -> None:
    """Leert den Session-Cache nach Einstellungs-, Profil- oder Kontowechseln."""
    for key in (
        _RUNTIME_SETTINGS_CACHE_KEY,
        _RUNTIME_SETTINGS_TS_KEY,
        _ACCOUNTS_CACHE_KEY,
        _ACTIVE_ACCOUNT_CACHE_KEY,
        _HAS_ACTIVE_ACCOUNT_CACHE_KEY,
    ):
        st.session_state.pop(key, None)


def get_cached_runtime_settings(
    base_settings: AppSettings,
    repository: SqlBotRepository,
    *,
    account_id: str | None = None,
) -> AppSettings:
    """Lädt kontospezifische DB-Laufzeiteinstellungen mit kurzem TTL-Cache."""
    cache_key = (account_id or "").strip() or "__global__"
    now_mono = time.monotonic()
    cached_ts = st.session_state.get(_RUNTIME_SETTINGS_TS_KEY)
    cache_map = st.session_state.get(_RUNTIME_SETTINGS_CACHE_KEY)
    if (
        isinstance(cached_ts, (int, float))
        and (now_mono - float(cached_ts)) < _RUNTIME_SETTINGS_TTL_SECONDS
        and isinstance(cache_map, dict)
        and isinstance(cache_map.get(cache_key), AppSettings)
    ):
        return cache_map[cache_key]

    loaded = repository.load_runtime_settings(base_settings, account_id=account_id)
    new_map = (
        dict(cache_map)
        if isinstance(cache_map, dict)
        and isinstance(cached_ts, (int, float))
        and (now_mono - float(cached_ts)) < _RUNTIME_SETTINGS_TTL_SECONDS
        else {}
    )
    new_map[cache_key] = loaded
    st.session_state[_RUNTIME_SETTINGS_CACHE_KEY] = new_map
    st.session_state[_RUNTIME_SETTINGS_TS_KEY] = now_mono
    return loaded


def get_cached_google_accounts(repository: SqlBotRepository) -> list[GoogleAccountRecord]:
    """Lädt verbundene Google-Konten einmal pro Session."""
    cached = st.session_state.get(_ACCOUNTS_CACHE_KEY)
    if isinstance(cached, list):
        return cached
    accounts = repository.list_google_accounts()
    st.session_state[_ACCOUNTS_CACHE_KEY] = accounts
    return accounts


def get_cached_active_account(repository: SqlBotRepository) -> GoogleAccountRecord | None:
    """Lädt das aktive Google-Konto einmal pro Session."""
    if st.session_state.get(_HAS_ACTIVE_ACCOUNT_CACHE_KEY):
        return st.session_state.get(_ACTIVE_ACCOUNT_CACHE_KEY)
    account = repository.get_active_google_account()
    st.session_state[_ACTIVE_ACCOUNT_CACHE_KEY] = account
    st.session_state[_HAS_ACTIVE_ACCOUNT_CACHE_KEY] = True
    return account
