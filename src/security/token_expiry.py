"""Auswertung und Formatierung der Google OAuth Refresh-Token-Ablaufzeit."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.config.constants import (
    DEFAULT_SCHEDULE_TIMEZONE,
    DISPLAY_DATETIME_FORMAT,
    GERMAN_WEEKDAYS_SHORT,
    OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED,
    OAUTH_TOKEN_EXPIRY_STAGE_NONE,
    OAUTH_TOKEN_EXPIRY_STAGE_URGENT,
    OAUTH_TOKEN_EXPIRY_STAGE_WARNING,
    OAUTH_TOKEN_EXPIRY_URGENT_HOURS,
    OAUTH_TOKEN_EXPIRY_WARNING_HOURS,
)
from src.domain.models import GoogleAccountRecord

_STAGE_RANK: dict[str, int] = {
    OAUTH_TOKEN_EXPIRY_STAGE_NONE: 0,
    OAUTH_TOKEN_EXPIRY_STAGE_WARNING: 1,
    OAUTH_TOKEN_EXPIRY_STAGE_URGENT: 2,
    OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED: 3,
}


@dataclass(frozen=True)
class TokenExpiryStatus:
    """Ausgewerteter Ablaufstatus eines Google OAuth Refresh Tokens."""

    expires_at_utc: datetime | None
    remaining_seconds: int | None
    stage: str
    is_expiring_soon: bool
    is_urgent: bool
    is_expired: bool


def _normalize_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_utc_iso(raw: str | None) -> datetime | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    normalized = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_refresh_token_expires_at(
    token_payload: Mapping[str, object],
    *,
    now_utc: datetime | None = None,
) -> str | None:
    """Berechnet den UTC-Ablaufzeitpunkt aus `refresh_token_expires_in` der Token-Antwort."""
    raw_seconds = token_payload.get("refresh_token_expires_in")
    if raw_seconds is None or isinstance(raw_seconds, bool):
        return None
    try:
        seconds = int(float(str(raw_seconds).strip()))
    except ValueError:
        return None
    if seconds <= 0:
        return None
    base_now = _normalize_utc(now_utc).replace(microsecond=0)
    return (base_now + timedelta(seconds=seconds)).isoformat()


def evaluate_token_expiry(
    account: GoogleAccountRecord,
    *,
    now_utc: datetime | None = None,
) -> TokenExpiryStatus:
    """Ermittelt Restlaufzeit und Eskalationsstufe des Refresh Tokens eines Kontos."""
    expires_at_utc = _parse_utc_iso(account.refresh_token_expires_at)
    if expires_at_utc is None:
        return TokenExpiryStatus(
            expires_at_utc=None,
            remaining_seconds=None,
            stage=OAUTH_TOKEN_EXPIRY_STAGE_NONE,
            is_expiring_soon=False,
            is_urgent=False,
            is_expired=False,
        )

    current_utc = _normalize_utc(now_utc)
    remaining_seconds = int((expires_at_utc - current_utc).total_seconds())

    if remaining_seconds <= 0:
        stage = OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED
    elif remaining_seconds <= OAUTH_TOKEN_EXPIRY_URGENT_HOURS * 3600:
        stage = OAUTH_TOKEN_EXPIRY_STAGE_URGENT
    elif remaining_seconds <= OAUTH_TOKEN_EXPIRY_WARNING_HOURS * 3600:
        stage = OAUTH_TOKEN_EXPIRY_STAGE_WARNING
    else:
        stage = OAUTH_TOKEN_EXPIRY_STAGE_NONE

    return TokenExpiryStatus(
        expires_at_utc=expires_at_utc,
        remaining_seconds=remaining_seconds,
        stage=stage,
        is_expiring_soon=stage in {OAUTH_TOKEN_EXPIRY_STAGE_WARNING, OAUTH_TOKEN_EXPIRY_STAGE_URGENT},
        is_urgent=stage == OAUTH_TOKEN_EXPIRY_STAGE_URGENT,
        is_expired=stage == OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED,
    )


def should_send_expiry_reminder(
    account: GoogleAccountRecord,
    status: TokenExpiryStatus,
) -> bool:
    """Prüft anhand der bereits gemeldeten Stufe, ob eine neue Erinnerung fällig ist."""
    target_rank = _STAGE_RANK.get(status.stage, 0)
    if target_rank <= 0:
        return False
    notified_rank = _STAGE_RANK.get((account.token_expiry_notified_stage or "").strip(), 0)
    return target_rank > notified_rank


def format_remaining_duration_de(remaining_seconds: int) -> str:
    """Formatiert eine Restlaufzeit in Sekunden lesbar auf Deutsch."""
    if remaining_seconds <= 0:
        return "abgelaufen"
    if remaining_seconds < 3600:
        return "weniger als 1 Std."
    total_hours = remaining_seconds // 3600
    if remaining_seconds < 86400:
        return f"ca. {total_hours} Std."
    days, rem_hours = divmod(total_hours, 24)
    day_word = "Tag" if days == 1 else "Tage"
    if rem_hours == 0:
        return f"ca. {days} {day_word}"
    return f"ca. {days} {day_word} {rem_hours} Std."


def _resolve_timezone(tz_name: str) -> ZoneInfo:
    for candidate in (tz_name.strip(), DEFAULT_SCHEDULE_TIMEZONE):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except ZoneInfoNotFoundError:
            continue
    return ZoneInfo("UTC")


def format_expiry_timestamp_local(
    expires_at_utc: datetime,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
) -> str:
    """Formatiert einen UTC-Ablaufzeitpunkt in der Ziel-Zeitzone als `Mo, TT.MM.JJJJ - HH:MM`."""
    tz_obj = _resolve_timezone(tz_name)
    local_dt = _normalize_utc(expires_at_utc).astimezone(tz_obj)
    weekday = GERMAN_WEEKDAYS_SHORT[local_dt.weekday()]
    return f"{weekday}, {local_dt.strftime(DISPLAY_DATETIME_FORMAT)}"
