"""Ansicht für hochgeladene YouTube-Videos (mit Lazy-View-Counts) und Bot-Läufe."""

from __future__ import annotations

import html
import logging
from typing import Any

import streamlit as st

from src.config.constants import DEFAULT_SCHEDULE_TIMEZONE
from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.security.sanitization import sanitize_display_url
from src.storage.repository import SqlBotRepository
from src.ui.formatters import (
    format_datetime_display,
    format_duration,
    format_recorded_at,
    format_run_status_badge,
    format_view_count,
    normalize_thumbnail_data_uri,
)
from src.ui.state import (
    get_cached_history_snapshot,
    invalidate_history_cache,
    invalidate_youtube_views_cache,
    peek_cached_youtube_views,
    store_cached_youtube_views,
)

logger = logging.getLogger(__name__)


def _render_views_html(views: int | None) -> str:
    label = format_view_count(views)
    if views is None or views < 0:
        return f'<div class="ytbot-hist-views ytbot-hist-views--muted">{html.escape(label)}</div>'
    return f'<div class="ytbot-hist-views">👁️ {html.escape(label)}</div>'


def _render_clickable_thumbnail(thumb_data_uri: str | None, safe_youtube_url: str | None) -> str:
    if thumb_data_uri:
        inner_html = f'<img class="ytbot-hist-thumb" src="{thumb_data_uri}" loading="lazy" decoding="async" alt="" />'
    else:
        inner_html = '<div class="ytbot-hist-thumb-empty">🎬</div>'

    if safe_youtube_url and safe_youtube_url != "#":
        escaped_url = html.escape(safe_youtube_url, quote=True)
        return (
            f'<a class="ytbot-hist-thumb-link" href="{escaped_url}" '
            f'target="_blank" rel="noopener noreferrer" title="Auf YouTube öffnen">'
            f"{inner_html}"
            f'<span class="ytbot-hist-play-badge" aria-hidden="true">▶</span>'
            f"</a>"
        )
    return f'<div class="ytbot-hist-thumb-wrap">{inner_html}</div>'


def _fetch_youtube_view_counts(
    settings: AppSettings,
    repository: SqlBotRepository,
    account_id: str,
    video_ids: list[str],
) -> dict[str, int]:
    creds = GoogleOAuthCredentialProvider(
        settings,
        repository=repository,
        account_id=account_id,
    )
    return YouTubeUploaderClient(creds).get_video_view_counts(video_ids)


