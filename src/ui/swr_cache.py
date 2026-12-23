"""Thread-safe process-level SWR caches, background warmup, and poller for Streamlit UI."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

import streamlit as st

from src.config.constants import (
    HISTORY_UPLOADED_DISPLAY_LIMIT,
    UI_SWR_POLL_INTERVAL_SECONDS,
    UI_WARMUP_DELAY_SECONDS,
)
from src.config.settings import AppSettings
from src.domain.models import GoogleAccountRecord, UploadRunRecord, VideoQueueItem
from src.storage.repository import create_repository

logger = logging.getLogger(__name__)

_SWR_PENDING_KEY = "ytbot_swr_pending_topics"
_LOCK = threading.Lock()
_REVALIDATING: set[str] = set()
_WARMED_KEYS: set[tuple[str, str, str]] = set()

_BOOTSTRAP_CACHE: dict[str, tuple[dict[str, str], list[GoogleAccountRecord], float]] = {}
_QUEUE_CACHE: dict[tuple[str, str], tuple[tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]], float]] = {}
_HISTORY_CACHE: dict[tuple[str, str], tuple[tuple[int, list[VideoQueueItem], list[UploadRunRecord]], float]] = {}
_RESEND_STATUS_CACHE: dict[tuple[str, str], tuple[str, float]] = {}
_AI_POLICY_CACHE: dict[str, tuple[Any, str, str, float]] = {}
_AI_VERSION_CACHE: dict[str, tuple[Any, float]] = {}


def _process_cache_enabled(*, allow_in_tests: bool = False) -> bool:
    return allow_in_tests or not bool(os.getenv("PYTEST_CURRENT_TEST"))


def _get_entry(store: dict[Any, Any], key: Any, *, allow_in_tests: bool = False) -> Any | None:
    if not key or not _process_cache_enabled(allow_in_tests=allow_in_tests):
        return None
    with _LOCK:
        return store.get(key)


def _set_entry(store: dict[Any, Any], key: Any, value: Any, *, allow_in_tests: bool = False) -> None:
    if not key or not _process_cache_enabled(allow_in_tests=allow_in_tests):
        return
    with _LOCK:
        store[key] = value


def get_process_bootstrap(cache_key: str | None, *, allow_in_tests: bool = False) -> tuple[dict[str, str], list[GoogleAccountRecord], float] | None:
    return _get_entry(_BOOTSTRAP_CACHE, cache_key, allow_in_tests=allow_in_tests)


def store_process_bootstrap(cache_key: str | None, stored: dict[str, str], accounts: list[GoogleAccountRecord], *, allow_in_tests: bool = False) -> None:
    _set_entry(_BOOTSTRAP_CACHE, cache_key, (dict(stored), list(accounts), time.monotonic()), allow_in_tests=allow_in_tests)


def get_process_queue(cache_key: str | None, account_id: str, *, allow_in_tests: bool = False) -> tuple[tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]], float] | None:
    return _get_entry(_QUEUE_CACHE, (cache_key, account_id.strip()) if cache_key else None, allow_in_tests=allow_in_tests)


def store_process_queue(cache_key: str | None, account_id: str, snapshot: tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]], *, allow_in_tests: bool = False) -> None:
    _set_entry(_QUEUE_CACHE, (cache_key, account_id.strip()) if cache_key else None, (snapshot, time.monotonic()), allow_in_tests=allow_in_tests)


def get_process_history(cache_key: str | None, account_id: str, *, allow_in_tests: bool = False) -> tuple[tuple[int, list[VideoQueueItem], list[UploadRunRecord]], float] | None:
    return _get_entry(_HISTORY_CACHE, (cache_key, account_id.strip()) if cache_key else None, allow_in_tests=allow_in_tests)


def store_process_history(cache_key: str | None, account_id: str, snapshot: tuple[int, list[VideoQueueItem], list[UploadRunRecord]], *, allow_in_tests: bool = False) -> None:
    _set_entry(_HISTORY_CACHE, (cache_key, account_id.strip()) if cache_key else None, (snapshot, time.monotonic()), allow_in_tests=allow_in_tests)


def get_process_resend_status(cache_key: str | None, account_id: str, *, allow_in_tests: bool = False) -> tuple[str, float] | None:
    return _get_entry(_RESEND_STATUS_CACHE, (cache_key, account_id.strip()) if cache_key else None, allow_in_tests=allow_in_tests)


def store_process_resend_status(cache_key: str | None, account_id: str, status: str, *, allow_in_tests: bool = False) -> None:
    _set_entry(_RESEND_STATUS_CACHE, (cache_key, account_id.strip()) if cache_key else None, (status, time.monotonic()), allow_in_tests=allow_in_tests)


def get_process_ai_policy(cache_key: str | None, *, allow_in_tests: bool = False) -> tuple[Any, str, str, float] | None:
    return _get_entry(_AI_POLICY_CACHE, cache_key, allow_in_tests=allow_in_tests)


def store_process_ai_policy(cache_key: str | None, policy: Any, backend_name: str, connect_error: str, *, allow_in_tests: bool = False) -> None:
    _set_entry(_AI_POLICY_CACHE, cache_key, (policy, backend_name, connect_error, time.monotonic()), allow_in_tests=allow_in_tests)


def get_process_ai_version(cache_key: str | None, *, allow_in_tests: bool = False) -> tuple[Any, float] | None:
    return _get_entry(_AI_VERSION_CACHE, cache_key, allow_in_tests=allow_in_tests)


def store_process_ai_version(cache_key: str | None, status: Any, *, allow_in_tests: bool = False) -> None:
    _set_entry(_AI_VERSION_CACHE, cache_key, (status, time.monotonic()), allow_in_tests=allow_in_tests)


def _clear_by_prefix(store: dict[Any, Any], cache_key: str | None, account_id: str | None = None) -> None:
    with _LOCK:
        if cache_key is None and account_id is None:
            store.clear()
            return
        clean_acct = account_id.strip() if account_id is not None else None
        stale = [k for k in store if isinstance(k, tuple) and (cache_key is None or k[0] == cache_key) and (clean_acct is None or k[1] == clean_acct)]
        for k in stale:
            store.pop(k, None)


def invalidate_process_queue(cache_key: str | None = None, account_id: str | None = None) -> None:
    _clear_by_prefix(_QUEUE_CACHE, cache_key, account_id)


def invalidate_process_history(cache_key: str | None = None, account_id: str | None = None) -> None:
    _clear_by_prefix(_HISTORY_CACHE, cache_key, account_id)


def invalidate_process_ai_brain_policy(cache_key: str | None = None) -> None:
    with _LOCK:
        if cache_key:
            _AI_POLICY_CACHE.pop(cache_key, None)
        else:
            _AI_POLICY_CACHE.clear()


def invalidate_process_ai_brain_version(cache_key: str | None = None) -> None:
    with _LOCK:
        if cache_key:
            _AI_VERSION_CACHE.pop(cache_key, None)
        else:
            _AI_VERSION_CACHE.clear()


def invalidate_all_process_caches(cache_key: str | None = None) -> None:
    with _LOCK:
        if cache_key:
            _BOOTSTRAP_CACHE.pop(cache_key, None)
            _AI_POLICY_CACHE.pop(cache_key, None)
            _AI_VERSION_CACHE.pop(cache_key, None)
        else:
            _BOOTSTRAP_CACHE.clear()
            _AI_POLICY_CACHE.clear()
            _AI_VERSION_CACHE.clear()
    _clear_by_prefix(_QUEUE_CACHE, cache_key)
    _clear_by_prefix(_HISTORY_CACHE, cache_key)
    _clear_by_prefix(_RESEND_STATUS_CACHE, cache_key)


def _spawn_revalidation(topic: str, worker: Callable[[], None]) -> bool:
    if not _process_cache_enabled():
        return False
    with _LOCK:
        if topic in _REVALIDATING:
            return False
        _REVALIDATING.add(topic)

    def _run() -> None:
        try:
            worker()
        except Exception as exc:
            logger.debug("SWR background refresh '%s' failed: %s", topic, exc)
        finally:
            with _LOCK:
                _REVALIDATING.discard(topic)

    threading.Thread(target=_run, name=f"ytbot-swr-{topic[:24]}", daemon=True).start()
    return True


def _with_repo(base_settings: AppSettings, fn: Callable[[Any], None]) -> None:
    repo = create_repository(base_settings, initialize=False)
    try:
        fn(repo)
    finally:
        repo.close()


def trigger_bootstrap_revalidation(cache_key: str, base_settings: AppSettings) -> bool:
    return _spawn_revalidation(
        f"bootstrap:{cache_key}",
        lambda: _with_repo(base_settings, lambda r: store_process_bootstrap(cache_key, *r.load_ui_bootstrap_data())),
    )


def trigger_queue_revalidation(cache_key: str, account_id: str, base_settings: AppSettings) -> bool:
    clean_acct = account_id.strip()
    return _spawn_revalidation(
        f"queue:{cache_key}:{clean_acct}",
        lambda: _with_repo(base_settings, lambda r: store_process_queue(cache_key, clean_acct, r.get_queue_snapshot(account_id=clean_acct))),
    )


def trigger_history_revalidation(cache_key: str, account_id: str, base_settings: AppSettings) -> bool:
    clean_acct = account_id.strip()
    return _spawn_revalidation(
        f"history:{cache_key}:{clean_acct}",
        lambda: _with_repo(base_settings, lambda r: store_process_history(cache_key, clean_acct, r.get_history_snapshot(account_id=clean_acct, uploaded_limit=HISTORY_UPLOADED_DISPLAY_LIMIT, runs_limit=30))),
    )


def trigger_ai_brain_revalidation(cache_key: str, fetch_policy_fn: Callable[[], tuple[Any, str, str]], fetch_version_fn: Callable[[], Any] | None = None) -> bool:
    def _work() -> None:
        policy, backend, err = fetch_policy_fn()
        store_process_ai_policy(cache_key, policy, backend, err)
        if fetch_version_fn is not None:
            ver = fetch_version_fn()
            if ver is not None:
                store_process_ai_version(cache_key, ver)

    return _spawn_revalidation(f"aibrain:{cache_key}", _work)


def trigger_youtube_views_revalidation(account_id: str, video_ids: Sequence[str], base_settings: AppSettings) -> bool:
    from src.integrations.youtube_uploader import YouTubeUploaderClient
    from src.security.google_oauth import GoogleOAuthCredentialProvider
    from src.ui.state import store_cached_youtube_views

    clean_acct = account_id.strip()
    clean_ids = [vid.strip() for vid in video_ids if (vid or "").strip()]
    if not clean_acct or not clean_ids:
        return False

    def _work() -> None:
        repo = create_repository(base_settings, initialize=False)
        try:
            creds = GoogleOAuthCredentialProvider(base_settings, repository=repo, account_id=clean_acct)
            views = YouTubeUploaderClient(creds).get_video_view_counts(clean_ids)
            store_cached_youtube_views(clean_acct, clean_ids, views, is_error=False)
        except Exception as exc:
            logger.debug("Background YouTube views refresh failed: %s", exc)
            store_cached_youtube_views(clean_acct, clean_ids, {}, is_error=True)
        finally:
            repo.close()

    return _spawn_revalidation(f"views:{clean_acct}", _work)


def trigger_background_page_warmup(base_settings: AppSettings, cache_key: str | None, account_id: str, app_version: str) -> None:
    """Quietly pre-warms queue, history, resend, AI-Brain, and views once per process."""
    if not cache_key or not account_id.strip() or not _process_cache_enabled():
        return
    clean_acct = account_id.strip()
    warm_key = (cache_key, clean_acct, app_version)
    with _LOCK:
        if warm_key in _WARMED_KEYS:
            return
        _WARMED_KEYS.add(warm_key)

    def _warm() -> None:
        time.sleep(UI_WARMUP_DELAY_SECONDS)
        recent_vids: list[str] = []
        repo = create_repository(base_settings, initialize=False)
        try:
            if get_process_queue(cache_key, clean_acct) is None:
                store_process_queue(cache_key, clean_acct, repo.get_queue_snapshot(account_id=clean_acct))
            if get_process_history(cache_key, clean_acct) is None:
                hist = repo.get_history_snapshot(account_id=clean_acct, uploaded_limit=HISTORY_UPLOADED_DISPLAY_LIMIT, runs_limit=30)
                store_process_history(cache_key, clean_acct, hist)
                recent_vids = [v.youtube_video_id.strip() for v in hist[1] if (v.youtube_video_id or "").strip()]
            if get_process_resend_status(cache_key, clean_acct) is None:
                store_process_resend_status(cache_key, clean_acct, repo.get_account_resend_key_status(clean_acct, base_settings))
        except Exception as exc:
            logger.debug("DB page warmup skipped: %s", exc)
        finally:
            repo.close()
        _warm_ai_brain(cache_key)
        if recent_vids:
            trigger_youtube_views_revalidation(clean_acct, recent_vids, base_settings)

    threading.Thread(target=_warm, name="ytbot-page-warmup", daemon=True).start()


def _warm_ai_brain(cache_key: str) -> None:
    try:
        from src.ai.brain_profile import register_app_profile_once, resolve_version_info_from_brain
        from src.ai.metadata_generator import is_ai_brain_configured
        from src.config.constants import AI_BRAIN_CALLER_NAME

        if not is_ai_brain_configured() or (get_process_ai_policy(cache_key) and get_process_ai_version(cache_key)):
            return
        import ai_brain

        with ai_brain.connect(caller=AI_BRAIN_CALLER_NAME) as brain:
            register_app_profile_once(brain, caller=AI_BRAIN_CALLER_NAME, brain_module=ai_brain)
            store_process_ai_version(cache_key, resolve_version_info_from_brain(brain, brain_module=ai_brain))
            store_process_ai_policy(cache_key, brain.get_app_policy(), str(getattr(brain, "backend_name", "") or "Cloud"), "")
    except Exception as exc:
        logger.debug("AI-Brain warmup skipped: %s", exc)


def mark_swr_pending(topic_key: str) -> None:
    pending = st.session_state.get(_SWR_PENDING_KEY)
    updated = set(pending) if isinstance(pending, (set, list, tuple)) else set()
    updated.add(topic_key)
    st.session_state[_SWR_PENDING_KEY] = updated


def _has_active_revalidation(topics: set[str]) -> bool:
    with _LOCK:
        return any(topic in _REVALIDATING for topic in topics)


def _evict_session_for_topics(topics: set[str]) -> None:
    from src.ui import state

    for topic in topics:
        if topic.startswith("queue:"):
            state.st.session_state.pop(state._QUEUE_SNAPSHOT_CACHE_KEY, None)
        elif topic.startswith("history:"):
            state.st.session_state.pop(state._HISTORY_SNAPSHOT_CACHE_KEY, None)
        elif topic.startswith("bootstrap:"):
            state.st.session_state.pop(state._BOOTSTRAP_CACHE_KEY, None)
            state.st.session_state.pop(state._RUNTIME_SETTINGS_CACHE_KEY, None)
            state.st.session_state.pop(state._ACCOUNTS_CACHE_KEY, None)
        elif topic.startswith("aibrain:"):
            state.st.session_state.pop(state._AI_BRAIN_POLICY_CACHE_KEY, None)
            state.st.session_state.pop(state._AI_BRAIN_VERSION_CACHE_KEY, None)


@st.fragment(run_every=UI_SWR_POLL_INTERVAL_SECONDS)
def _swr_poller_fragment() -> None:
    raw = st.session_state.get(_SWR_PENDING_KEY)
    topics = set(raw) if isinstance(raw, (set, list, tuple)) else set()
    if not topics or _has_active_revalidation(topics):
        return
    st.session_state.pop(_SWR_PENDING_KEY, None)
    _evict_session_for_topics(topics)
    st.rerun(scope="app")


def render_swr_poller() -> None:
    """Mounts a lightweight 2s poller only while a background SWR refresh is running."""
    raw = st.session_state.get(_SWR_PENDING_KEY)
    if isinstance(raw, (set, list, tuple)) and raw:
        _swr_poller_fragment()
