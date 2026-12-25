"""Import-, Render- & Smoke-Tests für CLI, Formatter, Cookies, Cache-State und Streamlit-Views."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from src.config.settings import load_app_settings
from src.domain.enums import RunStatus, TriggerSource, VideoQueueStatus
from src.domain.models import (
    DriveVideoFile,
    GoogleAccountRecord,
    UploadRunRecord,
)
from src.security import web_session
from src.security.crypto import generate_encryption_key
from src.storage.repository import create_repository
from src.ui import app as ui_app
from src.ui import (
    auth_view,
    busy_overlay,
    cookie_bridge,
    floating_top,
    formatters,
    queue_dnd,
    state,
    styles,
)
from src.ui.views import history_view, queue_view, settings_view, test_mode_view
from src.worker.cli_worker import build_arg_parser
from streamlit.testing.v1 import AppTest


def test_ui_modules_and_formatters_smoke() -> None:
    assert formatters.format_bytes(0) == "0 B"
    assert formatters.format_bytes(1536) == "1.5 KB"
    assert formatters.format_duration(65.0) == "1:05"
    assert formatters.format_resolution(1080, 1920) == "1080×1920"
    assert (
        formatters.format_recorded_at("2026-07-15T14:35:00Z", tz_name="UTC")
        == "15.07.2026 - 14:35"
    )
    assert (
        formatters.format_datetime_display("2026-07-15T14:35:00Z", tz_name="Europe/Berlin")
        == "15.07.2026 - 16:35"
    )
    assert (
        formatters.format_datetime_display(
            "2026-07-15T14:35:00Z", tz_name="Europe/Berlin", include_weekday=True
        )
        == "Mi, 15.07.2026 - 16:35"
    )
    assert formatters.format_iso_date_with_weekday("2026-12-04") == "Fr, 04.12.2026"
    berlin = ZoneInfo("Europe/Berlin")
    assert (
        formatters.format_scheduled_upload_label(
            datetime(2026, 12, 4, 16, 0, tzinfo=berlin),
            tz_name="Europe/Berlin",
            now_utc=datetime(2026, 12, 4, 13, 45, tzinfo=UTC),
        )
        == "Heute, Fr, 04.12.26 - 16:00 (in 01:15)"
    )
    assert (
        formatters.format_scheduled_upload_label(
            datetime(2026, 12, 4, 16, 0, tzinfo=berlin),
            tz_name="Europe/Berlin",
            now_utc=datetime(2026, 12, 4, 14, 30, tzinfo=UTC),
        )
        == "Heute, Fr, 04.12.26 - 16:00 (in 00:30)"
    )
    assert (
        formatters.format_scheduled_upload_label(
            datetime(2026, 12, 4, 16, 0, tzinfo=berlin),
            tz_name="Europe/Berlin",
            now_utc=datetime(2026, 12, 4, 15, 5, tzinfo=UTC),
        )
        == "Heute, Fr, 04.12.26 - 16:00 (fällig)"
    )
    assert (
        formatters.format_scheduled_upload_label(
            datetime(2026, 12, 5, 16, 0, tzinfo=berlin),
            tz_name="Europe/Berlin",
            now_utc=datetime(2026, 12, 4, 13, 0, tzinfo=UTC),
        )
        == "Morgen, Sa, 05.12.26 - 16:00"
    )
    assert (
        formatters.format_scheduled_upload_label(
            datetime(2026, 12, 6, 16, 0, tzinfo=berlin),
            tz_name="Europe/Berlin",
            now_utc=datetime(2026, 12, 4, 13, 0, tzinfo=UTC),
        )
        == "So, 06.12.26 - 16:00"
    )
    assert formatters.format_scheduled_upload_parts(
        datetime(2026, 12, 4, 16, 0, tzinfo=berlin),
        tz_name="Europe/Berlin",
        now_utc=datetime(2026, 12, 4, 13, 45, tzinfo=UTC),
    ) == ("Heute, Fr, 04.12.26 - 16:00", "in 01:15")
    assert formatters.format_scheduled_upload_parts(
        datetime(2026, 12, 5, 16, 0, tzinfo=berlin),
        tz_name="Europe/Berlin",
        now_utc=datetime(2026, 12, 4, 13, 0, tzinfo=UTC),
    ) == ("Morgen, Sa, 05.12.26 - 16:00", None)
    assert formatters.format_scheduled_upload_parts(
        datetime(2026, 12, 6, 16, 0, tzinfo=berlin),
        tz_name="Europe/Berlin",
        now_utc=datetime(2026, 12, 4, 13, 0, tzinfo=UTC),
    ) == ("So, 06.12.26 - 16:00", None)
    assert formatters.format_recorded_at(None) == "unbekannt"
    assert formatters.decode_thumbnail_bytes(None) is None
    assert formatters.normalize_thumbnail_data_uri(None) is None
    assert formatters.normalize_thumbnail_data_uri("not-base64!") is None
    assert formatters.format_view_count(None) == "–"
    assert formatters.format_view_count(0) == "0 Aufrufe"
    assert formatters.format_view_count(1) == "1 Aufruf"
    assert formatters.format_view_count(1520) == "1.520 Aufrufe"
    assert formatters.format_view_count(10000) == "10 Tsd. Aufrufe"
    assert formatters.format_view_count(12400) == "12,4 Tsd. Aufrufe"
    assert formatters.format_view_count(1500000) == "1,5 Mio. Aufrufe"
    assert "Hochgeladen" in formatters.format_status_badge(VideoQueueStatus.UPLOADED)
    assert "Erfolg" in formatters.format_run_status_badge(RunStatus.SUCCESS)

    state.invalidate_youtube_views_cache()
    assert state.peek_cached_youtube_views("acc_c", ["v1"]) == (None, False)
    state.store_cached_youtube_views("acc_c", ["v1", "v2"], {"v1": 42})
    assert state.peek_cached_youtube_views("acc_c", ["v1", "v2"]) == ({"v1": 42}, True)
    state.invalidate_youtube_views_cache("acc_c")
    assert state.peek_cached_youtube_views("acc_c", ["v1"]) == (None, False)
    state.store_cached_youtube_views("acc_c", ["v1"], {}, is_error=True)
    assert state.peek_cached_youtube_views("acc_c", ["v1"]) == ({}, True)
    state.invalidate_youtube_views_cache()

    assert callable(ui_app.run_streamlit_app)
    assert callable(auth_view.enforce_google_authentication)
    assert callable(auth_view.clear_google_login_session)
    assert callable(cookie_bridge.read_browser_session_cookie)
    assert callable(cookie_bridge.read_browser_storage_token)
    assert callable(cookie_bridge.flush_pending_cookie_sync)
    assert callable(web_session.issue_web_session_cookie)
    assert callable(web_session.resolve_web_session_cookie)
    assert callable(state.invalidate_app_cache)
    assert callable(state.ensure_app_cache_version)
    assert callable(state.get_cached_google_accounts)
    assert callable(styles.inject_global_styles)
    assert callable(busy_overlay.sync_busy_overlay)
    assert "ytbot-busy-overlay" in styles._APP_CSS
    assert "ytbot-upload-locking" in styles._APP_CSS
    assert "ytbot-upload-timer" in styles._APP_CSS
    assert "st-key-ytbot_pc_files_" in busy_overlay._BUSY_OVERLAY_JS
    assert "data-ytbot-upload-ts" in busy_overlay._BUSY_OVERLAY_JS
    assert "__ytbotShowBusyOverlay" in busy_overlay._BUSY_OVERLAY_JS
    assert "ytbot-scroll-top-btn" in styles._APP_CSS
    assert "ytbot-scroll-top-btn" in floating_top._FLOATING_TOP_JS
    assert "ytbot-schedule-pill" in styles._APP_CSS
    assert callable(floating_top.render_floating_scroll_top)
    assert callable(queue_dnd.render_draggable_queue_list)
    assert "sync_busy_overlay()" in Path("src/ui/app.py").read_text(encoding="utf-8")
    assert "render_floating_scroll_top()" in Path("src/ui/app.py").read_text(encoding="utf-8")
    assert callable(queue_view.render_queue_view)
    assert callable(history_view.render_history_view)
    assert callable(test_mode_view.render_test_mode_view)
    assert callable(settings_view.render_settings_view)


def test_no_deprecated_use_container_width_in_src() -> None:
    src_root = Path("src")
    offenders = [
        str(py_file)
        for py_file in src_root.rglob("*.py")
        if "use_container_width" in py_file.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_cli_arg_parser() -> None:
    parser = build_arg_parser()
    parsed = parser.parse_args(
        ["--account-id", "acc_1", "--dry-run", "--max-uploads", "2", "--respect-schedule"]
    )
    assert parsed.account_id == "acc_1"
    assert parsed.profile == ""
    assert parsed.dry_run is True
    assert parsed.max_uploads == 2
    assert parsed.respect_schedule is True
    assert parsed.check_due is False

    due_only = parser.parse_args(["--check-due"])
    assert due_only.check_due is True


def test_resolve_fresh_repository_clears_stale_hot_reload_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "reload.db"))
    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)

    class _StaleLegacyRepo:
        pass

    cleared = False

    def fake_clear() -> None:
        nonlocal cleared
        cleared = True

    calls = 0

    def fake_cached(settings_arg: object, ver: str) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _StaleLegacyRepo()
        return create_repository(base)

    fake_cached.clear = fake_clear  # type: ignore[attr-defined]
    monkeypatch.setattr(ui_app, "_get_shared_repository", fake_cached)

    repo = ui_app._resolve_fresh_repository(base)
    try:
        assert cleared is True
        assert hasattr(repo, "has_account_resend_api_key")
    finally:
        repo.close()


def test_streamlit_apptest_renders_login_and_all_three_views(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "ui_apptest.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc_1 = GoogleAccountRecord(
            account_id="acc_ui_1",
            email="ui1@example.com",
            display_name="UI One",
            youtube_channel_id="ch_ui_1",
            youtube_channel_title="Channel One",
            encrypted_refresh_token="enc_1",
        )
        acc_2 = GoogleAccountRecord(
            account_id="acc_ui_2",
            email="ui2@example.com",
            display_name="UI Two",
            youtube_channel_id="ch_ui_2",
            youtube_channel_title="Channel Two",
            encrypted_refresh_token="enc_2",
        )
        repo.upsert_google_account(acc_1, set_active=True)
        repo.upsert_google_account(acc_2, set_active=False)
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_q_1",
                filename="queued_clip.mp4",
                mime_type="video/mp4",
                size_bytes=2048,
                width=1080,
                height=1920,
                duration_seconds=20.0,
                original_created_at="2026-09-01T10:00:00Z",
            ),
            account_id=acc_1.account_id,
        )
        for idx in range(1, 13):
            up_item = repo.upsert_staged_video(
                DriveVideoFile(
                    drive_file_id=f"drv_up_{idx}",
                    filename=f"done_clip_{idx:02d}.mp4",
                    mime_type="video/mp4",
                    size_bytes=4096,
                    width=1080,
                    height=1920,
                    duration_seconds=15.0,
                    original_created_at="2026-08-01T10:00:00Z",
                ),
                account_id=acc_1.account_id,
            )
            repo.mark_video_uploaded(
                up_item.id,
                profile_name="shorts",
                youtube_video_id=f"yt_ui_{idx}",
                youtube_url=f"https://youtube.com/shorts/yt_ui_{idx}",
                generated_title=f"UI Clip Title {idx}",
                generated_description="Desc #Shorts",
                generated_hashtags=["#Shorts"],
                drive_trashed=True,
            )
            repo._executor.execute(
                "UPDATE video_queue SET uploaded_at = ? WHERE id = ?",
                (f"2026-12-{idx:02d}T14:00:00+00:00", up_item.id),
            )
        repo.record_upload_run(
            UploadRunRecord(
                run_id="run_ui_1",
                started_at="2026-12-02T10:00:00+00:00",
                finished_at="2026-12-02T10:00:05+00:00",
                trigger_source=TriggerSource.STREAMLIT,
                profile_name="auto",
                status=RunStatus.SUCCESS,
                scanned_count=1,
                eligible_count=1,
                uploaded_count=1,
                summary_message="OK",
                account_id=acc_1.account_id,
            )
        )
    finally:
        repo.close()

    # 1. Login-Gate ohne Session rendert sauber ohne Exceptions
    def _run_login() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    login_app = AppTest.from_function(_run_login).run(timeout=15)
    assert not login_app.exception
    assert any("YouTube-Upload-Bot" in s.value for s in login_app.subheader)

    # 2. Authentifizierte App mit Queue, Historie & Settings ohne Exceptions
    def _run_authenticated() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_authenticated)
    app.session_state["ytbot_logged_in_account_id"] = "acc_ui_1"
    app.run(timeout=15)
    assert not app.exception
    assert any("Warteschlange" in s.value for s in app.subheader)
    expander_map = {ex.label: ex for ex in app.expander}
    assert "➕ Videos hinzufügen" in expander_map
    assert "⏱️ Upload & Steuerung" in expander_map
    assert expander_map["➕ Videos hinzufügen"].proto.expanded is False
    assert expander_map["⏱️ Upload & Steuerung"].proto.expanded is False
    assert not any("Öffnen" in b.label for b in app.button)
    assert not any(b.label in {"⬆️", "⬇️"} for b in app.button)
    assert any("Ziehen zum Sortieren" in md.value for md in app.markdown)
    assert queue_view._SOURCE_LOCAL == "📁 Lokal"
    assert app.session_state["ytbot_queue_import_source"] == "📁 Lokal"
    assert any("drive.google.com" in md.value for md in app.markdown)
    assert any("ytbot-upload-danger" in md.value for md in app.markdown)
    dup_checks = [cb for cb in app.checkbox if "Duplikate erlauben" in cb.label]
    assert len(dup_checks) == 1
    assert dup_checks[0].value is False
    assert not any("Vom Rechner" in md.value for md in app.markdown)
    assert not any("Vom Rechner" in b.label for b in app.button)
    assert not any("Vom Rechner" in c.value for c in app.caption)

    # Queue DnD payload + event parser smoke check
    check_repo = create_repository(base)
    try:
        q_items = check_repo.list_queued_chronological(account_id="acc_ui_1")
        assert len(q_items) == 1
        sched_dts = queue_view.compute_scheduled_upload_datetimes(base, len(q_items))
        payloads = queue_dnd.build_queue_card_payloads(q_items, sched_dts, base)
        assert len(payloads) == 1
        assert payloads[0]["driveUrl"].startswith("https://drive.google.com/")
        assert payloads[0]["isShort"] is True
        assert payloads[0]["filename"] == "queued_clip.mp4"

        parsed_skip = queue_dnd.parse_queue_dnd_event(
            {
                "eventId": "evt_skip_1",
                "type": "skip_day",
                "videoId": q_items[0].id,
                "dateIso": "2026-12-30",
            }
        )
        assert parsed_skip is not None
        assert parsed_skip.action_type == "skip_day"
        assert queue_dnd.parse_queue_dnd_event({"type": "bad", "eventId": "e1"}) is None
        assert queue_dnd.parse_queue_dnd_event({"type": "reorder", "eventId": "e2", "order": []}) is None

        check_repo.add_skipped_upload_date("acc_ui_1", "2026-12-30", min_keep_date="2026-12-25")
    finally:
        check_repo.close()
    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_authenticated)
    app.session_state["ytbot_logged_in_account_id"] = "acc_ui_1"
    app.run(timeout=15)
    assert not app.exception
    assert any(b.label.startswith("✖️ ") for b in app.button)

    def _fake_clear_queued(self: queue_view.UploadPipelineService) -> int:
        repo_inst = self._repo
        acct_id = self._account_id
        items = repo_inst.list_queued_chronological(limit=1000, account_id=acct_id)
        return sum(1 for item in items if repo_inst.delete_video(item.id))

    monkeypatch.setattr(queue_view.UploadPipelineService, "clear_queued_videos", _fake_clear_queued)
    clear_all_buttons = [b for b in app.button if "Alle entfernen" in b.label]
    assert len(clear_all_buttons) == 1
    clear_all_buttons[0].click()
    app.run(timeout=15)
    assert not app.exception

    confirm_buttons = [b for b in app.button if "Ja, alle entfernen" in b.label]
    assert len(confirm_buttons) == 1
    confirm_buttons[0].click()
    app.run(timeout=15)
    assert not app.exception
    assert any("Warteschlange (0)" in s.value for s in app.subheader)
    assert not any(b.label.startswith("✖️ ") for b in app.button)

    app.query_params["view"] = "history"
    app.run(timeout=15)
    assert not app.exception
    assert any("Hochgeladene Videos (10 / 12)" in s.value for s in app.subheader)
    assert any("ytbot-hist-divider" in md.value for md in app.markdown)
    assert any("12.12.2026 - 15:00" in md.value and "01.08.2026 - 12:00" in md.value for md in app.markdown)
    assert any("UI Clip Title 12" in md.value for md in app.markdown)
    assert not any("UI Clip Title 1<" in md.value or ">UI Clip Title 2<" in md.value for md in app.markdown)
    assert any(
        'class="ytbot-hist-thumb-link"' in md.value
        and 'href="https://youtube.com/shorts/yt_ui_12"' in md.value
        and 'target="_blank"' in md.value
        for md in app.markdown
    )
    assert not any("▶️ YouTube" in getattr(b, "label", "") for b in app.button)
    assert len(app.dataframe) == 1
    assert "Zusammenfassung" not in list(app.dataframe[0].value.columns)

    app.query_params["view"] = "manage"
    app.run(timeout=15)
    assert not app.exception
    assert any("YT-Verwaltung" in s.value for s in app.subheader)
    assert not any(sb.label == "AI-Brain Budget" for sb in app.selectbox)
    assert not any("hochladen" in b.label.lower() and "nicht gelistet" in b.label.lower() for b in app.button)

    app.query_params["view"] = "test"
    app.run(timeout=15)
    assert not app.exception
    assert any("YT-Verwaltung" in s.value for s in app.subheader)

    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any("Google-Konten" in s.value for s in app.subheader)
    assert any("Test-E-Mail" in b.label for b in app.button)
    assert any(sb.label == "Upload-Uhrzeit" for sb in app.selectbox)
    assert app.query_params["view"] == "settings"

    # Tab-Wechsel über Top-Navigation (segmented_control) synchronisiert ?view=... für F5-Refresh
    nav_ctrl = app.segmented_control(key="ytbot_nav_tabs")
    nav_ctrl.set_value("📺 Historie")
    app.run(timeout=15)
    assert not app.exception
    assert app.query_params["view"] == "history"
    assert any("Hochgeladene Videos" in s.value for s in app.subheader)

    nav_ctrl = app.segmented_control(key="ytbot_nav_tabs")
    nav_ctrl.set_value("🛠️ YT-Verwaltung")
    app.run(timeout=15)
    assert not app.exception
    assert app.query_params["view"] == "manage"
    assert any("YT-Verwaltung" in s.value for s in app.subheader)

    nav_ctrl = app.segmented_control(key="ytbot_nav_tabs")
    nav_ctrl.set_value("⚙️ Settings")
    app.run(timeout=15)
    assert not app.exception
    assert app.query_params["view"] == "settings"
    assert any("Google-Konten" in s.value for s in app.subheader)

    # Simulierter F5-Browser-Refresh (frische AppTest-Instanz mit ?view=settings) bleibt auf Settings
    f5_app = AppTest.from_function(_run_authenticated)
    f5_app.session_state["ytbot_logged_in_account_id"] = "acc_ui_1"
    f5_app.query_params["view"] = "settings"
    f5_app.run(timeout=15)
    assert not f5_app.exception
    assert f5_app.query_params["view"] == "settings"
    assert f5_app.segmented_control(key="ytbot_nav_tabs").value == "⚙️ Settings"
    assert any("Google-Konten" in s.value for s in f5_app.subheader)
    assert not any("Warteschlange" in s.value for s in f5_app.subheader)
    ui_app._get_shared_repository.clear()


def test_settings_view_ai_brain_policy_and_toggle_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_brain import AppBrainPolicy, BrainTier

    db_path = tmp_path / "ai_brain_ui.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc = GoogleAccountRecord(
            account_id="acc_brain_ui",
            email="brain@example.com",
            display_name="Brain User",
            youtube_channel_id="ch_brain",
            youtube_channel_title="Brain Channel",
            encrypted_refresh_token="enc_1",
        )
        repo.upsert_google_account(acc, set_active=True)
    finally:
        repo.close()

    stored_policy = AppBrainPolicy(
        llm_tier=BrainTier.PAID,
        search_tier=BrainTier.FREE,
        maps_mode="auto",
    )
    saved_policies: list[AppBrainPolicy] = []

    class _FakeSettingsBrain:
        backend_name = "Turso"

        def __enter__(self) -> _FakeSettingsBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> AppBrainPolicy:
            return stored_policy

        def set_app_policy(self, policy: AppBrainPolicy) -> AppBrainPolicy:
            nonlocal stored_policy
            stored_policy = policy
            saved_policies.append(policy)
            return policy

    monkeypatch.setattr("src.ui.views.settings_view.is_ai_brain_configured", lambda: True)
    monkeypatch.setattr("src.ui.views.settings_view.ai_brain.connect", lambda **kw: _FakeSettingsBrain())

    def _run_settings() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_settings)
    app.session_state["ytbot_logged_in_account_id"] = "acc_brain_ui"
    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any(s.value == "Einstellungen" for s in app.subheader)
    assert not any("AI-Brain" in s.value for s in app.subheader)
    assert any("Connected" in c.value and "Turso" in c.value for c in app.caption)

    # Nur noch AI-Brain (kein Gemini Direkt / kein Toggle mehr)
    assert not any("Gemini Modell" in sb.label for sb in app.selectbox)
    assert not any(cb.label == "AI-Brain verwenden" for cb in app.checkbox)
    assert any(sb.label == "LLM-Tier" for sb in app.selectbox)
    assert not any(sb.label == "Budget" for sb in app.selectbox)

    tier_sb = next(sb for sb in app.selectbox if sb.label == "LLM-Tier")
    tier_sb.set_value(BrainTier.FREE)

    save_btn = next(b for b in app.button if b.label == "💾 Speichern")
    save_btn.click()
    app.run(timeout=15)
    assert not app.exception

    assert len(saved_policies) == 1
    assert saved_policies[0].llm_tier == BrainTier.FREE
    assert saved_policies[0].search_tier == BrainTier.FREE
    assert saved_policies[0].maps_mode == "auto"

    # YT-Verwaltung rendert den reinen AI-Brain Free vs. Paid Vergleich ohne Gemini Direkt
    app_mgmt = AppTest.from_function(_run_settings)
    app_mgmt.session_state["ytbot_logged_in_account_id"] = "acc_brain_ui"
    app_mgmt.query_params["view"] = "manage"
    app_mgmt.run(timeout=15)
    assert not app_mgmt.exception
    assert any("AI-Brain Vergleich" in s.value for s in app_mgmt.subheader)
    assert not any("Gemini Direct" in c.value for c in app_mgmt.caption)
    assert any("Free vs. Paid vergleichen" in b.label for b in app_mgmt.button)
    ui_app._get_shared_repository.clear()


def test_history_view_lazy_views_and_15min_cache_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "history_views.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc = GoogleAccountRecord(
            account_id="acc_hist_views",
            email="views@example.com",
            display_name="Views User",
            youtube_channel_id="ch_views",
            youtube_channel_title="Views Channel",
            encrypted_refresh_token="enc_views",
        )
        repo.upsert_google_account(acc, set_active=True)
        for idx in (1, 2):
            item = repo.upsert_staged_video(
                DriveVideoFile(
                    drive_file_id=f"drv_hv_{idx}",
                    filename=f"hv_{idx}.mp4",
                    mime_type="video/mp4",
                    size_bytes=2048,
                    width=1080,
                    height=1920,
                    duration_seconds=18.0,
                ),
                account_id=acc.account_id,
            )
            repo.mark_video_uploaded(
                item.id,
                profile_name="shorts",
                youtube_video_id=f"yt_hv_{idx}",
                youtube_url=f"https://youtube.com/shorts/yt_hv_{idx}",
                generated_title=f"View Clip {idx}",
                generated_description="Desc #Shorts",
                generated_hashtags=["#Shorts"],
                drive_trashed=True,
            )
        repo.record_upload_run(
            UploadRunRecord(
                run_id="run_hv_1",
                started_at="2026-12-07T10:00:00+00:00",
                finished_at="2026-12-07T10:00:05+00:00",
                trigger_source=TriggerSource.STREAMLIT,
                profile_name="auto",
                status=RunStatus.SUCCESS,
                scanned_count=1,
                eligible_count=1,
                uploaded_count=1,
                summary_message="Should not render",
                account_id=acc.account_id,
            )
        )
    finally:
        repo.close()

    fetch_calls: list[list[str]] = []

    def _fake_fetch(
        settings_arg: object,
        repo_arg: object,
        account_id: str,
        video_ids: list[str],
    ) -> dict[str, int]:
        fetch_calls.append(list(video_ids))
        return {"yt_hv_1": 1520, "yt_hv_2": 24300}

    state.invalidate_youtube_views_cache()
    monkeypatch.setattr(history_view, "_fetch_youtube_view_counts", _fake_fetch)

    def _run_history() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_history)
    app.session_state["ytbot_logged_in_account_id"] = "acc_hist_views"
    app.query_params["view"] = "history"
    app.run(timeout=15)
    assert not app.exception
    assert len(fetch_calls) == 1
    assert any("1.520 Aufrufe" in md.value for md in app.markdown)
    assert any("24,3 Tsd. Aufrufe" in md.value for md in app.markdown)
    assert any(
        'class="ytbot-hist-thumb-link"' in md.value
        and 'href="https://youtube.com/shorts/yt_hv_1"' in md.value
        and 'target="_blank"' in md.value
        for md in app.markdown
    )
    assert "Zusammenfassung" not in list(app.dataframe[0].value.columns)

    # Zweiter Aufruf bedient aus 15-Minuten-Cache ohne weiteren API-Call
    app.run(timeout=15)
    assert not app.exception
    assert len(fetch_calls) == 1
    assert any("1.520 Aufrufe" in md.value for md in app.markdown)

    # Klick auf Aktualisieren invalidiert den Cache und lädt einmal neu
    refresh_btn = next(b for b in app.button if b.label == "🔄")
    refresh_btn.click()
    app.run(timeout=15)
    assert not app.exception
    assert len(fetch_calls) == 2

    state.invalidate_youtube_views_cache()
    ui_app._get_shared_repository.clear()


def test_token_expiry_banner_and_settings_status_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "ui_expiry.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc = GoogleAccountRecord(
            account_id="acc_exp_ui",
            email="exp-ui@example.com",
            display_name="Expiry UI",
            youtube_channel_id="ch_exp_ui",
            youtube_channel_title="Expiry Channel",
            encrypted_refresh_token="enc_exp_ui",
            refresh_token_expires_at=(datetime.now(UTC) + timedelta(hours=20)).isoformat(),
        )
        repo.upsert_google_account(acc, set_active=True)
    finally:
        repo.close()

    def _run_settings_with_expiry() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_settings_with_expiry)
    app.session_state["ytbot_logged_in_account_id"] = "acc_exp_ui"
    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any("Google-Anmeldung läuft bald ab" in w.value for w in app.warning)
    assert any("Token läuft bald ab" in md.value for md in app.markdown)
    ui_app._get_shared_repository.clear()


def test_settings_view_per_account_resend_keys_isolated_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "ui_resend_multi.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())
    monkeypatch.setenv("RESEND_API_KEY", "re_global_default")

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc_a = GoogleAccountRecord(
            account_id="acc_res_a",
            email="alpha@example.com",
            display_name="Alpha",
            youtube_channel_title="Kanal Alpha",
            encrypted_refresh_token="enc_a",
        )
        acc_b = GoogleAccountRecord(
            account_id="acc_res_b",
            email="beta@example.com",
            display_name="Beta",
            youtube_channel_title="Kanal Beta",
            encrypted_refresh_token="enc_b",
        )
        repo.upsert_google_account(acc_a, set_active=True)
        repo.upsert_google_account(acc_b, set_active=False)
    finally:
        repo.close()

    def _run_settings() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_settings)
    app.session_state["ytbot_logged_in_account_id"] = "acc_res_a"
    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any(s.value == "Einstellungen" for s in app.subheader)

    # Eigenen Key für Konto A speichern
    key_input_a = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    assert "Standard-Key aktiv" in (key_input_a.placeholder or "")
    key_input_a.set_value("re_alpha_own_key")
    save_btn = next(b for b in app.button if b.label == "💾 Speichern")
    save_btn.click()
    app.run(timeout=15)
    assert not app.exception
    key_input_a_after = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    assert "Gespeichert" in (key_input_a_after.placeholder or "")
    assert any(b.label == "📧 Test-E-Mail" for b in app.button)
    assert not any("entfernen" in b.label.lower() for b in app.button)

    # Auf Konto B umschalten -> zeigt weiterhin Standard-Key, dann eigenen Key speichern
    app.session_state["ytbot_logged_in_account_id"] = "acc_res_b"
    app.run(timeout=15)
    assert not app.exception
    key_input_b = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    assert "Standard-Key aktiv" in (key_input_b.placeholder or "")
    key_input_b.set_value("re_beta_own_key")
    save_btn_b = next(b for b in app.button if b.label == "💾 Speichern")
    save_btn_b.click()
    app.run(timeout=15)
    assert not app.exception
    key_input_b_after = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    assert "Gespeichert" in (key_input_b_after.placeholder or "")

    # Verifikation direkt in DB: beide Konten behalten ihren eigenen Key getrennt
    check_repo = create_repository(base)
    try:
        cfg_a = check_repo.load_runtime_settings(base, account_id="acc_res_a")
        cfg_b = check_repo.load_runtime_settings(base, account_id="acc_res_b")
        assert cfg_a.resend_api_key == "re_alpha_own_key"
        assert cfg_b.resend_api_key == "re_beta_own_key"
    finally:
        check_repo.close()
    ui_app._get_shared_repository.clear()


def test_settings_view_resend_test_email_autosaves_and_disconnect_preserves_key_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "ui_resend_autosave.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    acc_a = GoogleAccountRecord(
        account_id="acc_auto_a",
        email="alpha@example.com",
        display_name="Alpha",
        youtube_channel_title="Kanal Alpha",
        encrypted_refresh_token="enc_a",
    )
    acc_b = GoogleAccountRecord(
        account_id="acc_auto_b",
        email="beta@example.com",
        display_name="Beta",
        youtube_channel_title="Kanal Beta",
        encrypted_refresh_token="enc_b",
    )
    try:
        repo.upsert_google_account(acc_a, set_active=True)
        repo.upsert_google_account(acc_b, set_active=False)
    finally:
        repo.close()

    def _run_settings() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    # 1. Kein globaler Key -> Warnung sichtbar
    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_settings)
    app.session_state["ytbot_logged_in_account_id"] = "acc_auto_a"
    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any("Kein Resend API-Key für alpha@example.com hinterlegt" in w.value for w in app.warning)

    # 2. Erfolgreiche Test-E-Mail speichert den eingegebenen Key automatisch nur für acc_auto_a
    def _fake_send_ok(self, **_kwargs):  # type: ignore[no-untyped-def]
        return self._settings.resend_api_key == "re_alpha_verified", (
            "Test-E-Mail erfolgreich gesendet."
            if self._settings.resend_api_key == "re_alpha_verified"
            else "Resend HTTP 401: Invalid API key"
        )

    monkeypatch.setattr(
        "src.notifications.email_channel.EmailNotificationChannel.send_test_email",
        _fake_send_ok,
    )
    key_input = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    key_input.set_value("re_alpha_verified")
    test_btn = next(b for b in app.button if b.label == "📧 Test-E-Mail")
    test_btn.click()
    app.run(timeout=15)
    assert not app.exception
    assert any("automatisch für alpha@example.com gespeichert" in s.value for s in app.success)

    # 3. Fehlgeschlagene Test-E-Mail überschreibt den gespeicherten Key nicht
    key_input_retry = next(ti for ti in app.text_input if ti.label == "Resend API-Key")
    key_input_retry.set_value("re_bad_key")
    test_btn_retry = next(b for b in app.button if b.label == "📧 Test-E-Mail")
    test_btn_retry.click()
    app.run(timeout=15)
    assert not app.exception
    assert any("Invalid API key" in e.value for e in app.error)

    check_repo = create_repository(base)
    try:
        assert check_repo.load_runtime_settings(base, account_id="acc_auto_a").resend_api_key == "re_alpha_verified"
        assert check_repo.load_runtime_settings(base, account_id="acc_auto_b").resend_api_key == ""

        # 4. Trennen & Neuverbinden behält den Key
        check_repo.delete_google_account("acc_auto_a")
        check_repo.upsert_google_account(acc_a, set_active=True)
        assert check_repo.load_runtime_settings(base, account_id="acc_auto_a").resend_api_key == "re_alpha_verified"
    finally:
        check_repo.close()

    ui_app._get_shared_repository.clear()
    app_after = AppTest.from_function(_run_settings)
    app_after.session_state["ytbot_logged_in_account_id"] = "acc_auto_a"
    app_after.query_params["view"] = "settings"
    app_after.run(timeout=15)
    assert not app_after.exception
    key_input_after = next(ti for ti in app_after.text_input if ti.label == "Resend API-Key")
    assert "Gespeichert" in (key_input_after.placeholder or "")
    ui_app._get_shared_repository.clear()


def test_ai_brain_version_status_session_cache_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from src.ai.brain_profile import AIBrainVersionInfo

    fake_session: dict[str, object] = {}
    monkeypatch.setattr(state, "st", SimpleNamespace(session_state=fake_session))

    now_val = 1000.0
    monkeypatch.setattr("src.ui.state.time.monotonic", lambda: now_val)

    fetch_count = 0

    def _fetcher() -> AIBrainVersionInfo:
        nonlocal fetch_count
        fetch_count += 1
        return AIBrainVersionInfo(
            installed_version="0.45.0",
            latest_version="0.45.0",
            status="Up to date",
            is_up_to_date=True,
            caption=f"AI-Brain `v0.45.0` · Up to date (#{fetch_count})",
            warning=None,
        )

    first = state.get_cached_ai_brain_version_status(_fetcher)
    assert fetch_count == 1
    assert first.caption.endswith("(#1)")

    now_val = 1200.0  # +200s < 300s TTL -> Cache-Hit
    second = state.get_cached_ai_brain_version_status(_fetcher)
    assert fetch_count == 1
    assert second == first

    now_val = 1301.0  # +301s >= 300s TTL -> Cache-Miss
    third = state.get_cached_ai_brain_version_status(_fetcher)
    assert fetch_count == 2
    assert third.caption.endswith("(#2)")

    state.invalidate_ai_brain_version_cache()
    fourth = state.get_cached_ai_brain_version_status(_fetcher)
    assert fetch_count == 3
    assert fourth.caption.endswith("(#3)")


def test_format_ai_brain_heading_inline_variants() -> None:
    from src.ai.brain_profile import AIBrainVersionInfo

    assert settings_view._format_ai_brain_heading(None) == "**🧠 AI-Brain**"
    assert (
        settings_view._format_ai_brain_heading(
            AIBrainVersionInfo(
                installed_version="0.45.0",
                latest_version="0.45.0",
                status="Up to date",
                is_up_to_date=True,
            )
        )
        == "**🧠 AI-Brain** (`v0.45.0` · Up to date)"
    )
    assert (
        settings_view._format_ai_brain_heading(
            AIBrainVersionInfo(
                installed_version="0.44.0",
                latest_version="0.45.0",
                status="Update available",
                is_up_to_date=False,
            )
        )
        == "**🧠 AI-Brain** (`v0.44.0` · Update available: `v0.45.0`)"
    )
    assert (
        settings_view._format_ai_brain_heading(
            AIBrainVersionInfo(
                installed_version="0.44.0",
                latest_version="",
                status="Update available",
                is_up_to_date=False,
            )
        )
        == "**🧠 AI-Brain** (`v0.44.0` · Update available)"
    )
    assert (
        settings_view._format_ai_brain_heading(
            AIBrainVersionInfo(
                installed_version="0.45.0",
                status="Unknown",
            )
        )
        == "**🧠 AI-Brain** (`v0.45.0`)"
    )


def test_live_ai_brain_version_status_banner_and_fallbacks_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from ai_brain import AppBrainPolicy, BrainTier
    from src.ai.brain_profile import AIBrainVersionInfo

    db_path = tmp_path / "ai_brain_version_ui.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc = GoogleAccountRecord(
            account_id="acc_ver_ui",
            email="ver@example.com",
            display_name="Version User",
            youtube_channel_id="ch_ver",
            youtube_channel_title="Version Channel",
            encrypted_refresh_token="enc_v",
        )
        repo.upsert_google_account(acc, set_active=True)
    finally:
        repo.close()

    def _run_app() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    # 1. Ohne AI_BRAIN_KEY: sauberer Fallback ohne Versions-Warnung, Footer-Caption oder Inline-Version
    ui_app._get_shared_repository.clear()
    app_no_key = AppTest.from_function(_run_app)
    app_no_key.session_state["ytbot_logged_in_account_id"] = "acc_ver_ui"
    app_no_key.run(timeout=15)
    assert not app_no_key.exception
    assert not any("Outdated AI-Brain" in w.value for w in app_no_key.warning)
    assert not any("AI-Brain `v" in c.value for c in app_no_key.caption)
    assert not any("AI-Brain** (`v" in md.value for md in app_no_key.markdown)

    # 2. Mit AI_BRAIN_KEY & "Up to date": kein Footer-Ballast auf Queue, Inline-Status hinter Titel in Settings
    fetch_calls = 0
    current_status = AIBrainVersionInfo(
        installed_version="0.45.0",
        latest_version="0.45.0",
        status="Up to date",
        is_up_to_date=True,
        caption="AI-Brain `v0.45.0` · Up to date",
        warning=None,
    )

    def _fake_fetch() -> AIBrainVersionInfo:
        nonlocal fetch_calls
        fetch_calls += 1
        return current_status

    class _FakeSettingsBrain:
        backend_name = "Turso"

        def __enter__(self) -> _FakeSettingsBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> AppBrainPolicy:
            return AppBrainPolicy(llm_tier=BrainTier.PAID, search_tier=BrainTier.FREE, maps_mode="auto")

        def get_version_status(self) -> object:
            return SimpleNamespace(
                installed_version=current_status.installed_version,
                latest_version=current_status.latest_version,
                is_up_to_date=current_status.is_up_to_date,
                status=current_status.status,
            )

    monkeypatch.setattr(ui_app, "is_ai_brain_configured", lambda: True)
    monkeypatch.setattr(ui_app, "fetch_ai_brain_version_status", _fake_fetch)
    monkeypatch.setattr(settings_view, "is_ai_brain_configured", lambda: True)
    monkeypatch.setattr(settings_view.ai_brain, "connect", lambda **kw: _FakeSettingsBrain())

    app_ok = AppTest.from_function(_run_app)
    app_ok.session_state["ytbot_logged_in_account_id"] = "acc_ver_ui"
    app_ok.run(timeout=15)
    assert not app_ok.exception
    assert fetch_calls == 1
    assert not any("AI-Brain `v0.45.0`" in c.value for c in app_ok.caption)
    assert not any("Outdated AI-Brain" in w.value for w in app_ok.warning)

    app_ok.run(timeout=15)
    assert not app_ok.exception
    assert fetch_calls == 1

    app_ok_settings = AppTest.from_function(_run_app)
    app_ok_settings.session_state["ytbot_logged_in_account_id"] = "acc_ver_ui"
    app_ok_settings.query_params["view"] = "settings"
    app_ok_settings.run(timeout=15)
    assert not app_ok_settings.exception
    assert any(
        "**🧠 AI-Brain** (`v0.45.0` · Up to date)" in md.value
        for md in app_ok_settings.markdown
    )
    assert any("Connected" in c.value for c in app_ok_settings.caption)
    assert not any(
        "AI-Brain `v0.45.0`" in c.value or "Up to date" in c.value
        for c in app_ok_settings.caption
    )

    # 3. Bei "Update available": Warnbanner mit Reboot-Hinweis + Inline-Status hinter Titel in Settings
    current_status = AIBrainVersionInfo(
        installed_version="0.44.0",
        latest_version="0.45.0",
        status="Update available",
        is_up_to_date=False,
        caption="AI-Brain `v0.44.0` · Update available (`v0.45.0`)",
        warning=(
            "Outdated AI-Brain (`v0.44.0` instead of `v0.45.0`). "
            "Please run **Manage app -> Reboot app** in Streamlit Cloud."
        ),
    )

    app_stale = AppTest.from_function(_run_app)
    app_stale.session_state["ytbot_logged_in_account_id"] = "acc_ver_ui"
    app_stale.query_params["view"] = "settings"
    app_stale.run(timeout=15)
    assert not app_stale.exception
    assert any("Manage app -> Reboot app" in w.value for w in app_stale.warning)
    assert any(
        "**🧠 AI-Brain** (`v0.44.0` · Update available: `v0.45.0`)" in md.value
        for md in app_stale.markdown
    )
    assert any("Connected" in c.value for c in app_stale.caption)
    assert not any(
        "Update available" in c.value or "AI-Brain `v0.44.0`" in c.value
        for c in app_stale.caption
    )
    ui_app._get_shared_repository.clear()


def test_settings_view_allowlist_validation_and_save_apptest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "ui_allowlist.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("ALLOWED_GOOGLE_EMAILS", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id="acc_allow_ui",
                email="owner@example.com",
                display_name="Owner",
                youtube_channel_title="Owner Channel",
                encrypted_refresh_token="enc_owner",
            ),
            set_active=True,
        )
    finally:
        repo.close()

    def _run_settings() -> None:
        from src.ui.app import run_streamlit_app

        run_streamlit_app()

    ui_app._get_shared_repository.clear()
    app = AppTest.from_function(_run_settings)
    app.session_state["ytbot_logged_in_account_id"] = "acc_allow_ui"
    app.query_params["view"] = "settings"
    app.run(timeout=15)
    assert not app.exception
    assert any("Keine E-Mail-Allowlist aktiv" in c.value for c in app.caption)

    # 1. Selbst-Aussperrung blockieren
    allow_input = next(
        ti for ti in app.text_input if ti.label == "Erlaubte Google-Konten (Allowlist)"
    )
    allow_input.set_value("other@example.com")
    next(b for b in app.button if b.label == "💾 Speichern").click()
    app.run(timeout=15)
    assert not app.exception
    assert any("selbst aussperrst" in err.value for err in app.error)

    # 2. Ungültige E-Mail blockieren
    allow_input = next(
        ti for ti in app.text_input if ti.label == "Erlaubte Google-Konten (Allowlist)"
    )
    allow_input.set_value("owner@example.com, not-an-email")
    next(b for b in app.button if b.label == "💾 Speichern").click()
    app.run(timeout=15)
    assert not app.exception
    assert any("Ungültige E-Mail-Adresse" in err.value for err in app.error)

    # 3. Gültige Allowlist speichern -> global in DB + Lock-Caption aktiv
    allow_input = next(
        ti for ti in app.text_input if ti.label == "Erlaubte Google-Konten (Allowlist)"
    )
    allow_input.set_value("owner@example.com, second@example.com")
    next(b for b in app.button if b.label == "💾 Speichern").click()
    app.run(timeout=15)
    assert not app.exception
    assert any("Zugriff beschränkt auf 2 erlaubte Konten" in c.value for c in app.caption)

    check_repo = create_repository(base)
    try:
        loaded = check_repo.load_runtime_settings(base)
        assert loaded.allowed_google_emails == ("owner@example.com", "second@example.com")
    finally:
        check_repo.close()
    ui_app._get_shared_repository.clear()


def test_consume_pending_queue_reorder_and_dnd_js_mechanics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from src.config.settings import load_app_settings
    from src.domain.models import VideoQueueItem
    from src.ui.queue_dnd_css import QUEUE_DND_CSS
    from src.ui.queue_dnd_js import QUEUE_DND_JS

    assert "findScrollContainer" in QUEUE_DND_JS
    assert "ytq-card--floating" in QUEUE_DND_JS
    assert "ytq-card--placeholder" in QUEUE_DND_JS
    assert "ytq-saving" not in QUEUE_DND_JS
    assert "ytq-schedule--today" in QUEUE_DND_JS
    assert "ytq-schedule--tomorrow" in QUEUE_DND_JS
    assert "ytq-confirm-group" in QUEUE_DND_JS
    assert "openDeleteConfirm" in QUEUE_DND_JS

    assert ".ytq-schedule--today" in QUEUE_DND_CSS
    assert ".ytq-schedule--tomorrow" in QUEUE_DND_CSS
    assert ".ytq-confirm-group" in QUEUE_DND_CSS
    badge_next_block = QUEUE_DND_CSS.split(".ytq-badge--next {", 1)[1].split("}", 1)[0]
    assert "#FF8FA3" not in badge_next_block
    assert "255, 43, 78" not in badge_next_block

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    berlin = ZoneInfo("Europe/Berlin")
    now_local = datetime.now(berlin).replace(hour=16, minute=0, second=0, microsecond=0)
    sample_videos = [
        VideoQueueItem(
            id=f"vid_{i}",
            drive_file_id=f"drv_{i}",
            filename=f"clip_{i}.mp4",
            mime_type="video/mp4",
            size_bytes=1024,
            width=1080,
            height=1920,
            duration_seconds=12.0,
            status=VideoQueueStatus.QUEUED,
        )
        for i in range(3)
    ]
    sample_dts = [now_local, now_local + timedelta(days=1), now_local + timedelta(days=2)]
    payloads = queue_dnd.build_queue_card_payloads(sample_videos, sample_dts, base)
    assert [p["uploadUrgency"] for p in payloads] == ["today", "tomorrow", ""]

    from dataclasses import replace

    paused = replace(base, auto_upload_enabled=False)
    paused_payloads = queue_dnd.build_queue_card_payloads(sample_videos, sample_dts, paused)
    assert [p["uploadUrgency"] for p in paused_payloads] == ["", "", ""]

    fake_session: dict[str, object] = {}
    monkeypatch.setattr(queue_dnd, "st", SimpleNamespace(session_state=fake_session))

    assert queue_dnd.consume_pending_queue_reorder("acc_1") is None

    # Non-reorder actions are ignored and must not consume the event ID
    fake_session["ytbot_queue_dnd_acc_1"] = {
        "action": {
            "eventId": "evt_del_1",
            "type": "delete",
            "videoId": "vid_1",
        }
    }
    assert queue_dnd.consume_pending_queue_reorder("acc_1") is None
    assert queue_dnd._LAST_EVENT_ID_KEY not in fake_session

    # Valid reorder action is consumed once and deduplicated on subsequent calls
    fake_session["ytbot_queue_dnd_acc_1"] = {
        "action": {
            "eventId": "evt_re_1",
            "type": "reorder",
            "order": ["vid_2", "vid_1"],
        }
    }
    consumed = queue_dnd.consume_pending_queue_reorder("acc_1")
    assert consumed is not None
    assert consumed.action_type == "reorder"
    assert consumed.ordered_ids == ("vid_2", "vid_1")
    assert queue_dnd.consume_pending_queue_reorder("acc_1") is None