def render_history_view(
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    tz_name: str = DEFAULT_SCHEDULE_TIMEZONE,
    settings: AppSettings | None = None,
) -> None:
    total_uploaded, uploaded, runs = get_cached_history_snapshot(
        repository,
        current_account.account_id,
    )
    video_ids = [
        item.youtube_video_id.strip()
        for item in uploaded
        if (item.youtube_video_id or "").strip()
    ]
    cached_views, views_cache_hit = peek_cached_youtube_views(
        current_account.account_id,
        video_ids,
    )
    view_slots: dict[str, list[Any]] = {}

    with st.container(border=True):
        count_label = (
            f"{len(uploaded)} / {total_uploaded}"
            if total_uploaded > len(uploaded)
            else str(total_uploaded)
        )
        col_head, col_refresh = st.columns([4.4, 0.6], vertical_alignment="center")
        col_head.subheader(f"Hochgeladene Videos ({count_label})")
        if col_refresh.button(
            "🔄",
            key=f"ytbot_hist_refresh_{current_account.account_id}",
            help="Historie & Aufrufe aktualisieren",
            width="stretch",
        ):
            invalidate_history_cache(current_account.account_id)
            invalidate_youtube_views_cache(current_account.account_id)
            st.rerun()

        if not uploaded:
            st.info("Noch keine Videos für dieses Konto hochgeladen.")
        else:
            for idx, item in enumerate(uploaded):
                if idx > 0:
                    st.markdown('<hr class="ytbot-hist-divider" />', unsafe_allow_html=True)

                title = item.generated_title or item.title_override or item.filename
                safe_url = sanitize_display_url(item.youtube_url) if item.youtube_url else None
                col_thumb, col_info, col_views = st.columns(
                    [0.62, 3.38, 1.0],
                    vertical_alignment="center",
                )

                with col_thumb:
                    thumb_uri = normalize_thumbnail_data_uri(item.thumbnail_b64)
                    st.markdown(
                        _render_clickable_thumbnail(thumb_uri, safe_url),
                        unsafe_allow_html=True,
                    )

                kind_badge = "📱 Short" if item.matched_profile == "shorts" else "🖥️ Video"
                upload_str = format_datetime_display(
                    item.uploaded_at or item.updated_at,
                    tz_name=tz_name,
                )
                rec_str = format_recorded_at(item.recorded_at, tz_name=tz_name)
                dur_str = format_duration(item.duration_seconds)

                escaped_title = html.escape(title)
                if safe_url and safe_url != "#":
                    title_html = (
                        f'<a class="ytbot-hist-title-link" href="{html.escape(safe_url, quote=True)}" '
                        f'target="_blank" rel="noopener noreferrer">{escaped_title}</a>'
                    )
                else:
                    title_html = escaped_title

                col_info.markdown(
                    f'<div class="ytbot-hist-title" title="{html.escape(title, quote=True)}">'
                    f"{title_html}</div>"
                    f'<div class="ytbot-hist-meta">⬆️ {html.escape(upload_str)} • '
                    f"📅 {html.escape(rec_str)} • {kind_badge} • ⏱️ {html.escape(dur_str)}</div>",
                    unsafe_allow_html=True,
                )

                view_slot = col_views.empty()
                vid = (item.youtube_video_id or "").strip()
                if not vid:
                    view_slot.markdown(_render_views_html(None), unsafe_allow_html=True)
                elif views_cache_hit:
                    count_val = cached_views.get(vid) if isinstance(cached_views, dict) else None
                    view_slot.markdown(_render_views_html(count_val), unsafe_allow_html=True)
                else:
                    view_slot.markdown(
                        '<div class="ytbot-views-skeleton" aria-label="Lade Aufrufe"></div>',
                        unsafe_allow_html=True,
                    )
                    view_slots.setdefault(vid, []).append(view_slot)

    with st.container(border=True):
        st.subheader("Letzte Bot-Läufe")
        if not runs:
            st.caption("Noch keine Läufe für dieses Konto protokolliert.")
        else:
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
                }
                for r in runs
            ]
            st.dataframe(rows, width="stretch", hide_index=True)

    # Erst nach vollständigem Rendern beider Cards Aufrufzahlen nachladen (unterbricht Seitenwechsel nie).
    if not views_cache_hit and video_ids:
        if settings is None:
            for slots in view_slots.values():
                for slot in slots:
                    slot.markdown(_render_views_html(None), unsafe_allow_html=True)
            return

        try:
            fetched_views = _fetch_youtube_view_counts(
                settings,
                repository,
                current_account.account_id,
                video_ids,
            )
            store_cached_youtube_views(
                current_account.account_id,
                video_ids,
                fetched_views,
                is_error=False,
            )
            for vid, slots in view_slots.items():
                rendered = _render_views_html(fetched_views.get(vid))
                for slot in slots:
                    slot.markdown(rendered, unsafe_allow_html=True)
        except (BotError, Exception) as exc:
            logger.warning("YouTube-Aufrufzahlen konnten nicht nachgeladen werden: %s", exc)
            store_cached_youtube_views(
                current_account.account_id,
                video_ids,
                {},
                is_error=True,
            )
            fallback_html = _render_views_html(None)
            for slots in view_slots.values():
                for slot in slots:
                    slot.markdown(fallback_html, unsafe_allow_html=True)
