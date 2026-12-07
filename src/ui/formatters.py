"""Formatierungs- und Darstellungs-Helfer für die Streamlit UI."""

from __future__ import annotations

import base64
from datetime import UTC, date, datetime
from functools import lru_cache

from src.config.constants import (
    DEFAULT_SCHEDULE_TIMEZONE,
    DISPLAY_DATETIME_FORMAT,
    DISPLAY_SHORT_YEAR_DATETIME_FORMAT,
    GERMAN_WEEKDAYS_SHORT,
)
from src.domain.enums import RunStatus, VideoQueueStatus
from src.worker.schedule import resolve_schedule_timezone


def format_bytes(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB")
    size = float(num_bytes)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def format_resolution(width: int | None, height: int | None) -> str:
    if not width or not height:
        return "unbekannt"
    return f"{width}×{height}"


def format_datetime_display(
    value: datetime | str | None,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
    include_weekday: bool = False,
) -> str:
    """Formatiert ein Datum/Zeitpunkt als `DD.MM.YYYY - HH:MM` (optional mit Wochentag)."""
    if value is None:
        return "unbekannt"
    tz_obj, _ = resolve_schedule_timezone(tz_name)
    if isinstance(value, datetime):
        dt = value.astimezone(tz_obj) if value.tzinfo is not None else value
        formatted = dt.strftime(DISPLAY_DATETIME_FORMAT)
        return f"{GERMAN_WEEKDAYS_SHORT[dt.weekday()]}, {formatted}" if include_weekday else formatted

    raw = str(value).strip()
    if not raw:
        return "unbekannt"
    normalized = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(tz_obj)
        formatted = parsed.strftime(DISPLAY_DATETIME_FORMAT)
        return (
            f"{GERMAN_WEEKDAYS_SHORT[parsed.weekday()]}, {formatted}"
            if include_weekday
            else formatted
        )
    except ValueError:
        return raw[:16].replace("T", " - ")


def format_iso_date_with_weekday(iso_date: str) -> str:
    """Formatiert `YYYY-MM-DD` kompakt als `Fr, 04.12.2026`."""
    cleaned = (iso_date or "").strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError:
        return cleaned
    return f"{GERMAN_WEEKDAYS_SHORT[parsed.weekday()]}, {parsed.strftime('%d.%m.%Y')}"


def format_scheduled_upload_parts(
    scheduled_dt: datetime,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
    now_utc: datetime | None = None,
) -> tuple[str, str | None]:
    """Liefert Basis-Text und optionalen Countdown-Text für den geplanten Upload-Zeitpunkt."""
    tz_obj, _ = resolve_schedule_timezone(tz_name)
    scheduled_local = (
        scheduled_dt.astimezone(tz_obj)
        if scheduled_dt.tzinfo is not None
        else scheduled_dt.replace(tzinfo=tz_obj)
    )
    current = now_utc or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    now_local = current.astimezone(tz_obj)

    weekday = GERMAN_WEEKDAYS_SHORT[scheduled_local.weekday()]
    date_time = scheduled_local.strftime(DISPLAY_SHORT_YEAR_DATETIME_FORMAT)
    day_diff = (scheduled_local.date() - now_local.date()).days

    if day_diff == 0:
        base = f"Heute, {weekday}, {date_time}"
        delta_sec = int((scheduled_local - now_local).total_seconds())
        if delta_sec <= 0:
            return base, "fällig"
        total_mins = (delta_sec + 59) // 60
        hours, mins = divmod(total_mins, 60)
        return base, f"in {hours:02d}:{mins:02d}"

    if day_diff == 1:
        return f"Morgen, {weekday}, {date_time}", None

    return f"{weekday}, {date_time}", None


def format_scheduled_upload_label(
    scheduled_dt: datetime,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
    now_utc: datetime | None = None,
) -> str:
    """Formatiert den geplanten Upload-Zeitpunkt; heute mit `Heute, Wt, dd.mm.yy - hh:mm (in hh:mm)`."""
    base, countdown = format_scheduled_upload_parts(
        scheduled_dt,
        tz_name=tz_name,
        now_utc=now_utc,
    )
    if countdown is not None:
        return f"{base} ({countdown})"
    return base


def format_recorded_at(
    iso_timestamp: str | None,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
) -> str:
    """Formatiert einen ISO-8601-Aufnahmezeitpunkt lesbar (`DD.MM.YYYY - HH:MM`)."""
    return format_datetime_display(iso_timestamp, tz_name=tz_name)


def decode_thumbnail_bytes(thumbnail_b64: str | None) -> bytes | None:
    """Dekodiert ein gespeichertes Base64-Thumbnail sicher oder liefert `None`."""
    raw = (thumbnail_b64 or "").strip()
    if not raw:
        return None
    try:
        return base64.b64decode(raw, validate=True)
    except Exception:
        return None


@lru_cache(maxsize=256)
def normalize_thumbnail_data_uri(thumbnail_b64: str | None) -> str | None:
    """Validiert Base64-Thumbnails einmalig und liefert eine direkt einbettbare Data-URI."""
    raw = (thumbnail_b64 or "").strip()
    if not raw:
        return None
    try:
        base64.b64decode(raw, validate=True)
    except Exception:
        return None
    return f"data:image/jpeg;base64,{raw}"


def format_view_count(views: int | None) -> str:
    """Formatiert YouTube-Aufrufzahlen kompakt und deutschsprachig."""
    if views is None or views < 0:
        return "–"
    if views == 0:
        return "0 Aufrufe"
    if views == 1:
        return "1 Aufruf"
    if views < 10_000:
        return f"{views:,}".replace(",", ".") + " Aufrufe"
    if views < 1_000_000:
        compact = f"{views / 1_000:.1f}".replace(".", ",")
        if compact.endswith(",0"):
            compact = compact[:-2]
        return f"{compact} Tsd. Aufrufe"
    compact = f"{views / 1_000_000:.1f}".replace(".", ",")
    if compact.endswith(",0"):
        compact = compact[:-2]
    return f"{compact} Mio. Aufrufe"


def format_status_badge(status: VideoQueueStatus) -> str:
    mapping = {
        VideoQueueStatus.QUEUED: "🕒 Warteschlange",
        VideoQueueStatus.UPLOADING: "⬆️ Lädt hoch",
        VideoQueueStatus.UPLOADED: "✅ Hochgeladen",
        VideoQueueStatus.SKIPPED: "⏭️ Übersprungen",
        VideoQueueStatus.FAILED: "❌ Fehlgeschlagen",
    }
    return mapping.get(status, status.value)


def format_run_status_badge(status: RunStatus) -> str:
    mapping = {
        RunStatus.SUCCESS: "✅ Erfolg",
        RunStatus.PARTIAL: "🟡 Teilweise",
        RunStatus.FAILED: "❌ Fehler",
        RunStatus.EMPTY: "📭 Queue leer",
    }
    return mapping.get(status, status.value)
