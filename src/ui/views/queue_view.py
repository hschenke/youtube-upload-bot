"""Hauptansicht: Multi-Account Queue, Cross-Account Picker, Vorschau & Auto-Upload."""

from __future__ import annotations

import html
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import streamlit as st

from src.config.constants import DEFAULT_STAGING_FOLDER_NAME, DRIVE_WEB_URL_TEMPLATE
from src.config.settings import AppSettings
from src.domain.enums import RunStatus, TriggerSource, VideoQueueStatus
from src.domain.exceptions import BotError
from src.domain.models import (
    GoogleAccountRecord,
    PickerSelectionResult,
    PickerSessionInfo,
    VideoQueueItem,
)
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.media.probe import (
    compute_file_sha256,
    extract_video_thumbnail_b64,
    probe_video_file,
    resolve_probe_location_name,
)
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.security.sanitization import (
    get_safe_filepath,
    sanitize_display_url,
    sanitize_filename,
    validate_picker_open_url,
)
from src.storage.repository import SqlBotRepository
from src.ui.formatters import (
    format_bytes,
    format_duration,
    format_iso_date_with_weekday,
    format_recorded_at,
    format_resolution,
    format_scheduled_upload_parts,
    format_status_badge,
    normalize_thumbnail_data_uri,
)
from src.ui.nav_transition import render_page_skeleton_html
from src.ui.state import (
    get_cached_queue_snapshot,
    invalidate_app_cache,
    invalidate_history_cache,
    invalidate_queue_cache,
    invalidate_youtube_views_cache,
    peek_cached_queue_snapshot,
)
from src.worker.pipeline import ImportSummary, UploadPipelineService, is_video_short
from src.worker.schedule import (
    compute_scheduled_upload_datetimes,
    get_local_today_str,
    parse_skipped_upload_dates,
)

_PICKER_SESSION_KEY = "ytbot_queue_picker_session"
_QUEUE_SOURCE_KEY = "ytbot_queue_import_source"
_SOURCE_GOOGLE_PHOTOS = "📸 Google Fotos"
_SOURCE_LOCAL = "📁 Lokal"
_SOURCE_OPTIONS = (_SOURCE_LOCAL, _SOURCE_GOOGLE_PHOTOS)
_QUEUE_FLASH_KEY = "ytbot_queue_flash"
_PC_UPLOADER_NONCE_KEY = "ytbot_pc_uploader_nonce"
_CLEAR_ALL_CONFIRM_KEY = "ytbot_queue_confirm_clear_all"
_LOCAL_BATCH_WARN_BYTES = 500 * 1024 * 1024


def _set_flash(level: str, message: str) -> None:
    st.session_state[_QUEUE_FLASH_KEY] = (level, message)


def _render_flash_banner() -> None:
    flash = st.session_state.pop(_QUEUE_FLASH_KEY, None)
    if not (isinstance(flash, tuple) and len(flash) == 2):
        return
    level, msg = flash
    if level == "success":
        st.success(msg)
    elif level == "warning":
        st.warning(msg)
    elif level == "info":
        st.info(msg)
    else:
        st.error(msg)


def _account_label(account: GoogleAccountRecord) -> str:
    channel = (account.youtube_channel_title or "").strip()
    return f"{channel} ({account.email})" if channel else account.email


def _format_import_summary_text(
    summary: ImportSummary,
    ignored_non_videos: int = 0,
) -> tuple[str, str]:
    parts: list[str] = []
    if summary.imported_count > 0:
        parts.append(f"{summary.imported_count} Video(s) in die Queue gelegt")
    if summary.skipped_duplicates > 0:
        parts.append(f"{summary.skipped_duplicates} Duplikat(e) übersprungen")
    if ignored_non_videos > 0:
        parts.append(f"{ignored_non_videos} Foto(s) herausgefiltert")
    if summary.failed_count > 0:
        parts.append(f"{summary.failed_count} Fehler beim Import")

    text = " • ".join(parts) if parts else "Keine neuen Videos übernommen."
    level = (
        "success"
        if summary.imported_count > 0 and summary.failed_count == 0
        else ("warning" if summary.failed_count == 0 else "error")
    )
    return level, text


