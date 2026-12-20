"""Session-State- & Prozess-Caching für schnelle Streamlit-Reruns ohne redundante API-/DB-Calls."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

import streamlit as st

from src.config.constants import (
    AI_BRAIN_POLICY_CACHE_TTL_SECONDS,
    AI_BRAIN_VERSION_CACHE_TTL_SECONDS,
    HISTORY_UPLOADED_DISPLAY_LIMIT,
    UI_DATA_CACHE_TTL_SECONDS,
    YOUTUBE_VIEWS_CACHE_TTL_SECONDS,
    YOUTUBE_VIEWS_ERROR_BACKOFF_SECONDS,
)
from src.config.settings import AppSettings
from src.domain.models import GoogleAccountRecord, UploadRunRecord, VideoQueueItem
from src.storage.repository import SqlBotRepository

_RUNTIME_SETTINGS_CACHE_KEY = "ytbot_cached_runtime_settings_map"
_RUNTIME_SETTINGS_TS_KEY = "ytbot_cached_runtime_settings_ts"
_RUNTIME_SETTINGS_TTL_SECONDS = UI_DATA_CACHE_TTL_SECONDS
_ACCOUNTS_CACHE_KEY = "ytbot_cached_google_accounts"
_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_cached_active_account"
_HAS_ACTIVE_ACCOUNT_CACHE_KEY = "ytbot_has_cached_active_account"
_APP_VERSION_CACHE_KEY = "ytbot_cached_app_version"

_QUEUE_SNAPSHOT_CACHE_KEY = "ytbot_cached_queue_snapshot_map"
_HISTORY_SNAPSHOT_CACHE_KEY = "ytbot_cached_history_snapshot_map"
_RESEND_KEY_FLAG_CACHE_KEY = "ytbot_cached_resend_key_flags"
_RESEND_KEY_STATUS_CACHE_KEY = "ytbot_cached_resend_key_status"
_AI_BRAIN_POLICY_CACHE_KEY = "ytbot_cached_ai_brain_policy"
_AI_BRAIN_VERSION_CACHE_KEY = "ytbot_cached_ai_brain_version_status"

_VIEWS_CACHE_LOCK = threading.Lock()
# Maps (account_id, video_id) -> (view_count_or_none, expires_at_mono)
_YOUTUBE_VIEWS_CACHE: dict[tuple[str, str], tuple[int | None, float]] = {}


def ensure_app_cache_version(app_version: str) -> None:
    """Invalidiert den Session-Cache automatisch nach einem Code-/Deploy-Update."""
    if st.session_state.get(_APP_VERSION_CACHE_KEY) != app_version:
        invalidate_app_cache()
        invalidate_youtube_views_cache()
        st.session_state[_APP_VERSION_CACHE_KEY] = app_version


def invalidate_queue_cache(account_id: str | None = None) -> None:
    """Invalidiert den Queue-Snapshot-Cache für ein Konto oder alle Konten."""
    if account_id is None:
        st.session_state.pop(_QUEUE_SNAPSHOT_CACHE_KEY, None)
        return
    cache = st.session_state.get(_QUEUE_SNAPSHOT_CACHE_KEY)
    if isinstance(cache, dict):
        cache.pop(account_id.strip(), None)


def invalidate_history_cache(account_id: str | None = None) -> None:
    """Invalidiert den Historien-Snapshot-Cache für ein Konto oder alle Konten."""
    if account_id is None:
        st.session_state.pop(_HISTORY_SNAPSHOT_CACHE_KEY, None)
        return
    cache = st.session_state.get(_HISTORY_SNAPSHOT_CACHE_KEY)
    if isinstance(cache, dict):
        cache.pop(account_id.strip(), None)


def invalidate_ai_brain_policy_cache() -> None:
    """Invalidiert den gecachten AI-Brain-Policy-Status."""
    st.session_state.pop(_AI_BRAIN_POLICY_CACHE_KEY, None)


def invalidate_ai_brain_version_cache() -> None:
    """Invalidiert den gecachten AI-Brain-Versionsstatus."""
    st.session_state.pop(_AI_BRAIN_VERSION_CACHE_KEY, None)


def invalidate_app_cache() -> None:
    """Leert den Session-Cache nach Einstellungs-, Profil- oder Kontowechseln."""
    for key in (
        _RUNTIME_SETTINGS_CACHE_KEY,
        _RUNTIME_SETTINGS_TS_KEY,
        _ACCOUNTS_CACHE_KEY,
        _ACTIVE_ACCOUNT_CACHE_KEY,
        _HAS_ACTIVE_ACCOUNT_CACHE_KEY,
        _QUEUE_SNAPSHOT_CACHE_KEY,
        _HISTORY_SNAPSHOT_CACHE_KEY,
        _RESEND_KEY_FLAG_CACHE_KEY,
        _RESEND_KEY_STATUS_CACHE_KEY,
        _AI_BRAIN_POLICY_CACHE_KEY,
        _AI_BRAIN_VERSION_CACHE_KEY,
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


def get_cached_queue_snapshot(
    repository: SqlBotRepository,
    account_id: str,
) -> tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]]:
    """Lädt Queue, Failed & Skipped pro Konto mit 60s TTL-Cache."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_map = st.session_state.get(_QUEUE_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if (
            isinstance(entry, tuple)
            and len(entry) == 2
            and isinstance(entry[0], (int, float))
            and (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS
        ):
            return entry[1]

    snapshot = repository.get_queue_snapshot(account_id=clean_acct)
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, snapshot)
    st.session_state[_QUEUE_SNAPSHOT_CACHE_KEY] = new_map
    return snapshot


