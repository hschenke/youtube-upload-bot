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
from src.ui.swr_cache import (
    get_process_ai_policy,
    get_process_ai_version,
    get_process_bootstrap,
    get_process_history,
    get_process_queue,
    get_process_resend_status,
    invalidate_all_process_caches,
    invalidate_process_ai_brain_policy,
    invalidate_process_ai_brain_version,
    invalidate_process_history,
    invalidate_process_queue,
    mark_swr_pending,
    store_process_ai_policy,
    store_process_ai_version,
    store_process_bootstrap,
    store_process_history,
    store_process_queue,
    store_process_resend_status,
    trigger_bootstrap_revalidation,
    trigger_history_revalidation,
    trigger_queue_revalidation,
)

_BOOTSTRAP_CACHE_KEY = "ytbot_cached_bootstrap_data"
_BOOTSTRAP_TS_KEY = "ytbot_cached_bootstrap_ts"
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
    invalidate_process_queue(account_id=account_id)
    if account_id is None:
        st.session_state.pop(_QUEUE_SNAPSHOT_CACHE_KEY, None)
        return
    cache = st.session_state.get(_QUEUE_SNAPSHOT_CACHE_KEY)
    if isinstance(cache, dict):
        cache.pop(account_id.strip(), None)


def invalidate_history_cache(account_id: str | None = None) -> None:
    """Invalidiert den Historien-Snapshot-Cache für ein Konto oder alle Konten."""
    invalidate_process_history(account_id=account_id)
    if account_id is None:
        st.session_state.pop(_HISTORY_SNAPSHOT_CACHE_KEY, None)
        return
    cache = st.session_state.get(_HISTORY_SNAPSHOT_CACHE_KEY)
    if isinstance(cache, dict):
        cache.pop(account_id.strip(), None)


def invalidate_ai_brain_policy_cache() -> None:
    """Invalidiert den gecachten AI-Brain-Policy-Status."""
    invalidate_process_ai_brain_policy()
    st.session_state.pop(_AI_BRAIN_POLICY_CACHE_KEY, None)


def invalidate_ai_brain_version_cache() -> None:
    """Invalidiert den gecachten AI-Brain-Versionsstatus."""
    invalidate_process_ai_brain_version()
    st.session_state.pop(_AI_BRAIN_VERSION_CACHE_KEY, None)