def _complete_picker_import(
    settings: AppSettings,
    repository: SqlBotRepository,
    picker: GooglePhotosPickerClient,
    *,
    session_id: str,
    target_account_id: str,
    picker_account_id: str,
    selection: PickerSelectionResult,
) -> None:
    if not selection.videos:
        picker.delete_session(session_id)
        st.session_state.pop(_PICKER_SESSION_KEY, None)
        if selection.ignored_non_video_count > 0:
            _set_flash(
                "warning",
                f"Es wurden nur {selection.ignored_non_video_count} Foto(s) gewählt – keine Videos übernommen.",
            )
        else:
            _set_flash("info", "Keine Videos in Google Fotos ausgewählt.")
        st.rerun(scope="app")

    bar = st.progress(0.0, text="Übertrage ausgewählte Videos in die Queue...")

    def _on_progress(step_idx: int, total: int, filename: str) -> None:
        bar.progress(
            min(1.0, (step_idx - 1) / max(1, total)),
            text=f"Importiere {step_idx}/{total}: {filename}",
        )

    pipeline = UploadPipelineService(
        settings,
        repository,
        account_id=target_account_id,
        picker_account_id=picker_account_id,
        picker_client=picker,
    )
    summary = pipeline.import_picked_videos(
        session_id,
        selection.videos,
        progress_callback=_on_progress,
    )
    bar.progress(1.0, text="Fertig!")
    st.session_state.pop(_PICKER_SESSION_KEY, None)
    invalidate_queue_cache(target_account_id)
    level, msg = _format_import_summary_text(summary, selection.ignored_non_video_count)
    _set_flash(level, msg)
    st.rerun(scope="app")


def _read_active_picker_state(current_account: GoogleAccountRecord) -> dict[str, object] | None:
    raw = st.session_state.get(_PICKER_SESSION_KEY)
    if isinstance(raw, dict):
        if raw.get("target_account_id") == current_account.account_id and isinstance(
            raw.get("session"), PickerSessionInfo
        ):
            return raw
        st.session_state.pop(_PICKER_SESSION_KEY, None)
    elif isinstance(raw, PickerSessionInfo):
        st.session_state.pop(_PICKER_SESSION_KEY, None)
    return None