def get_cached_history_snapshot(
    repository: SqlBotRepository,
    account_id: str,
) -> tuple[int, list[VideoQueueItem], list[UploadRunRecord]]:
    """Lädt Historien-Videos und letzte Läufe pro Konto mit 60s TTL-Cache."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_map = st.session_state.get(_HISTORY_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if (
            isinstance(entry, tuple)
            and len(entry) == 2
            and isinstance(entry[0], (int, float))
            and (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS
        ):
            return entry[1]

    snapshot = repository.get_history_snapshot(
        account_id=clean_acct,
        uploaded_limit=HISTORY_UPLOADED_DISPLAY_LIMIT,
        runs_limit=30,
    )
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, snapshot)
    st.session_state[_HISTORY_SNAPSHOT_CACHE_KEY] = new_map
    return snapshot


def get_cached_has_resend_key(repository: SqlBotRepository, account_id: str) -> bool:
    """Prüft gecacht, ob ein kontospezifischer Resend API-Key gespeichert ist."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_map = st.session_state.get(_RESEND_KEY_FLAG_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if (
            isinstance(entry, tuple)
            and len(entry) == 2
            and isinstance(entry[0], (int, float))
            and (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS
        ):
            return bool(entry[1])

    has_key = repository.has_account_resend_api_key(clean_acct)
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, has_key)
    st.session_state[_RESEND_KEY_FLAG_CACHE_KEY] = new_map
    return has_key