def invalidate_app_cache() -> None:
    """Leert den Session-Cache nach Einstellungs-, Profil- oder Kontowechseln."""
    invalidate_all_process_caches()
    for key in (
        _BOOTSTRAP_CACHE_KEY,
        _BOOTSTRAP_TS_KEY,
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


def get_cached_bootstrap_data(
    repository: SqlBotRepository,
    *,
    base_settings: AppSettings | None = None,
) -> tuple[dict[str, str], list[GoogleAccountRecord]]:
    """Lädt globale Settings und Konten gebündelt mit Session- und Prozess-SWR-Cache."""
    now_mono = time.monotonic()
    sess_data = st.session_state.get(_BOOTSTRAP_CACHE_KEY)
    sess_ts = st.session_state.get(_BOOTSTRAP_TS_KEY)
    cache_key = repository.cache_identity

    if isinstance(sess_data, tuple) and len(sess_data) == 2 and isinstance(sess_ts, (int, float)):
        if (now_mono - float(sess_ts)) < UI_DATA_CACHE_TTL_SECONDS:
            return sess_data
        if cache_key and base_settings is not None:
            if trigger_bootstrap_revalidation(cache_key, base_settings):
                mark_swr_pending(f"bootstrap:{cache_key}")
            return sess_data

    proc_entry = get_process_bootstrap(cache_key)
    if proc_entry is not None:
        stored_p, accounts_p, cached_ts = proc_entry
        result = (stored_p, accounts_p)
        st.session_state[_BOOTSTRAP_CACHE_KEY] = result
        st.session_state[_BOOTSTRAP_TS_KEY] = cached_ts
        st.session_state[_ACCOUNTS_CACHE_KEY] = accounts_p
        if (
            (now_mono - cached_ts) >= UI_DATA_CACHE_TTL_SECONDS
            and cache_key
            and base_settings is not None
            and trigger_bootstrap_revalidation(cache_key, base_settings)
        ):
            mark_swr_pending(f"bootstrap:{cache_key}")
        return result

    stored, accounts = repository.load_ui_bootstrap_data()
    result = (stored, accounts)
    st.session_state[_BOOTSTRAP_CACHE_KEY] = result
    st.session_state[_BOOTSTRAP_TS_KEY] = now_mono
    st.session_state[_ACCOUNTS_CACHE_KEY] = accounts
    store_process_bootstrap(cache_key, stored, accounts)
    return result


def get_cached_runtime_settings(
    base_settings: AppSettings,
    repository: SqlBotRepository,
    *,
    account_id: str | None = None,
    stored_settings: dict[str, str] | None = None,
    account_record: GoogleAccountRecord | None = None,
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

    loaded = repository.load_runtime_settings(
        base_settings,
        account_id=account_id,
        stored_settings=stored_settings,
        account_record=account_record,
    )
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


def peek_cached_queue_snapshot(
    repository: SqlBotRepository,
    account_id: str,
) -> tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]] | None:
    """Prüft Session- & Prozess-Cache für die Queue ohne DB-Zugriff."""
    clean_acct = (account_id or "").strip()
    cache_map = st.session_state.get(_QUEUE_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if isinstance(entry, tuple) and len(entry) == 2:
            return entry[1]
    proc = get_process_queue(repository.cache_identity, clean_acct)
    return proc[0] if proc is not None else None


def get_cached_queue_snapshot(
    repository: SqlBotRepository,
    account_id: str,
    *,
    base_settings: AppSettings | None = None,
) -> tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]]:
    """Lädt Queue, Failed & Skipped pro Konto mit Session- & Prozess-SWR-Cache."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_key = repository.cache_identity
    cache_map = st.session_state.get(_QUEUE_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[0], (int, float)):
            if (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS:
                return entry[1]
            if cache_key and base_settings is not None:
                if trigger_queue_revalidation(cache_key, clean_acct, base_settings):
                    mark_swr_pending(f"queue:{cache_key}:{clean_acct}")
                return entry[1]

    proc = get_process_queue(cache_key, clean_acct)
    if proc is not None:
        snapshot_p, cached_ts = proc
        new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
        new_map[clean_acct] = (cached_ts, snapshot_p)
        st.session_state[_QUEUE_SNAPSHOT_CACHE_KEY] = new_map
        if (
            (now_mono - cached_ts) >= UI_DATA_CACHE_TTL_SECONDS
            and cache_key
            and base_settings is not None
            and trigger_queue_revalidation(cache_key, clean_acct, base_settings)
        ):
            mark_swr_pending(f"queue:{cache_key}:{clean_acct}")
        return snapshot_p

    snapshot = repository.get_queue_snapshot(account_id=clean_acct)
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, snapshot)
    st.session_state[_QUEUE_SNAPSHOT_CACHE_KEY] = new_map
    store_process_queue(cache_key, clean_acct, snapshot)
    return snapshot


def peek_cached_history_snapshot(
    repository: SqlBotRepository,
    account_id: str,
) -> tuple[int, list[VideoQueueItem], list[UploadRunRecord]] | None:
    """Prüft Session- & Prozess-Cache für die Historie ohne DB-Zugriff."""
    clean_acct = (account_id or "").strip()
    cache_map = st.session_state.get(_HISTORY_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if isinstance(entry, tuple) and len(entry) == 2:
            return entry[1]
    proc = get_process_history(repository.cache_identity, clean_acct)
    return proc[0] if proc is not None else None


def get_cached_history_snapshot(
    repository: SqlBotRepository,
    account_id: str,
    *,
    base_settings: AppSettings | None = None,
) -> tuple[int, list[VideoQueueItem], list[UploadRunRecord]]:
    """Lädt Historien-Videos und letzte Läufe pro Konto mit Session- & Prozess-SWR-Cache."""
    clean_acct = (account_id or "").strip()
    now_mono = time.monotonic()
    cache_key = repository.cache_identity
    cache_map = st.session_state.get(_HISTORY_SNAPSHOT_CACHE_KEY)
    if isinstance(cache_map, dict):
        entry = cache_map.get(clean_acct)
        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[0], (int, float)):
            if (now_mono - float(entry[0])) < UI_DATA_CACHE_TTL_SECONDS:
                return entry[1]
            if cache_key and base_settings is not None:
                if trigger_history_revalidation(cache_key, clean_acct, base_settings):
                    mark_swr_pending(f"history:{cache_key}:{clean_acct}")
                return entry[1]

    proc = get_process_history(cache_key, clean_acct)
    if proc is not None:
        snapshot_p, cached_ts = proc
        new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
        new_map[clean_acct] = (cached_ts, snapshot_p)
        st.session_state[_HISTORY_SNAPSHOT_CACHE_KEY] = new_map
        if (
            (now_mono - cached_ts) >= UI_DATA_CACHE_TTL_SECONDS
            and cache_key
            and base_settings is not None
            and trigger_history_revalidation(cache_key, clean_acct, base_settings)
        ):
            mark_swr_pending(f"history:{cache_key}:{clean_acct}")
        return snapshot_p

    snapshot = repository.get_history_snapshot(
        account_id=clean_acct,
        uploaded_limit=HISTORY_UPLOADED_DISPLAY_LIMIT,
        runs_limit=30,
    )
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, snapshot)
    st.session_state[_HISTORY_SNAPSHOT_CACHE_KEY] = new_map
    store_process_history(cache_key, clean_acct, snapshot)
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

    cache_key = repository.cache_identity
    proc = get_process_resend_status(cache_key, clean_acct)
    if proc is not None and (now_mono - proc[1]) < UI_DATA_CACHE_TTL_SECONDS:
        status = proc[0]
        new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
        new_map[clean_acct] = (proc[1], status)
        st.session_state[_RESEND_KEY_STATUS_CACHE_KEY] = new_map
        return status

    status = repository.get_account_resend_key_status(
        clean_acct,
        base_settings,
        account_email=account_email,
    )
    new_map = dict(cache_map) if isinstance(cache_map, dict) else {}
    new_map[clean_acct] = (now_mono, status)
    st.session_state[_RESEND_KEY_STATUS_CACHE_KEY] = new_map
    store_process_resend_status(cache_key, clean_acct, status)
    return status


def peek_cached_ai_brain_policy(*, cache_key: str | None = None) -> tuple[Any, str, str, bool]:
    """Liest den gecachten AI-Brain-Verbindungsstatus ohne Netzwerkaufruf."""
    now_mono = time.monotonic()
    cached = st.session_state.get(_AI_BRAIN_POLICY_CACHE_KEY)
    if isinstance(cached, dict):
        ts = cached.get("ts")
        if isinstance(ts, (int, float)) and (now_mono - float(ts)) < AI_BRAIN_POLICY_CACHE_TTL_SECONDS:
            return (
                cached.get("policy"),
                str(cached.get("backend_name") or ""),
                str(cached.get("connect_error") or ""),
                True,
            )
        st.session_state.pop(_AI_BRAIN_POLICY_CACHE_KEY, None)
    proc = get_process_ai_policy(cache_key)
    if proc is not None and (now_mono - proc[3]) < AI_BRAIN_POLICY_CACHE_TTL_SECONDS:
        policy, backend_name, connect_error, cached_ts = proc
        st.session_state[_AI_BRAIN_POLICY_CACHE_KEY] = {
            "ts": cached_ts,
            "policy": policy,
            "backend_name": backend_name,
            "connect_error": connect_error,
        }
        return policy, str(backend_name or ""), str(connect_error or ""), True
    return None, "", "", False


def store_cached_ai_brain_policy(
    policy: Any,
    backend_name: str,
    connect_error: str,
    *,
    cache_key: str | None = None,
) -> None:
    """Speichert den AI-Brain-Verbindungsstatus für schnelle Folgereruns."""
    st.session_state[_AI_BRAIN_POLICY_CACHE_KEY] = {
        "ts": time.monotonic(),
        "policy": policy,
        "backend_name": backend_name,
        "connect_error": connect_error,
    }
    store_process_ai_policy(cache_key, policy, backend_name, connect_error)


def peek_cached_ai_brain_version_status(
    *,
    ttl_seconds: float = AI_BRAIN_VERSION_CACHE_TTL_SECONDS,
    cache_key: str | None = None,
) -> tuple[Any, bool]:
    """Liest den gecachten AI-Brain-Versionsstatus ohne Netzwerkaufruf."""
    now_mono = time.monotonic()
    cached = st.session_state.get(_AI_BRAIN_VERSION_CACHE_KEY)
    if isinstance(cached, dict):
        ts = cached.get("ts")
        if isinstance(ts, (int, float)) and (now_mono - float(ts)) < ttl_seconds:
            return cached.get("status"), True
        st.session_state.pop(_AI_BRAIN_VERSION_CACHE_KEY, None)
    proc = get_process_ai_version(cache_key)
    if proc is not None and (now_mono - proc[1]) < ttl_seconds:
        status, cached_ts = proc
        st.session_state[_AI_BRAIN_VERSION_CACHE_KEY] = {"ts": cached_ts, "status": status}
        return status, True
    return None, False


def store_cached_ai_brain_version_status(
    status: Any,
    *,
    cache_key: str | None = None,
) -> None:
    """Speichert den AI-Brain-Versionsstatus in `st.session_state` (~300s TTL)."""
    st.session_state[_AI_BRAIN_VERSION_CACHE_KEY] = {
        "ts": time.monotonic(),
        "status": status,
    }
    store_process_ai_version(cache_key, status)


def get_cached_ai_brain_version_status(
    fetcher: Callable[[], Any],
    *,
    ttl_seconds: float = AI_BRAIN_VERSION_CACHE_TTL_SECONDS,
    cache_key: str | None = None,
) -> Any:
    """Liefert den gecachten AI-Brain-Versionsstatus oder ruft `fetcher()` bei Miss auf."""
    cached, hit = peek_cached_ai_brain_version_status(
        ttl_seconds=ttl_seconds,
        cache_key=cache_key,
    )
    if hit:
        return cached
    status = fetcher()
    store_cached_ai_brain_version_status(status, cache_key=cache_key)
    return status


def peek_cached_youtube_views_swr(
    account_id: str,
    video_ids: Sequence[str],
) -> tuple[dict[str, int] | None, bool, bool]:
    """Prüft den 15-Minuten-View-Cache und liefert `(views, is_fresh, is_stale)`."""
    clean_acct = (account_id or "").strip()
    unique_ids = [vid.strip() for vid in video_ids if (vid or "").strip()]
    if not unique_ids:
        return {}, True, False

    now_mono = time.monotonic()
    resolved: dict[str, int] = {}
    has_stale = False
    with _VIEWS_CACHE_LOCK:
        for vid in unique_ids:
            entry = _YOUTUBE_VIEWS_CACHE.get((clean_acct, vid))
            if entry is None:
                return None, False, False
            views_val, expires_at = entry
            if now_mono >= expires_at:
                has_stale = True
            if views_val is not None:
                resolved[vid] = views_val
    if has_stale:
        return resolved, False, True
    return resolved, True, False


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
