"""Tests for instant text-first page transitions, semantic skeletons, and SWR caches."""

from __future__ import annotations

from pathlib import Path

import pytest
from src.config.settings import load_app_settings
from src.domain.enums import RunStatus, TriggerSource
from src.domain.models import DriveVideoFile, GoogleAccountRecord, UploadRunRecord
from src.security.crypto import generate_encryption_key
from src.storage.repository import SqlBotRepository, create_repository
from src.storage.sqlite_executor import SqliteExecutor
from src.storage.turso_executor import TursoExecutor
from src.ui import app as ui_app
from src.ui import swr_cache
from src.ui.nav_transition import (
    PAGE_SHELL_META,
    _build_bridge_payload,
    render_page_skeleton_html,
)
from src.ui.nav_transition_js import NAV_BRIDGE_JS
from src.ui.styles import _APP_CSS
from streamlit.testing.v1 import AppTest


def test_nav_transition_shell_metadata_skeleton_and_modern_css(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui import nav_transition

    emitted_html: list[str] = []
    monkeypatch.setattr(nav_transition.st, "html", lambda body: emitted_html.append(str(body)))
    nav_transition.render_page_marker("queue")
    assert emitted_html == [
        '<span class="ytbot-page-marker ytbot-page-marker--queue" data-page="queue" hidden></span>'
    ]

    view_keys = set(ui_app._PAGE_TO_VIEW.values())
    assert view_keys == set(PAGE_SHELL_META.keys())
    for view_key, meta in PAGE_SHELL_META.items():
        assert ui_app._VIEW_TO_PAGE[view_key] == meta.nav_label

    for variant in ("queue", "queue_list", "history", "manage", "settings"):
        markup = render_page_skeleton_html(variant)
        assert 'role="status"' in markup
        assert 'aria-busy="true"' in markup
        assert "inert" in markup
        assert 'aria-hidden="true"' in markup

    payload = _build_bridge_payload("queue")
    assert payload["activeView"] == "queue"
    assert set(view_keys) == set(payload["meta"].keys())
    assert set(ui_app._NAV_PAGES) == set(payload["labelToView"].keys())

    assert "st-key-ytbot_nav_tabs" in NAV_BRIDGE_JS
    assert "ytbot-page-marker" in NAV_BRIDGE_JS
    assert "ytbot-page-marker--" in NAV_BRIDGE_JS
    assert "lastTop" in NAV_BRIDGE_JS
    assert "ytbot-nav-transition-shell" in NAV_BRIDGE_JS
    assert "ytbot-nav-streaming" in NAV_BRIDGE_JS
    assert "MutationObserver" in NAV_BRIDGE_JS
    assert "stException" in NAV_BRIDGE_JS
    assert "ytbot-upload-locking" in NAV_BRIDGE_JS

    assert "#ytbot-nav-transition-shell" in _APP_CSS
    assert ".ytbot-nav-bridge" in _APP_CSS
    assert "scrollbar-gutter: stable" in _APP_CSS
    assert 'section[data-testid="stMain"]' not in _APP_CSS
    assert 'section[data-testid="stMain"]' not in NAV_BRIDGE_JS
    assert '[data-testid="stMain"]' in _APP_CSS
    assert '[data-testid="stMain"]' in NAV_BRIDGE_JS
    assert '.st-key-ytbot_page_body [data-stale="true"]' in _APP_CSS
    assert '[data-testid="stMainBlockContainer"] [data-stale="true"]' not in _APP_CSS
    assert "@media (prefers-reduced-motion: no-preference)" in _APP_CSS
    assert "@media (forced-colors: active)" in _APP_CSS
    assert "forced-color-adjust: none" in _APP_CSS
    assert "content-visibility: auto" in _APP_CSS
    assert "html.ytbot-nav-streaming" in _APP_CSS
    assert '[data-stale="true"]' in _APP_CSS


def test_repository_cache_identity_and_batched_bootstrap(tmp_path: Path) -> None:
    mem_repo = SqlBotRepository(SqliteExecutor(":memory:"))
    db_file = tmp_path / "boot.db"
    file_repo = SqlBotRepository(SqliteExecutor(db_file))
    turso_exec = TursoExecutor("libsql://demo-test.turso.io", "dummy-token")
    try:
        assert mem_repo.cache_identity is None
        assert mem_repo.is_remote is False
        assert file_repo.cache_identity == f"sqlite:{db_file.resolve()}"
        assert file_repo.is_remote is False
        assert turso_exec.is_remote is True
        assert turso_exec.cache_identity == "turso:https://demo-test.turso.io/v2/pipeline"

        file_repo.set_setting("daily_upload_time", "19:00")
        file_repo.upsert_google_account(
            GoogleAccountRecord(
                account_id="acc_boot",
                email="boot@example.com",
                display_name="Boot User",
                youtube_channel_title="Boot Channel",
                encrypted_refresh_token="enc_boot",
            ),
            set_active=True,
        )
        stored, accounts = file_repo.load_ui_bootstrap_data()
        assert stored["daily_upload_time"] == "19:00"
        assert len(accounts) == 1
        assert accounts[0].account_id == "acc_boot"
    finally:
        turso_exec.close()
        file_repo.close()
        mem_repo.close()


def test_process_swr_cache_hit_stale_and_invalidation() -> None:
    key = "sqlite:test-swr-cache"
    swr_cache.invalidate_all_process_caches(key)
    try:
        assert swr_cache.get_process_queue(key, "acc_1", allow_in_tests=True) is None
        swr_cache.store_process_queue(key, "acc_1", ([], [], []), allow_in_tests=True)
        hit = swr_cache.get_process_queue(key, "acc_1", allow_in_tests=True)
        assert hit is not None
        assert hit[0] == ([], [], [])

        swr_cache.store_process_history(key, "acc_1", (0, [], []), allow_in_tests=True)
        assert swr_cache.get_process_history(key, "acc_1", allow_in_tests=True) is not None

        swr_cache.store_process_bootstrap(key, {"k": "v"}, [], allow_in_tests=True)
        boot = swr_cache.get_process_bootstrap(key, allow_in_tests=True)
        assert boot is not None
        assert boot[0] == {"k": "v"}

        swr_cache.invalidate_process_queue(key, "acc_1")
        assert swr_cache.get_process_queue(key, "acc_1", allow_in_tests=True) is None
        assert swr_cache.get_process_history(key, "acc_1", allow_in_tests=True) is not None

        swr_cache.invalidate_all_process_caches(key)
        assert swr_cache.get_process_history(key, "acc_1", allow_in_tests=True) is None
        assert swr_cache.get_process_bootstrap(key, allow_in_tests=True) is None
    finally:
        swr_cache.invalidate_all_process_caches(key)


def test_apptest_navigation_across_all_four_views(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "nav_smoke.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc = GoogleAccountRecord(
            account_id="acc_nav",
            email="nav@example.com",
            display_name="Nav User",
            youtube_channel_title="Nav Channel",
            encrypted_refresh_token="enc_nav",
        )
        repo.upsert_google_account(acc, set_active=True)
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_nav_1",
                filename="nav_clip.mp4",
                mime_type="video/mp4",
                size_bytes=1024,
                width=1080,
                height=1920,
                duration_seconds=12.0,
            ),
            account_id=acc.account_id,
        )
        repo.record_upload_run(
            UploadRunRecord(
                run_id="run_nav_1",
                started_at="2026-12-20T10:00:00+00:00",
                finished_at="2026-12-20T10:00:05+00:00",
                trigger_source=TriggerSource.STREAMLIT,
                profile_name="auto",
                status=RunStatus.SUCCESS,
                scanned_count=1,
                eligible_count=1,
                uploaded_count=1,
                summary_message="OK",
                account_id=acc.account_id,
            )
        )
    finally:
        repo.close()

    def _run_app() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_app, default_timeout=20)
    app.session_state["ytbot_logged_in_account_id"] = "acc_nav"
    app.run()
    assert not app.exception
    assert app.query_params["view"] == "queue"
    assert any("Warteschlange" in s.value for s in app.subheader)

    for label, expected_view, expected_sub in (
        ("📺 Historie", "history", "Hochgeladene Videos"),
        ("🛠️ YT-Verwaltung", "manage", "YT-Verwaltung"),
        ("⚙️ Settings", "settings", "Google-Konten"),
        ("🎬 Queue", "queue", "Warteschlange"),
    ):
        app.segmented_control(key="ytbot_nav_tabs").set_value(label)
        app.run()
        assert not app.exception, f"Exception on {label}: {app.exception}"
        assert app.query_params["view"] == expected_view
        assert any(expected_sub in s.value for s in app.subheader)

    ui_app._get_shared_repository.clear()


