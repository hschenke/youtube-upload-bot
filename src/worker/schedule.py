"""Zeitplan-Logik für den täglichen automatischen Video-Upload."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.config.constants import DEFAULT_DAILY_UPLOAD_TIME, DEFAULT_SCHEDULE_TIMEZONE
from src.config.settings import AppSettings

_DAILY_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_skipped_upload_dates(
    raw: str | Sequence[str] | None,
    *,
    min_date_iso: str = "",
) -> tuple[str, ...]:
    """Parst, validiert und dedupliziert übersprungene Upload-Tage (`YYYY-MM-DD`)."""
    if raw is None:
        return ()
    tokens: Sequence[str] = raw.split(",") if isinstance(raw, str) else raw
    clean_min = (min_date_iso or "").strip()
    valid_dates: set[str] = set()
    for token in tokens:
        cleaned = str(token or "").strip()
        if not cleaned:
            continue
        try:
            parsed = date.fromisoformat(cleaned)
        except ValueError:
            continue
        iso = parsed.isoformat()
        if clean_min and iso < clean_min:
            continue
        valid_dates.add(iso)
    return tuple(sorted(valid_dates))


def normalize_daily_time(raw: str, default: str = DEFAULT_DAILY_UPLOAD_TIME) -> str:
    """Normalisiert eine Uhrzeit (`H:MM` / `HH:MM`) oder liefert `default`."""
    cleaned = (raw or "").strip()
    match = _DAILY_TIME_RE.match(cleaned)
    if match is None:
        return default
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return default
    return f"{hour:02d}:{minute:02d}"


def normalize_full_hour_time(raw: str, default: str = DEFAULT_DAILY_UPLOAD_TIME) -> str:
    """Normalisiert eine Uhrzeit auf die volle Stunde (`HH:00`)."""
    normalized = normalize_daily_time(raw, default=default)
    hour = int(normalized.split(":", 1)[0])
    return f"{hour:02d}:00"


def resolve_schedule_timezone(tz_name: str) -> tuple[ZoneInfo, str]:
    """Löst eine IANA-Zeitzone sicher mit Fallback auf Standard-Zeitzone/UTC auf."""
    candidates = (
        (tz_name or "").strip(),
        DEFAULT_SCHEDULE_TIMEZONE,
        "UTC",
    )
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate), candidate
        except ZoneInfoNotFoundError:
            continue
    raise ZoneInfoNotFoundError("Keine gültige Zeitzone (inkl. UTC) verfügbar.")


def get_local_today_str(settings: AppSettings, now_utc: datetime | None = None) -> str:
    """Liefert das heutige Datum (`YYYY-MM-DD`) in der konfigurierten Zeitzone."""
    current = now_utc or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    tz_obj, _ = resolve_schedule_timezone(settings.schedule_timezone)
    return current.astimezone(tz_obj).date().isoformat()


def is_daily_upload_due(
    settings: AppSettings,
    now_utc: datetime | None = None,
    *,
    has_queued_videos: bool = True,
) -> tuple[bool, str, str]:
    """Prüft, ob heute ein Auto-Upload oder eine einmalige Leer-Meldung fällig ist."""
    current = now_utc or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)

    tz_obj, tz_label = resolve_schedule_timezone(settings.schedule_timezone)
    now_local = current.astimezone(tz_obj)
    today_local = now_local.date().isoformat()

    if not settings.auto_upload_enabled:
        return False, today_local, "Automatischer Upload ist deaktiviert."

    if settings.last_auto_upload_date.strip() == today_local:
        return False, today_local, f"Heute ({today_local}) bereits ein Video hochgeladen."

    if today_local in set(settings.skipped_upload_dates):
        return False, today_local, f"Heute ({today_local}) ist als übersprungener Tag markiert."

    target_str = normalize_daily_time(settings.daily_upload_time)
    target_hour, target_minute = (int(part) for part in target_str.split(":"))

    if (now_local.hour, now_local.minute) < (target_hour, target_minute):
        return (
            False,
            today_local,
            f"Noch nicht fällig ({now_local:%H:%M} < {target_str} {tz_label}).",
        )

    if not has_queued_videos and settings.last_empty_notice_date.strip() == today_local:
        return (
            False,
            today_local,
            f"Queue leer und heute ({today_local}) bereits benachrichtigt.",
        )

    return True, today_local, f"Fällig ({now_local:%H:%M} >= {target_str} {tz_label})."


def compute_scheduled_upload_datetimes(
    settings: AppSettings,
    count: int,
    now_utc: datetime | None = None,
) -> list[datetime]:
    """Berechnet die geplanten lokalen Upload-Zeitpunkte unter Berücksichtigung übersprungener Tage."""
    if count <= 0:
        return []
    current = now_utc or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)

    tz_obj, _ = resolve_schedule_timezone(settings.schedule_timezone)
    now_local = current.astimezone(tz_obj)
    today_local = now_local.date()

    target_str = normalize_daily_time(settings.daily_upload_time)
    hour, minute = (int(part) for part in target_str.split(":"))

    already_uploaded_today = settings.last_auto_upload_date.strip() == today_local.isoformat()
    candidate_day = today_local + timedelta(days=1) if already_uploaded_today else today_local
    skipped = set(settings.skipped_upload_dates)

    scheduled: list[datetime] = []
    while len(scheduled) < count:
        if candidate_day.isoformat() not in skipped:
            scheduled.append(
                datetime(
                    candidate_day.year,
                    candidate_day.month,
                    candidate_day.day,
                    hour,
                    minute,
                    tzinfo=tz_obj,
                )
            )
        candidate_day += timedelta(days=1)
    return scheduled
