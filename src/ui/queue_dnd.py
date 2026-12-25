"""Bidirectional Components v2 drag-and-drop queue list with clickable thumbnails."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import streamlit as st

from src.config.constants import DRIVE_WEB_URL_TEMPLATE
from src.config.settings import AppSettings
from src.domain.models import VideoQueueItem
from src.security.sanitization import sanitize_display_url
from src.ui.formatters import (
    format_bytes,
    format_duration,
    format_recorded_at,
    format_resolution,
    format_scheduled_upload_parts,
    normalize_thumbnail_data_uri,
)
from src.ui.queue_dnd_css import QUEUE_DND_CSS
from src.ui.queue_dnd_js import QUEUE_DND_JS
from src.worker.pipeline import is_video_short

logger = logging.getLogger(__name__)
_COMPONENT_NAME = "ytbot_queue_dnd"
_LAST_EVENT_ID_KEY = "ytbot_queue_last_dnd_event_id"
_VALID_ACTIONS = frozenset({"reorder", "skip_day", "delete"})
_COMPONENT_RENDERER: Any = None


@dataclass(frozen=True)
class QueueDndEvent:
    """Validated user interaction emitted by the drag-and-drop queue list."""

    event_id: str
    action_type: str
    video_id: str = ""
    date_iso: str = ""
    ordered_ids: tuple[str, ...] = ()


def _noop_callback() -> None:
    return None


def _get_queue_dnd_component() -> Any:
    global _COMPONENT_RENDERER
    if _COMPONENT_RENDERER is None and hasattr(st, "components") and hasattr(st.components, "v2"):
        _COMPONENT_RENDERER = st.components.v2.component(
            _COMPONENT_NAME,
            html='<div class="ytq-root"></div>',
            css=QUEUE_DND_CSS,
            js=QUEUE_DND_JS,
            isolate_styles=True,
        )
    return _COMPONENT_RENDERER


def build_queue_card_payloads(
    queued: Sequence[VideoQueueItem],
    scheduled_datetimes: Sequence[datetime],
    settings: AppSettings,
) -> list[dict[str, Any]]:
    """Serializes queue cards with sanitized URLs and validated base64 thumbnails."""
    payloads: list[dict[str, Any]] = []
    for idx, (video, sched_dt) in enumerate(zip(queued, scheduled_datetimes, strict=True), start=1):
        drive_url = sanitize_display_url(
            video.drive_web_url or DRIVE_WEB_URL_TEMPLATE.format(file_id=video.drive_file_id)
        )
        thumb_uri = normalize_thumbnail_data_uri(video.thumbnail_b64) or ""
        upload_base = ""
        upload_countdown = ""
        upload_ts_ms: int | None = None
        upload_urgency = ""
        if settings.auto_upload_enabled:
            upload_base, maybe_countdown = format_scheduled_upload_parts(
                sched_dt,
                tz_name=settings.schedule_timezone,
            )
            if upload_base.startswith("Heute"):
                upload_urgency = "today"
            elif upload_base.startswith("Morgen"):
                upload_urgency = "tomorrow"
            if maybe_countdown is not None:
                upload_countdown = maybe_countdown
                upload_ts_ms = int(sched_dt.timestamp() * 1000)

        payloads.append(
            {
                "id": video.id,
                "position": idx,
                "filename": video.filename,
                "isShort": is_video_short(video),
                "driveUrl": drive_url,
                "thumbUri": thumb_uri,
                "recordedText": format_recorded_at(
                    video.recorded_at,
                    tz_name=settings.schedule_timezone,
                ),
                "resolutionText": format_resolution(video.width, video.height),
                "durationText": format_duration(video.duration_seconds),
                "sizeText": format_bytes(video.size_bytes),
                "locationName": (video.location_name or "").strip(),
                "uploadBase": upload_base,
                "uploadCountdown": upload_countdown,
                "uploadTsMs": upload_ts_ms,
                "uploadUrgency": upload_urgency,
                "schedDateIso": sched_dt.date().isoformat(),
            }
        )
    return payloads


def parse_queue_dnd_event(raw: Any) -> QueueDndEvent | None:
    """Validates and normalizes a raw event payload from the JS queue component."""
    if not isinstance(raw, dict):
        return None
    action_type = str(raw.get("type") or "").strip().lower()
    if action_type not in _VALID_ACTIONS:
        return None
    event_id = str(raw.get("eventId") or "").strip()
    if not event_id:
        return None

    video_id = str(raw.get("videoId") or "").strip()
    date_iso = str(raw.get("dateIso") or "").strip()
    raw_order = raw.get("order")
    ordered_ids = (
        tuple(str(item).strip() for item in raw_order if str(item or "").strip())
        if isinstance(raw_order, list)
        else ()
    )
    if action_type == "reorder" and not ordered_ids:
        return None
    if action_type in {"skip_day", "delete"} and not video_id:
        return None
    if action_type == "skip_day" and not date_iso:
        return None

    return QueueDndEvent(
        event_id=event_id,
        action_type=action_type,
        video_id=video_id,
        date_iso=date_iso,
        ordered_ids=ordered_ids,
    )


def consume_pending_queue_reorder(account_id: str) -> QueueDndEvent | None:
    """Consumes a pending drag-and-drop reorder event from session state before querying."""
    raw_state = st.session_state.get(f"ytbot_queue_dnd_{account_id}")
    raw_action = raw_state.get("action") if raw_state is not None and hasattr(raw_state, "get") else None
    event = parse_queue_dnd_event(raw_action)
    if event is None or event.action_type != "reorder":
        return None
    if st.session_state.get(_LAST_EVENT_ID_KEY) == event.event_id:
        return None
    st.session_state[_LAST_EVENT_ID_KEY] = event.event_id
    return event


def render_draggable_queue_list(
    queued: Sequence[VideoQueueItem],
    scheduled_datetimes: Sequence[datetime],
    settings: AppSettings,
    *,
    account_id: str,
) -> QueueDndEvent | None:
    """Mounts the interactive drag-and-drop queue list and returns any new event."""
    component = _get_queue_dnd_component()
    if component is None:
        return None
    payload = {
        "autoUploadEnabled": bool(settings.auto_upload_enabled),
        "items": build_queue_card_payloads(queued, scheduled_datetimes, settings),
    }
    try:
        result = component(
            key=f"ytbot_queue_dnd_{account_id}",
            data=payload,
            on_action_change=_noop_callback,
        )
    except Exception as exc:
        logger.debug("Queue DnD component could not be mounted: %s", exc)
        return None

    raw_action = result.get("action") if result is not None and hasattr(result, "get") else None
    event = parse_queue_dnd_event(raw_action)
    if event is None:
        return None
    if st.session_state.get(_LAST_EVENT_ID_KEY) == event.event_id:
        return None
    st.session_state[_LAST_EVENT_ID_KEY] = event.event_id
    return event
