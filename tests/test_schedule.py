"""Tests für den konfigurierbaren Tageszeitplan (`src/worker/schedule.py`)."""

from __future__ import annotations

from datetime import UTC, datetime

from src.config.settings import AppSettings
from src.worker.schedule import (
    compute_scheduled_upload_datetimes,
    is_daily_upload_due,
    normalize_daily_time,
    normalize_full_hour_time,
    parse_skipped_upload_dates,
)


def test_normalize_daily_time() -> None:
    assert normalize_daily_time("9:05") == "09:05"
    assert normalize_daily_time("18:30") == "18:30"
    assert normalize_daily_time("25:99") == "18:00"
    assert normalize_daily_time("ungültig") == "18:00"
    assert normalize_full_hour_time("15:45") == "15:00"
    assert normalize_full_hour_time("9:10") == "09:00"


def test_is_daily_upload_due_respects_time_timezone_and_last_date() -> None:
    # 2026-07-15 16:00 UTC == 18:00 Europe/Berlin (MESZ, UTC+2)
    base_settings = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="18:00",
        schedule_timezone="Europe/Berlin",
        last_auto_upload_date="",
    )

    due_before, day_before, _ = is_daily_upload_due(
        base_settings, now_utc=datetime(2026, 7, 15, 15, 59, tzinfo=UTC)
    )
    assert due_before is False
    assert day_before == "2026-07-15"

    due_exact, day_exact, _ = is_daily_upload_due(
        base_settings, now_utc=datetime(2026, 7, 15, 16, 0, tzinfo=UTC)
    )
    assert due_exact is True
    assert day_exact == "2026-07-15"

    # Bereits heute ausgeführt -> nicht nochmal starten
    ran_today_settings = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="18:00",
        schedule_timezone="Europe/Berlin",
        last_auto_upload_date="2026-07-15",
    )
    due_same_day, _, _ = is_daily_upload_due(
        ran_today_settings, now_utc=datetime(2026, 7, 15, 19, 0, tzinfo=UTC)
    )
    assert due_same_day is False

    # Nächster Tag nach Zieluhrzeit -> wieder fällig
    due_next_day, day_next, _ = is_daily_upload_due(
        ran_today_settings, now_utc=datetime(2026, 7, 16, 16, 10, tzinfo=UTC)
    )
    assert due_next_day is True
    assert day_next == "2026-07-16"

    # Deaktiviert -> immer False
    disabled = AppSettings(
        auto_upload_enabled=False,
        daily_upload_time="08:00",
        schedule_timezone="Europe/Berlin",
    )
    due_disabled, _, _ = is_daily_upload_due(
        disabled, now_utc=datetime(2026, 7, 15, 20, 0, tzinfo=UTC)
    )
    assert due_disabled is False


def test_is_daily_upload_due_does_not_block_uploads_after_empty_notice() -> None:
    empty_notified_today = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="15:00",
        schedule_timezone="Europe/Berlin",
        last_auto_upload_date="",
        last_empty_notice_date="2026-12-02",
    )

    # Queue noch leer -> heute keine zweite Leer-Mail senden
    due_empty, _, _ = is_daily_upload_due(
        empty_notified_today,
        now_utc=datetime(2026, 12, 2, 15, 0, tzinfo=UTC),
        has_queued_videos=False,
    )
    assert due_empty is False

    # Sobald ein Video in der Queue liegt -> Upload darf heute noch laufen
    due_with_video, _, _ = is_daily_upload_due(
        empty_notified_today,
        now_utc=datetime(2026, 12, 2, 15, 0, tzinfo=UTC),
        has_queued_videos=True,
    )
    assert due_with_video is True


def test_compute_scheduled_upload_datetimes() -> None:
    pending_today = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="15:00",
        schedule_timezone="Europe/Berlin",
        last_auto_upload_date="",
    )
    times = compute_scheduled_upload_datetimes(
        pending_today,
        3,
        now_utc=datetime(2026, 12, 3, 10, 0, tzinfo=UTC),
    )
    assert [dt.strftime("%d.%m.%Y - %H:%M") for dt in times] == [
        "03.12.2026 - 15:00",
        "04.12.2026 - 15:00",
        "05.12.2026 - 15:00",
    ]

    done_today = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="15:00",
        schedule_timezone="Europe/Berlin",
        last_auto_upload_date="2026-12-03",
    )
    next_times = compute_scheduled_upload_datetimes(
        done_today,
        2,
        now_utc=datetime(2026, 12, 3, 15, 0, tzinfo=UTC),
    )
    assert [dt.strftime("%d.%m.%Y - %H:%M") for dt in next_times] == [
        "04.12.2026 - 15:00",
        "05.12.2026 - 15:00",
    ]


def test_skipped_upload_dates_parsing_due_check_and_shift() -> None:
    parsed = parse_skipped_upload_dates(
        "2026-12-06, invalid, 2026-12-04, 2026-12-02, 2026-12-04",
        min_date_iso="2026-12-03",
    )
    assert parsed == ("2026-12-04", "2026-12-06")

    settings = AppSettings(
        auto_upload_enabled=True,
        daily_upload_time="15:00",
        schedule_timezone="Europe/Berlin",
        skipped_upload_dates=("2026-12-03", "2026-12-05"),
    )

    due_skipped, _, _ = is_daily_upload_due(
        settings,
        now_utc=datetime(2026, 12, 3, 15, 0, tzinfo=UTC),
        has_queued_videos=True,
    )
    assert due_skipped is False

    due_skipped_empty, _, _ = is_daily_upload_due(
        settings,
        now_utc=datetime(2026, 12, 3, 15, 0, tzinfo=UTC),
        has_queued_videos=False,
    )
    assert due_skipped_empty is False

    # 03.12 und 05.12 sind übersprungen -> Queue rückt geschlossen weiter auf 04.12, 06.12, 07.12
    shifted = compute_scheduled_upload_datetimes(
        settings,
        3,
        now_utc=datetime(2026, 12, 3, 10, 0, tzinfo=UTC),
    )
    assert [dt.strftime("%d.%m.%Y - %H:%M") for dt in shifted] == [
        "04.12.2026 - 15:00",
        "06.12.2026 - 15:00",
        "07.12.2026 - 15:00",
    ]