def test_apptest_account_switcher_in_place_without_key_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "switcher_smoke.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc_a = GoogleAccountRecord(
            account_id="acc_a",
            email="alpha@example.com",
            display_name="Alpha User",
            youtube_channel_title="Alpha Channel",
            encrypted_refresh_token="enc_a",
        )
        acc_b = GoogleAccountRecord(
            account_id="acc_b",
            email="beta@example.com",
            display_name="Beta User",
            youtube_channel_title="Beta Channel",
            encrypted_refresh_token="enc_b",
        )
        repo.upsert_google_account(acc_a, set_active=True)
        repo.upsert_google_account(acc_b, set_active=False)
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_alpha_1",
                filename="alpha_only_clip.mp4",
                mime_type="video/mp4",
                size_bytes=1024,
                width=1080,
                height=1920,
                duration_seconds=12.0,
            ),
            account_id=acc_a.account_id,
        )
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_beta_1",
                filename="beta_only_clip.mp4",
                mime_type="video/mp4",
                size_bytes=2048,
                width=1080,
                height=1920,
                duration_seconds=15.0,
            ),
            account_id=acc_b.account_id,
        )
    finally:
        repo.close()

    def _run_app() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    captured_dnd: list[tuple[str, list[str]]] = []
    orig_render_dnd = ui_app.render_queue_view.__globals__["render_draggable_queue_list"]

    def _spy_dnd(queued, scheduled_datetimes, settings, *, account_id):  # type: ignore[no-untyped-def]
        captured_dnd.append((account_id, [v.filename for v in queued]))
        return orig_render_dnd(queued, scheduled_datetimes, settings, account_id=account_id)

    monkeypatch.setattr(
        "src.ui.views.queue_view.render_draggable_queue_list",
        _spy_dnd,
    )

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_app, default_timeout=20)
    app.session_state["ytbot_logged_in_account_id"] = "acc_a"
    app.run()
    assert not app.exception
    assert app.selectbox(key="ytbot_account_switcher").value == "acc_a"
    assert captured_dnd[-1] == ("acc_a", ["alpha_only_clip.mp4"])

    app.selectbox(key="ytbot_account_switcher").set_value("acc_b")
    app.run()
    assert not app.exception
    assert app.session_state["ytbot_logged_in_account_id"] == "acc_b"
    assert app.selectbox(key="ytbot_account_switcher").value == "acc_b"
    assert captured_dnd[-1] == ("acc_b", ["beta_only_clip.mp4"])

    app.selectbox(key="ytbot_account_switcher").set_value("acc_a")
    app.run()
    assert not app.exception
    assert app.session_state["ytbot_logged_in_account_id"] == "acc_a"
    assert app.selectbox(key="ytbot_account_switcher").value == "acc_a"
    assert captured_dnd[-1] == ("acc_a", ["alpha_only_clip.mp4"])

    ui_app._get_shared_repository.clear()
