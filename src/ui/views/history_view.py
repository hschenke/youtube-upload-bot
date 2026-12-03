"""Ansicht für hochgeladene YouTube-Videos und Bot-Läufe des aktiven Kontos."""

from __future__ import annotations

import base64
import html

import streamlit as st

from src.config.constants import DEFAULT_SCHEDULE_TIMEZONE, HISTORY_UPLOADED_DISPLAY_LIMIT
from src.domain.enums import VideoQueueStatus
from src.domain.models import GoogleAccountRecord
from src.security.sanitization import sanitize_display_url
from src.storage.repository import SqlBotRepository
from src.ui.formatters import (
    decode_thumbnail_bytes,
    format_datetime_display,
    format_duration,
    format_recorded_at,
    format_run_status_badge,
)


def render_history_view(
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
) -> None:
    with st.container(border=True):
        total_uploaded = repository.count_videos(
            status=VideoQueueStatus.UPLOADED,
            account_id=current_account.account_id,
        )
        uploaded = repository.list_videos(
            status=VideoQueueStatus.UPLOADED,
            limit=HISTORY_UPLOADED_DISPLAY_LIMIT,
            account_id=current_account.account_id,
        )
        count_label = (
            f"{len(uploaded)} / {total_uploaded}"
            if total_uploaded > len(uploaded)
            else str(total_uploaded)
        )
        st.subheader(f"Hochgeladene Videos ({count_label})")
        if not uploaded:
            st.info("Noch keine Videos für dieses Konto hochgeladen.")
        else:
            for idx, item in enumerate(uploaded):
                if idx > 0:
                    st.markdown('<hr class="ytbot-hist-divider" />', unsafe_allow_html=True)
                title = item.generated_title or item.title_override or item.filename
                col_thumb, col_info, col_link = st.columns(
                    [0.45, 3.85, 0.85],
                    vertical_alignment="center",
                )
                with col_thumb:
                    thumb_bytes = decode_thumbnail_bytes(item.thumbnail_b64)
                    if thumb_bytes:
                        clean_b64 = base64.b64encode(thumb_bytes).decode("ascii")
                        st.markdown(
                            f'<img class="ytbot-hist-thumb" src="data:image/jpeg;base64,{clean_b64}" alt="" />',
                            unsafe_allow_html=True,
                        )
                    else:
                        st.markdown(
                            '<div class="ytbot-hist-thumb-empty">🎬</div>',
                            unsafe_allow_html=True,
                        )

                kind_badge = "📱 Short" if item.matched_profile == "shorts" else "🖥️ Video"
                upload_str = format_datetime_display(
                    item.uploaded_at or item.updated_at,
                    tz_name=tz_name,
                )
                rec_str = format_recorded_at(item.recorded_at, tz_name=tz_name)
                dur_str = format_duration(item.duration_seconds)
                col_info.markdown(
                    f'<div class="ytbot-hist-title">{html.escape(title)}</div>'
                    f'<div class="ytbot-hist-meta">⬆️ {html.escape(upload_str)} • '
                    f'📅 {html.escape(rec_str)} • {kind_badge} • ⏱️ {html.escape(dur_str)}</div>',
                    unsafe_allow_html=True,
                )
                if item.youtube_url:
                    col_link.link_button(
                        "▶️ YouTube",
                        sanitize_display_url(item.youtube_url),
                        width="stretch",
                    )

    with st.container(border=True):
        st.subheader("Letzte Bot-Läufe")
        runs = repository.list_upload_runs(
            limit=30,
            account_id=current_account.account_id,
        )
        if not runs:
            st.caption("Noch keine Läufe für dieses Konto protokolliert.")
            return

        rows = [
            {
                "Zeitpunkt": format_datetime_display(r.started_at, tz_name=tz_name),
                "Status": format_run_status_badge(r.status),
                "Quelle": r.trigger_source.value,
                "Modus": r.profile_name,
                "Dry-Run": "Ja" if r.dry_run else "Nein",
                "Gescannt": r.scanned_count,
                "Passend": r.eligible_count,
                "Hochgeladen": r.uploaded_count,
                "Fehler": r.failed_count,
                "Zusammenfassung": r.summary_message,
            }
            for r in runs
        ]
        st.dataframe(rows, width="stretch", hide_index=True)
