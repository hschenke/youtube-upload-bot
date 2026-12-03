"""Ansicht für hochgeladene YouTube-Videos und Bot-Läufe des aktiven Kontos."""

from __future__ import annotations

import streamlit as st

from src.config.constants import DEFAULT_SCHEDULE_TIMEZONE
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
        uploaded = repository.list_videos(
            status=VideoQueueStatus.UPLOADED,
            limit=100,
            account_id=current_account.account_id,
        )
        st.subheader(f"Hochgeladene Videos ({len(uploaded)})")
        if not uploaded:
            st.info("Noch keine Videos für dieses Konto hochgeladen.")
        else:
            for item in uploaded:
                title = item.generated_title or item.title_override or item.filename
                col_thumb, col_info, col_meta, col_link = st.columns(
                    [0.7, 2.7, 1.3, 1.1],
                    vertical_alignment="center",
                )
                with col_thumb:
                    thumb_bytes = decode_thumbnail_bytes(item.thumbnail_b64)
                    if thumb_bytes:
                        st.image(thumb_bytes, width="stretch")
                    else:
                        st.markdown('<div class="ytbot-thumb-placeholder">🎬</div>', unsafe_allow_html=True)

                kind_badge = "📱 Short" if item.matched_profile == "shorts" else "🖥️ Video"
                col_info.markdown(
                    f"**{title}**  \n`{item.filename}` • {kind_badge} • "
                    f"Aufnahme: {format_recorded_at(item.recorded_at, tz_name=tz_name)}"
                )
                trash_label = "🗑️ Drive bereinigt" if item.drive_trashed else "📁 Noch in Drive"
                col_meta.caption(f"Länge: {format_duration(item.duration_seconds)}  \n{trash_label}")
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