def get_cached_resend_key_status(
    repository: SqlBotRepository,
    account_id: str,
    base_settings: AppSettings,
    *,
    account_email: str = "",
) -> str:
    """Liefert gecacht die Quelle/Lesbarkeit des Resend API-Keys für ein Konto."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_map = st.session_state.get(_RESEND_KEY_STATUS_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if (
            isinstance(entry, tuple)
            and len(entry) == 2
            and isinstance(entry[0], (int, float))
            and (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS
        ):
            return str(entry[1])

    status = repository.get_account_resend_key_status(
        clean_acct,
        base_settings,
        account_email=account_email,
    )
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, status)
    st.session_state[_RESEND_KEY_STATUS_CACHE_KEY] = new_map
    return status


def peek_cached_ai_brain_policy() -> tuple[Any, str, str, bool]:
    """Liest den gecachten AI-Brain-Verbindungsstatus ohne Netzwerkaufruf."""
    cached = st.session_state.get(_AI_BRAIN_POLICY_CACHE_KEY)
    if not isinstance(cached, dict):
        return None, "", "", False
    ts = cached.get("ts")
    if not isinstance(ts, (int, float)) or (time.monotonic() - float(ts)) >= AI_BRAIN_POLICY_CACHE_TTL_SECONDS:
        st.session_state.pop(_AI_BRAIN_POLICY_CACHE_KEY, None)
        return None, "", "", False
    return (
        cached.get("policy"),
        str(cached.get("backend_name") or ""),
        str(cached.get("connect_error") or ""),
        True,
    )


def store_cached_ai_brain_policy(
    policy: Any,
    backend_name: str,
    connect_error: str,
) -> None:
    """Speichert den AI-Brain-Verbindungsstatus für schnelle Folgereruns."""
    st.session_state[_AI_BRAIN_POLICY_CACHE_KEY] = {
        "ts": time.monotonic(),
        "policy": policy,
        "backend_name": backend_name,
        "connect_error": connect_error,
    }


def peek_cached_ai_brain_version_status(
    *,
    ttl_seconds: float = AI_BRAIN_VERSION_CACHE_TTL_SECONDS,
) -> tuple[Any, bool]:
    """Liest den gecachten AI-Brain-Versionsstatus ohne Netzwerkaufruf."""
    cached = st.session_state.get(_AI_BRAIN_VERSION_CACHE_KEY)
    if not isinstance(cached, dict):
        return None, False
    ts = cached.get("ts")
    if not isinstance(ts, (int, float)) or (time.monotonic() - float(ts)) >= ttl_seconds:
        st.session_state.pop(_AI_BRAIN_VERSION_CACHE_KEY, None)
        return None, False
    return cached.get("status"), True


def store_cached_ai_brain_version_status(status: Any) -> None:
    """Speichert den AI-Brain-Versionsstatus in `st.session_state` (~300s TTL)."""
    st.session_state[_AI_BRAIN_VERSION_CACHE_KEY] = {
        "ts": time.monotonic(),
        "status": status,
    }


def get_cached_ai_brain_version_status(
    fetcher: Callable[[], Any],
    *,
    ttl_seconds: float = AI_BRAIN_VERSION_CACHE_TTL_SECONDS,
) -> Any:
    """Liefert den gecachten AI-Brain-Versionsstatus oder ruft `fetcher()` bei Miss auf."""
    cached, hit = peek_cached_ai_brain_version_status(ttl_seconds=ttl_seconds)
    if hit:
        return cached
    status = fetcher()
    store_cached_ai_brain_version_status(status)
    return status


def peek_cached_youtube_views(
    account_id: str,
    video_ids: Sequence[str],
) -> tuple[dict[str, int] | None, bool]:
    """Prüft den 15-Minuten-View-Cache ohne Netzwerkaufruf."""
    clean_acct = (account_id or "").strip()
    unique_ids = [vid.strip() for vid in video_ids if (vid or "").strip()]
    if not unique_ids:
        return {}, True

    now_mono = time.monotonic()
    resolved: dict[str, int] = {}
    with _VIEWS_CACHE_LOCK:
        for vid in unique_ids:
            entry = _YOUTUBE_VIEWS_CACHE.get((clean_acct, vid))
            if entry is None:
                return None, False
            views_val, expires_at = entry
            if now_mono >= expires_at:
                _YOUTUBE_VIEWS_CACHE.pop((clean_acct, vid), None)
                return None, False
            if views_val is not None:
                resolved[vid] = views_val
    return resolved, True


def store_cached_youtube_views(
    account_id: str,
    video_ids: Sequence[str],
    views: dict[str, int],
    *,
    is_error: bool = False,
) -> None:
    """Speichert YouTube-Aufrufzahlen für 15 Minuten (oder 60s Fehler-Backoff)."""
    clean_acct = (account_id or "").strip()
    unique_ids = [vid.strip() for vid in video_ids if (vid or "").strip()]
    if not unique_ids:
        return

    ttl = YOUTUBE_VIEWS_ERROR_BACKOFF_SECONDS if is_error else YOUTUBE_VIEWS_CACHE_TTL_SECONDS
    expires_at = time.monotonic() + ttl
    with _VIEWS_CACHE_LOCK:
        for vid in unique_ids:
            if is_error:
                existing = _YOUTUBE_VIEWS_CACHE.get((clean_acct, vid))
                if existing is not None and existing[0] is not None and time.monotonic() < existing[1]:
                    continue
                _YOUTUBE_VIEWS_CACHE[(clean_acct, vid)] = (None, expires_at)
            else:
                _YOUTUBE_VIEWS_CACHE[(clean_acct, vid)] = (views.get(vid), expires_at)


def invalidate_youtube_views_cache(account_id: str | None = None) -> None:
    """Leert den YouTube-View-Cache für ein Konto oder global."""
    with _VIEWS_CACHE_LOCK:
        if account_id is None:
            _YOUTUBE_VIEWS_CACHE.clear()
            return
        clean_acct = account_id.strip()
        stale_keys = [key for key in _YOUTUBE_VIEWS_CACHE if key[0] == clean_acct]
        for key in stale_keys:
            _YOUTUBE_VIEWS_CACHE.pop(key, None)
