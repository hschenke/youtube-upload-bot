"""Session-State-Caching für schnelle Streamlit-Reruns ohne redundante Turso-Queries."""

from __future__ import annotations

import streamlit as st

from src.config.settings import AppSettings
from src.domain.models import GoogleAccountRecord
from src.storage.repository import SqlBotRepository

_RUNTIME_SETTINGS_CACHE_KEY = "ytbot_cached_runtime_settings"
_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_cached_active_account"
_HAS_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_has_cached_active_account"


def invalidate_app_cache() -> None:
    """Leert den Session-Cache nach Einstellungs-, Profil- oder Kontowechseln."""
    for key in (
        _RUNTIME_SETTINGS_CACHE_KEY,
        _ACTIVE_ACCOUNT_CACHE_KEY,
        _HAS_ACTIVE_ACCOUNT_CACHE_KEY,
    ):
        st.session_state.pop(key, None)


def get_cached_runtime_settings(
    base_settings: AppSettings,
    repository: SqlBotRepository,
) -> AppSettings:
    """Lädt DB-Laufzeiteinstellungen einmal pro Session statt bei jedem Widget-Klick."""
    cached = st.session_state.get(_RUNTIME_SETTINGS_CACHE_KEY)
    if isinstance(cached, AppSettings):
        return cached
    loaded = repository.load_runtime_settings(base_settings)
    st.session_state[_RUNTIME_SETTINGS_CACHE_KEY] = loaded
    return loaded


def get_cached_active_account(repository: SqlBotRepository) -> GoogleAccountRecord | None:
    """Lädt das aktive Google-Konto einmal pro Session."""
    if st.session_state.get(_HAS_ACTIVE_ACCOUNT_CACHE_KEY):
        return st.session_state.get(_ACTIVE_ACCOUNT_CACHE_KEY)
    account = repository.get_active_google_account()
    st.session_state[_ACTIVE_ACCOUNT_CACHE_KEY] = account
    st.session_state[_HAS_ACTIVE_ACCOUNT_CACHE_KEY] = True
    return account