def _render_google_photos_importer(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    account_map = {acc.account_id: acc for acc in accounts}
    account_map.setdefault(current_account.account_id, current_account)
    picker_state = _read_active_picker_state(current_account)

    if picker_state is None:
        account_ids = [acc.account_id for acc in accounts] or [current_account.account_id]
        default_idx = (
            account_ids.index(current_account.account_id)
            if current_account.account_id in account_ids
            else 0
        )

        if len(account_ids) > 1:
            col_src, col_max, col_btn = st.columns([1.8, 0.9, 1.8], vertical_alignment="bottom")
            source_account_id = col_src.selectbox(
                "Google-Fotos-Quelle",
                options=account_ids,
                index=default_idx,
                format_func=lambda aid: _account_label(account_map[aid]),
                key=f"ytbot_picker_source_{current_account.account_id}",
            )
        else:
            source_account_id = current_account.account_id
            col_max, col_btn = st.columns([1.0, 2.8], vertical_alignment="bottom")

        max_items = col_max.number_input(
            "Max. Videos",
            min_value=1,
            max_value=100,
            value=25,
            key="ytbot_picker_max_items",
        )
        start_clicked = col_btn.button(
            "📸 Google Fotos wählen",
            type="primary",
            width="stretch",
        )

        if source_account_id != current_account.account_id:
            src_lbl = html.escape(_account_label(account_map[source_account_id]))
            tgt_lbl = html.escape(_account_label(current_account))
            st.markdown(
                f'<div class="ytbot-cross-badge">🔀 Cross-Account: Fotos aus <b>{src_lbl}</b> → Queue von <b>{tgt_lbl}</b></div>',
                unsafe_allow_html=True,
            )

        status_box = st.container()
        if start_clicked:
            source_creds = GoogleOAuthCredentialProvider(
                settings,
                repository=repository,
                account_id=source_account_id,
            )
            picker = GooglePhotosPickerClient(source_creds)
            with status_box, st.spinner("Starte Google-Fotos-Auswahl..."):
                try:
                    new_session = picker.create_session(max_item_count=int(max_items))
                    st.session_state[_PICKER_SESSION_KEY] = {
                        "session": new_session,
                        "source_account_id": source_account_id,
                        "source_label": _account_label(account_map[source_account_id]),
                        "target_account_id": current_account.account_id,
                    }
                    st.rerun()
                except BotError as exc:
                    st.error(f"Google-Fotos-Session fehlgeschlagen: {exc}")
        return

    session_info: PickerSessionInfo = picker_state["session"]  # type: ignore[assignment]
    source_account_id = str(picker_state["source_account_id"])
    source_label = str(picker_state["source_label"])
    picker = GooglePhotosPickerClient(
        GoogleOAuthCredentialProvider(
            settings,
            repository=repository,
            account_id=source_account_id,
        )
    )

    if source_account_id != current_account.account_id:
        st.markdown(
            f'<div class="ytbot-cross-badge">🔀 Cross-Account aktiv: Fotos aus <b>{html.escape(source_label)}</b> → Queue von <b>{html.escape(_account_label(current_account))}</b></div>',
            unsafe_allow_html=True,
        )

    safe_autoclose = validate_picker_open_url(session_info.autoclose_picker_uri)
    col_open, col_cancel = st.columns([2.8, 1.0], vertical_alignment="center")
    with col_open:
        if safe_autoclose == "#":
            link_invalid = True
        else:
            link_invalid = False
            st.link_button(
                "🔗 Google Fotos öffnen & Videos wählen",
                safe_autoclose,
                type="primary",
                width="stretch",
            )
    cancel_clicked = col_cancel.button("✖️ Abbrechen", width="stretch")

    status_box = st.container()
    if link_invalid:
        status_box.error("Ungültige Google-Picker-URL erhalten.")
    if cancel_clicked:
        picker.delete_session(session_info.session_id)
        st.session_state.pop(_PICKER_SESSION_KEY, None)
        st.rerun()

    @st.fragment(run_every=3)
    def _poll_picker_fragment() -> None:
        try:
            status = picker.get_session(session_info.session_id)
            if status.media_items_set:
                selection = picker.list_selection(session_info.session_id)
                _complete_picker_import(
                    settings,
                    repository,
                    picker,
                    session_id=session_info.session_id,
                    target_account_id=current_account.account_id,
                    picker_account_id=source_account_id,
                    selection=selection,
                )
                return
        except BotError as exc:
            st.error(f"Statusabfrage fehlgeschlagen: {exc}")
            return

        st.info("⏳ Warte auf **Fertig** in Google Fotos (übernimmt Videos danach automatisch alle 3s)…")
        if st.button("🔄 Auswahl jetzt prüfen & übernehmen", width="stretch"):
            try:
                status = picker.get_session(session_info.session_id)
                if status.media_items_set:
                    selection = picker.list_selection(session_info.session_id)
                    _complete_picker_import(
                        settings,
                        repository,
                        picker,
                        session_id=session_info.session_id,
                        target_account_id=current_account.account_id,
                        picker_account_id=source_account_id,
                        selection=selection,
                    )
                else:
                    st.toast("In Google Fotos noch nicht auf 'Fertig' geklickt.")
            except BotError as exc:
                st.error(f"Übernahme fehlgeschlagen: {exc}")

    with status_box:
        _poll_picker_fragment()


def _build_drive_staging_folder_url(settings: AppSettings) -> str:
    """Erstellt einen sicheren Google-Drive-Link direkt zum Staging-Ordner."""
    folder_id = (settings.drive_staging_folder_id or "").strip()
    if folder_id:
        raw_url = f"https://drive.google.com/drive/folders/{quote(folder_id, safe='')}"
    else:
        folder_name = (settings.drive_staging_folder_name or "").strip() or DEFAULT_STAGING_FOLDER_NAME
        raw_url = f"https://drive.google.com/drive/search?q={quote(f'type:folder {folder_name}', safe='')}"
    return sanitize_display_url(raw_url)


def _render_pc_uploader(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    nonce = int(st.session_state.get(_PC_UPLOADER_NONCE_KEY) or 0)
    allow_duplicates = st.checkbox(
        "Duplikate erlauben",
        value=False,
        key=f"ytbot_pc_allow_dups_{current_account.account_id}",
    )
    uploaded_files = st.file_uploader(
        "Lokale Videos auswählen (MP4, MOV, M4V, WEBM)",
        type=["mp4", "mov", "m4v", "webm"],
        accept_multiple_files=True,
        key=f"ytbot_pc_files_{current_account.account_id}_{nonce}",
    )
    drive_folder_url = html.escape(_build_drive_staging_folder_url(settings), quote=True)
    st.markdown(
        f'<div class="ytbot-upload-hint">Große Batches (&gt; 500 MB gesamt) direkt in '
        f'<a href="{drive_folder_url}" target="_blank" rel="noopener noreferrer">Google Drive</a> '
        f"hochladen und 🔄 Drive syncen.</div>"
        f'<div class="ytbot-upload-danger">Während des Uploads Tab/Konto NICHT wechseln, '
        f"auf der Seite bleiben!</div>",
        unsafe_allow_html=True,
    )
    if not uploaded_files:
        return

    total_bytes = sum(int(getattr(f, "size", 0) or 0) for f in uploaded_files)
    if total_bytes > _LOCAL_BATCH_WARN_BYTES:
        for file_obj in uploaded_files:
            file_obj.close()
        st.session_state[_PC_UPLOADER_NONCE_KEY] = nonce + 1
        _set_flash(
            "error",
            f"Auswahl zu groß ({format_bytes(total_bytes)} > 500 MB). "
            "Bitte kleinere Batches wählen oder Videos direkt in Google Drive hochladen.",
        )
        st.rerun()

    status_box = st.container()
    with status_box:
        st.markdown(
            "<style>"
            "button, a[data-testid^='stBaseButton'], div[data-testid='stSegmentedControl'], "
            "div[data-testid='stSelectbox'], div[data-testid='stFileUploader'], "
            "section[data-testid='stFileUploaderDropzone'] "
            "{ pointer-events: none !important; opacity: 0.45 !important; }"
            "</style>",
            unsafe_allow_html=True,
        )
        try:
            creds = GoogleOAuthCredentialProvider(
                settings,
                repository=repository,
                account_id=current_account.account_id,
            )
            drive = GoogleDriveStagingClient(
                creds,
                folder_id=settings.drive_staging_folder_id,
                folder_name=settings.drive_staging_folder_name,
            )
            folder_id = drive.ensure_staging_folder()
            total = len(uploaded_files)
            progress_total = max(1, total_bytes)
            done_bytes = 0
            bar = st.progress(
                0.0,
                text=f"Starte Upload von {total} Video(s) ({format_bytes(total_bytes)})...",
            )
            imported = 0
            skipped = 0

            for idx, file_obj in enumerate(uploaded_files, start=1):
                safe_name = sanitize_filename(file_obj.name)
                file_size = int(getattr(file_obj, "size", 0) or 0)
                bar.progress(
                    min(0.99, done_bytes / progress_total),
                    text=(
                        f"Analysiere {idx}/{total} "
                        f"({format_bytes(done_bytes)} / {format_bytes(total_bytes)}): {safe_name}"
                    ),
                )
                try:
                    with tempfile.TemporaryDirectory(prefix="ytbot_pc_up_") as tmp_dir:
                        target = get_safe_filepath(Path(tmp_dir), safe_name)
                        file_obj.seek(0)
                        with target.open("wb") as handle:
                            shutil.copyfileobj(file_obj, handle, length=1024 * 1024)
                        sha256_hex = compute_file_sha256(target)
                        if not allow_duplicates and repository.is_already_uploaded(
                            content_sha256=sha256_hex,
                            account_id=current_account.account_id,
                            include_queued=True,
                        ):
                            skipped += 1
                            continue
                        try:
                            probe_res = probe_video_file(target)
                        except BotError:
                            probe_res = None
                        thumb_b64 = extract_video_thumbnail_b64(target)
                        location_name = resolve_probe_location_name(probe_res)
                        bar.progress(
                            min(0.99, (done_bytes + file_size * 0.25) / progress_total),
                            text=(
                                f"Lade nach Drive {idx}/{total} "
                                f"({format_bytes(done_bytes)} / {format_bytes(total_bytes)}): {safe_name}"
                            ),
                        )
                        drive_file = drive.upload_video_file(
                            target,
                            filename=safe_name,
                            mime_type=file_obj.type or "video/mp4",
                            folder_id=folder_id,
                            original_created_at=probe_res.creation_time if probe_res else None,
                        )
                        repository.upsert_staged_video(
                            drive_file,
                            account_id=current_account.account_id,
                            width=probe_res.display_width if probe_res else None,
                            height=probe_res.display_height if probe_res else None,
                            duration_seconds=probe_res.duration_seconds if probe_res else None,
                            fps=probe_res.fps if probe_res else None,
                            content_sha256=sha256_hex,
                            thumbnail_b64=thumb_b64 or drive.download_thumbnail_b64(drive_file.thumbnail_link),
                            location_name=location_name,
                        )
                        imported += 1
                finally:
                    file_obj.close()
                    done_bytes += file_size
                    bar.progress(
                        min(1.0, done_bytes / progress_total),
                        text=(
                            f"Verarbeitet {idx}/{total} "
                            f"({format_bytes(done_bytes)} / {format_bytes(total_bytes)})"
                        ),
                    )

            bar.progress(1.0, text="Fertig!")
            st.session_state[_PC_UPLOADER_NONCE_KEY] = nonce + 1
            if imported > 0:
                invalidate_queue_cache(current_account.account_id)
            msg = f"{imported} Video(s) in die Queue gelegt"
            if skipped:
                msg += f" • {skipped} Duplikat(e) übersprungen"
            _set_flash("success" if imported > 0 else "warning", msg)
            st.rerun()
        except BotError as exc:
            st.session_state[_PC_UPLOADER_NONCE_KEY] = nonce + 1
            _set_flash("error", f"Upload fehlgeschlagen: {exc}")
            st.rerun()


def _render_add_videos_card(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    with st.container(border=True):
        st.subheader("➕ Videos hinzufügen")

        if st.session_state.get(_QUEUE_SOURCE_KEY) not in _SOURCE_OPTIONS:
            st.session_state[_QUEUE_SOURCE_KEY] = _SOURCE_LOCAL

        source = st.segmented_control(
            "Video-Quelle",
            options=list(_SOURCE_OPTIONS),
            selection_mode="single",
            required=True,
            key=_QUEUE_SOURCE_KEY,
            label_visibility="collapsed",
            width="stretch",
        )
        if source == _SOURCE_GOOGLE_PHOTOS:
            _render_google_photos_importer(settings, repository, current_account, accounts)
        else:
            _render_pc_uploader(settings, repository, current_account)


def _render_controls_card(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    with st.container(border=True):
        st.subheader("⏱️ Upload & Steuerung")

        today_local = get_local_today_str(settings)
        if settings.auto_upload_enabled:
            ran_note = " • ✅ Heute gelaufen" if settings.last_auto_upload_date == today_local else ""
            st.caption(
                f"⏰ Täglich {settings.daily_upload_time} ({settings.schedule_timezone}){ran_note}"
            )
        else:
            st.caption("⏸️ Auto-Upload pausiert")

        col_live, col_dry, col_sync = st.columns(3, vertical_alignment="center")
        live_clicked = col_live.button(
            "🚀 Nächstes Video jetzt hochladen",
            type="primary",
            width="stretch",
        )
        dry_clicked = col_dry.button(
            "🧪 Testlauf (Dry-Run)",
            width="stretch",
        )
        sync_clicked = col_sync.button(
            "🔄 Drive syncen",
            width="stretch",
        )

        # Status & Spinner IMMER über die gesamte Breite unterhalb der Button-Zeile ausgeben.
        status_area = st.container()

        if sync_clicked:
            with status_area, st.spinner("Synchronisiere Google Drive Staging-Ordner..."):
                try:
                    scanned, missing = UploadPipelineService(
                        settings,
                        repository,
                        account_id=current_account.account_id,
                    ).sync_drive_queue()
                    invalidate_queue_cache(current_account.account_id)
                    _set_flash(
                        "success",
                        f"Drive-Sync OK: {scanned} Video(s) in Drive, {missing} fehlende bereinigt.",
                    )
                    st.rerun()
                except BotError as exc:
                    st.error(f"Drive-Sync fehlgeschlagen: {exc}")
        elif live_clicked or dry_clicked:
            with status_area:
                spinner_text = (
                    "Testlauf läuft (KI-Titel werden simuliert, kein Upload)..."
                    if dry_clicked
                    else "Lade nächstes Video mit KI-Metadaten auf YouTube hoch..."
                )
                with st.spinner(spinner_text):
                    run = UploadPipelineService(
                        settings,
                        repository,
                        account_id=current_account.account_id,
                    ).run_scheduled_upload(
                        dry_run=dry_clicked,
                        trigger_source=TriggerSource.STREAMLIT,
                    )
                if dry_clicked:
                    invalidate_history_cache(current_account.account_id)
                else:
                    invalidate_app_cache()
                    invalidate_youtube_views_cache(current_account.account_id)
                msg = f"Run `{run.run_id}` ({run.status.value}): {run.summary_message}"
                if run.status == RunStatus.FAILED:
                    st.error(msg)
                elif run.status == RunStatus.EMPTY:
                    st.warning(msg)
                elif dry_clicked:
                    st.success(msg)
                else:
                    _set_flash("success", msg)
                    st.rerun()


def _render_queue_item_card(
    video: VideoQueueItem,
    position: int,
    total_count: int,
    scheduled_dt: datetime,
    settings: AppSettings,
) -> str | None:
    """Rendert ein Queue-Video mit Thumbnail, Upload-Zeitpunkt, Tag-Skip, Verschieben & Löschen."""
    action: str | None = None
    with st.container(border=True):
        col_thumb, col_info, col_actions = st.columns(
            [0.9, 3.3, 1.3],
            vertical_alignment="center",
        )
        with col_thumb:
            thumb_uri = normalize_thumbnail_data_uri(video.thumbnail_b64)
            if thumb_uri:
                st.markdown(
                    f'<img class="ytbot-queue-thumb" src="{thumb_uri}" loading="lazy" decoding="async" alt="" />',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown('<div class="ytbot-thumb-placeholder">🎬</div>', unsafe_allow_html=True)

        with col_info:
            if position == 1:
                st.markdown('<span class="ytbot-next-badge">#1 - next</span>', unsafe_allow_html=True)
            else:
                st.markdown(
                    f'<span class="ytbot-pos-badge">#{position}</span>',
                    unsafe_allow_html=True,
                )

            is_short = is_video_short(video)
            format_label = "📱 Short" if is_short else "🖥️ Video"
            loc_part = f" • 📍 {video.location_name}" if video.location_name else ""
            recorded_text = format_recorded_at(
                video.recorded_at,
                tz_name=settings.schedule_timezone,
            )
            st.markdown(f"**{video.filename}**")
            st.caption(
                f"{format_label} • 📅 {recorded_text} • "
                f"{format_resolution(video.width, video.height)} • "
                f"{format_duration(video.duration_seconds)} • {format_bytes(video.size_bytes)}"
                f"{loc_part}"
            )
            if settings.auto_upload_enabled:
                upload_base, upload_countdown = format_scheduled_upload_parts(
                    scheduled_dt,
                    tz_name=settings.schedule_timezone,
                )
                u_txt, u_btn = st.columns([2.2, 1.1], vertical_alignment="center")
                if upload_countdown is not None:
                    upload_ts_ms = int(scheduled_dt.timestamp() * 1000)
                    due_cls = " ytbot-upload-timer--due" if upload_countdown == "fällig" else ""
                    timer_html = (
                        f' <span class="ytbot-upload-timer{due_cls}" '
                        f'data-ytbot-upload-ts="{upload_ts_ms}">'
                        f"({html.escape(upload_countdown)})</span>"
                    )
                else:
                    timer_html = ""
                u_txt.markdown(
                    f'<div class="ytbot-upload-line">⏰ Up: <strong>{html.escape(upload_base)}</strong>'
                    f"{timer_html}</div>",
                    unsafe_allow_html=True,
                )
                if u_btn.button(
                    "⏭️ Tag überspringen",
                    key=f"q_skipday_{video.id}",
                    width="stretch",
                ):
                    action = "skip_day"
            else:
                st.caption("⏸️ Auto-Upload pausiert")

        with col_actions:
            drive_url = sanitize_display_url(
                video.drive_web_url or DRIVE_WEB_URL_TEMPLATE.format(file_id=video.drive_file_id)
            )
            st.link_button("▶️ Öffnen", drive_url, width="stretch")
            b_up, b_dn, b_del = st.columns(3)
            if b_up.button(
                "⬆️",
                key=f"q_up_{video.id}",
                disabled=position == 1,
                help="Nach oben",
                width="stretch",
            ):
                action = "up"
            if b_dn.button(
                "⬇️",
                key=f"q_dn_{video.id}",
                disabled=position == total_count,
                help="Nach unten",
                width="stretch",
            ):
                action = "down"
            if b_del.button(
                "🗑️",
                key=f"q_del_{video.id}",
                help="Löschen",
                width="stretch",
            ):
                action = "delete"
    return action


def _render_skipped_days_strip(
    repository: SqlBotRepository,
    account_id: str,
    active_skipped: tuple[str, ...],
    *,
    today_local: str,
) -> None:
    if not active_skipped:
        return
    st.caption("⏭️ Übersprungene Tage (Klick zum Aufheben):")
    unskip_target: str | None = None
    for row_start in range(0, len(active_skipped), 4):
        chunk = active_skipped[row_start : row_start + 4]
        cols = st.columns(len(chunk))
        for col, iso_day in zip(cols, chunk, strict=True):
            if col.button(
                f"✖️ {format_iso_date_with_weekday(iso_day)}",
                key=f"q_unskip_{iso_day}",
                width="stretch",
            ):
                unskip_target = iso_day
    if unskip_target is not None:
        repository.remove_skipped_upload_date(
            account_id,
            unskip_target,
            min_keep_date=today_local,
        )
        invalidate_app_cache()
        st.rerun()


def _render_clear_all_confirmation(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    queued_count: int,
    skipped_days_count: int,
) -> None:
    if not st.session_state.get(_CLEAR_ALL_CONFIRM_KEY):
        return

    parts: list[str] = []
    if queued_count > 0:
        parts.append(f"**{queued_count} Video(s)** aus der Warteschlange")
    if skipped_days_count > 0:
        parts.append(f"**{skipped_days_count} übersprungene(n) Tag(e)**")
    target_text = " sowie ".join(parts)
    drive_hint = (
        " Die Staging-Kopien in Google Drive werden dabei in den Papierkorb verschoben."
        if queued_count > 0
        else ""
    )

    with st.container(border=True):
        st.warning(f"⚠️ Wirklich {target_text} entfernen?{drive_hint}")
        col_confirm, col_cancel = st.columns(2, vertical_alignment="center")
        confirm_clicked = col_confirm.button(
            "✅ Ja, alle entfernen",
            type="primary",
            key="q_clear_all_confirm",
            width="stretch",
        )
        cancel_clicked = col_cancel.button(
            "✖️ Abbrechen",
            key="q_clear_all_cancel",
            width="stretch",
        )
        confirm_status = st.container()

        if cancel_clicked:
            st.session_state.pop(_CLEAR_ALL_CONFIRM_KEY, None)
            st.rerun()
        elif confirm_clicked:
            with confirm_status, st.spinner("Entferne alle Videos und übersprungene Tage..."):
                deleted_count = (
                    UploadPipelineService(
                        settings,
                        repository,
                        account_id=current_account.account_id,
                    ).clear_queued_videos()
                    if queued_count > 0
                    else 0
                )
                if skipped_days_count > 0:
                    repository.clear_skipped_upload_dates(current_account.account_id)
                    invalidate_app_cache()

            st.session_state.pop(_CLEAR_ALL_CONFIRM_KEY, None)
            invalidate_queue_cache(current_account.account_id)
            summary_parts: list[str] = []
            if deleted_count > 0:
                summary_parts.append(f"{deleted_count} Video(s) entfernt")
            if skipped_days_count > 0:
                summary_parts.append(f"{skipped_days_count} übersprungene(r) Tag(e) aufgehoben")
            _set_flash(
                "info",
                " • ".join(summary_parts) if summary_parts else "Warteschlange geleert.",
            )
            st.rerun()


def _render_queue_list_card(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    base_settings: AppSettings | None = None,
) -> None:
    is_cold_remote = bool(
        repository.is_remote
        and peek_cached_queue_snapshot(repository, current_account.account_id) is None
    )
    cold_slot = st.empty() if is_cold_remote else None
    if cold_slot is not None:
        cold_slot.markdown(render_page_skeleton_html("queue_list"), unsafe_allow_html=True)
    try:
        queued, failed, skipped = get_cached_queue_snapshot(
            repository,
            current_account.account_id,
            base_settings=base_settings,
        )
    finally:
        if cold_slot is not None:
            cold_slot.empty()
    today_local = get_local_today_str(settings)
    active_skipped = parse_skipped_upload_dates(
        settings.skipped_upload_dates,
        min_date_iso=today_local,
    )

    if queued or active_skipped:
        col_title, col_clear = st.columns([3.2, 1.3], vertical_alignment="center")
        col_title.subheader(f"📋 Warteschlange ({len(queued)})")
        if col_clear.button("🗑️ Alle entfernen", key="q_clear_all_btn", width="stretch"):
            st.session_state[_CLEAR_ALL_CONFIRM_KEY] = True
            st.rerun()
        _render_clear_all_confirmation(
            settings,
            repository,
            current_account,
            queued_count=len(queued),
            skipped_days_count=len(active_skipped),
        )
    else:
        st.session_state.pop(_CLEAR_ALL_CONFIRM_KEY, None)
        st.subheader(f"📋 Warteschlange ({len(queued)})")

    _render_skipped_days_strip(
        repository,
        current_account.account_id,
        active_skipped,
        today_local=today_local,
    )

    queue_status = st.container()

    if not queued:
        st.info("Keine Videos in der Warteschlange.")
    else:
        scheduled_datetimes = compute_scheduled_upload_datetimes(settings, len(queued))
        pending_action: tuple[str, VideoQueueItem, datetime] | None = None
        total = len(queued)
        for idx, (video, sched_dt) in enumerate(zip(queued, scheduled_datetimes, strict=True), start=1):
            action = _render_queue_item_card(video, idx, total, sched_dt, settings)
            if action is not None:
                pending_action = (action, video, sched_dt)

        if pending_action is not None:
            action_name, target_video, target_sched_dt = pending_action
            if action_name in {"up", "down"}:
                repository.move_queued_video(
                    target_video.id,
                    action_name,
                    account_id=current_account.account_id,
                )
                invalidate_queue_cache(current_account.account_id)
                st.rerun()
            elif action_name == "skip_day":
                target_iso = target_sched_dt.date().isoformat()
                repository.add_skipped_upload_date(
                    current_account.account_id,
                    target_iso,
                    min_keep_date=today_local,
                )
                invalidate_app_cache()
                st.rerun()
            elif action_name == "delete":
                with queue_status, st.spinner(f"Lösche '{target_video.filename}'..."):
                    deleted = UploadPipelineService(
                        settings,
                        repository,
                        account_id=current_account.account_id,
                    ).delete_queued_video(target_video.id)
                if deleted:
                    invalidate_queue_cache(current_account.account_id)
                    _set_flash("info", f"'{target_video.filename}' gelöscht.")
                    st.rerun()
                else:
                    queue_status.error("Video konnte nicht gelöscht werden.")

        if (
            settings.auto_upload_enabled
            and scheduled_datetimes
            and scheduled_datetimes[0].date().isoformat() == today_local
            and _read_active_picker_state(current_account) is None
        ):
            @st.fragment(run_every=30)
            def _watch_today_upload_fragment() -> None:
                fresh_last_date, fresh_count = repository.get_upload_watch_state(
                    account_id=current_account.account_id,
                )
                if (
                    (fresh_last_date or "") != (settings.last_auto_upload_date or "")
                    or fresh_count != len(queued)
                ):
                    invalidate_app_cache()
                    invalidate_youtube_views_cache(current_account.account_id)
                    st.rerun(scope="app")

            _watch_today_upload_fragment()

    inactive = [*failed, *skipped]
    if not inactive:
        return

    with st.expander(f"Übersprungene & fehlgeschlagene Videos ({len(inactive)})"):
        requeue_target: VideoQueueItem | None = None
        delete_inactive_target: VideoQueueItem | None = None
        for item in inactive:
            c1, c2, c3 = st.columns([3.0, 1.3, 0.7], vertical_alignment="center")
            hint = f" — `{item.error_message}`" if item.error_message else ""
            rec_str = format_recorded_at(item.recorded_at, tz_name=settings.schedule_timezone)
            c1.markdown(
                f"{format_status_badge(item.status)} • **{item.filename}** ({rec_str}){hint}"
            )
            if c2.button("🔁 Requeue", key=f"q_req_{item.id}", width="stretch"):
                requeue_target = item
            if c3.button("🗑️", key=f"q_idel_{item.id}", help="Löschen", width="stretch"):
                delete_inactive_target = item

        inactive_status = st.container()
        if requeue_target is not None:
            repository.update_video_status(
                requeue_target.id,
                VideoQueueStatus.QUEUED,
                error_message=None,
            )
            invalidate_queue_cache(current_account.account_id)
            _set_flash("success", f"'{requeue_target.filename}' wieder in Queue.")
            st.rerun()
        elif delete_inactive_target is not None:
            with inactive_status, st.spinner(f"Lösche '{delete_inactive_target.filename}'..."):
                deleted = UploadPipelineService(
                    settings,
                    repository,
                    account_id=current_account.account_id,
                ).delete_queued_video(delete_inactive_target.id)
            if deleted:
                invalidate_queue_cache(current_account.account_id)
                _set_flash("info", f"'{delete_inactive_target.filename}' gelöscht.")
                st.rerun()
            else:
                inactive_status.error("Video konnte nicht gelöscht werden.")


def render_queue_view(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
    *,
    base_settings: AppSettings | None = None,
) -> None:
    _render_flash_banner()
    _render_add_videos_card(settings, repository, current_account, accounts)
    _render_controls_card(settings, repository, current_account)
    _render_queue_list_card(
        settings,
        repository,
        current_account,
        base_settings=base_settings,
    )
