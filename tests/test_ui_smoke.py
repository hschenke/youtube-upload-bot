"""Import- & Smoke-Tests für CLI, Formatter, Cookies, Cache-State und Streamlit-UI-Module."""

from __future__ import annotations

from pathlib import Path

from src.domain.enums import RunStatus, VideoQueueStatus
from src.security import web_session
from src.ui import app as ui_app
from src.ui import auth_view, cookie_bridge, formatters, state, styles
from src.ui.views import history_view, queue_view, settings_view
from src.worker.cli_worker import build_arg_parser


def test_ui_modules_and_formatters_smoke() -> None:
    assert formatters.format_bytes(0) == "0 B"
    assert formatters.format_bytes(1536) == "1.5 KB"
    assert formatters.format_duration(65.0) == "1:05"
    assert formatters.format_resolution(1080, 1920) == "1080×1920"
    assert formatters.format_recorded_at("2026-07-15T14:35:00Z") == "15.07.2026 14:35"
    assert formatters.format_recorded_at(None) == "unbekannt"
    assert formatters.decode_thumbnail_bytes(None) is None
    assert "Hochgeladen" in formatters.format_status_badge(VideoQueueStatus.UPLOADED)
    assert "Erfolg" in formatters.format_run_status_badge(RunStatus.SUCCESS)

    assert callable(ui_app.run_streamlit_app)
    assert callable(auth_view.enforce_google_authentication)
    assert callable(auth_view.clear_google_login_session)
    assert callable(cookie_bridge.read_browser_session_cookie)
    assert callable(cookie_bridge.flush_pending_cookie_sync)
    assert callable(web_session.issue_web_session_cookie)
    assert callable(web_session.resolve_web_session_cookie)
    assert callable(state.invalidate_app_cache)
    assert callable(state.get_cached_google_accounts)
    assert callable(styles.inject_global_styles)
    assert callable(queue_view.render_queue_view)
    assert callable(history_view.render_history_view)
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
