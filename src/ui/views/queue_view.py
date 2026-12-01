"""Hauptansicht: Schneller Video-Import, chronologische Queue, Vorschau & Auto-Upload."""

from __future__ import annotations

import tempfile
from pathlib import Path

import streamlit as st

from src.config.constants import DRIVE_WEB_URL_TEMPLATE
from src.config.settings import AppSettings
from src.domain.enums import RunStatus, TriggerSource, VideoQueueStatus
from src.domain.exceptions import BotError
from src.domain.models import PickerSelectionResult, PickerSessionInfo, VideoQueueItem
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.media.probe import (
    compute_file_sha256,
    extract_video_thumbnail_b64,
    probe_video_file,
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
    decode_thumbnail_bytes,
    format_bytes,
    format_duration,
    format_recorded_at,
    format_resolution,
    format_status_badge,
)
from src.worker.pipeline import ImportSummary, UploadPipelineService, is_video_short
from src.worker.schedule import get_local_today_str

_PICKER_SESSION_KEY = "ytbot_queue_picker_session"
_QUEUE_SOURCE_KEY = "ytbot_queue_import_source"
_QUEUE_FLASH_KEY = "ytbot_queue_flash"
_PC_UPLOADER_NONCE_KEY = "ytbot_pc_uploader_nonce"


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
    level = "success" if summary.imported_count > 0 and summary.failed_count == 0 else (
        "warning" if summary.failed_count == 0 else "error"
    )
    return level, text


def _complete_picker_import(
    settings: AppSettings,
    repository: SqlBotRepository,
    picker: GooglePhotosPickerClient,
    session_id: str,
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

    pipeline = UploadPipelineService(settings, repository, picker_client=picker)
    summary = pipeline.import_picked_videos(
        session_id,
        selection.videos,
        progress_callback=_on_progress,
    )
    bar.progress(1.0, text="Fertig!")
    st.session_state.pop(_PICKER_SESSION_KEY, None)
    level, msg = _format_import_summary_text(summary, selection.ignored_non_video_count)
    _set_flash(level, msg)
    st.rerun(scope="app")


def _render_google_photos_importer(
    settings: AppSettings,
    repository: SqlBotRepository,
    picker: GooglePhotosPickerClient,
) -> None:
    st.caption(
        "💡 Tipp: Im Google-Fotos-Fenster oben **Videos** eingeben und **Fertig** klicken – "
        "danach landen alle gewählten Videos automatisch chronologisch in der Queue."
    )
    session_info: PickerSessionInfo | None = st.session_state.get(_PICKER_SESSION_KEY)

    if session_info is None:
        col_max, col_btn = st.columns([1.0, 2.8], vertical_alignment="bottom")
        max_items = col_max.number_input(
            "Max. Videos",
            min_value=1,
            max_value=100,
            value=25,
            key="ytbot_picker_max_items",
        )
        start_clicked = col_btn.button(
            "📸 Google Fotos öffnen / neue Auswahl",
            type="primary",
            use_container_width=True,
        )
        status_box = st.container()
        if start_clicked:
            with status_box, st.spinner("Starte Google-Fotos-Auswahl..."):
                try:
                    new_session = picker.create_session(max_item_count=int(max_items))
                    st.session_state[_PICKER_SESSION_KEY] = new_session
                    st.rerun()
                except BotError as exc:
                    st.error(f"Google-Fotos-Session fehlgeschlagen: {exc}")
        return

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
                use_container_width=True,
            )
    cancel_clicked = col_cancel.button("✖️ Abbrechen", use_container_width=True)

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
                _complete_picker_import(settings, repository, picker, session_info.session_id, selection)
                return
        except BotError as exc:
            st.error(f"Statusabfrage fehlgeschlagen: {exc}")
            return

        st.info("⏳ Warte auf **Fertig** in Google Fotos (übernimmt Videos danach automatisch alle 3s)…")
        if st.button("🔄 Auswahl jetzt prüfen & übernehmen", use_container_width=True):
            try:
                status = picker.get_session(session_info.session_id)
                if status.media_items_set:
                    selection = picker.list_selection(session_info.session_id)
                    _complete_picker_import(
                        settings, repository, picker, session_info.session_id, selection
                    )
                else:
                    st.toast("In Google Fotos noch nicht auf 'Fertig' geklickt.")
            except BotError as exc:
                st.error(f"Übernahme fehlgeschlagen: {exc}")

    with status_box:
        _poll_picker_fragment()


def _render_pc_uploader(
    settings: AppSettings,
    repository: SqlBotRepository,
    creds: GoogleOAuthCredentialProvider,
) -> None:
    nonce = int(st.session_state.get(_PC_UPLOADER_NONCE_KEY) or 0)
    uploaded_files = st.file_uploader(
        "Videos vom Rechner auswählen (MP4, MOV, M4V, WEBM)",
        type=["mp4", "mov", "m4v", "webm"],
        accept_multiple_files=True,
        key=f"ytbot_pc_files_{nonce}",
    )
    if not uploaded_files:
        return

    submit_clicked = st.button(
        f"⬆️ {len(uploaded_files)} Video(s) in Queue legen",
        type="primary",
        use_container_width=True,
    )
    status_box = st.container()
    if not submit_clicked:
        return

    with status_box:
        try:
            drive = GoogleDriveStagingClient(
                creds,
                folder_id=settings.drive_staging_folder_id,
                folder_name=settings.drive_staging_folder_name,
            )
            folder_id = drive.ensure_staging_folder()
            bar = st.progress(0.0, text="Übertrage Videos nach Drive...")
            total = len(uploaded_files)
            imported = 0
            skipped = 0

            for idx, file_obj in enumerate(uploaded_files, start=1):
                safe_name = sanitize_filename(file_obj.name)
                bar.progress((idx - 1) / max(1, total), text=f"Übertrage {idx}/{total}: {safe_name}")
                with tempfile.TemporaryDirectory(prefix="ytbot_pc_up_") as tmp_dir:
                    target = get_safe_filepath(Path(tmp_dir), safe_name)
                    target.write_bytes(file_obj.getbuffer())
                    sha256_hex = compute_file_sha256(target)
                    if repository.is_already_uploaded(content_sha256=sha256_hex):
                        skipped += 1
                        continue
                    try:
                        probe_res = probe_video_file(target)
                    except BotError:
                        probe_res = None
                    thumb_b64 = extract_video_thumbnail_b64(target)
                    drive_file = drive.upload_video_file(
                        target,
                        filename=safe_name,
                        mime_type=file_obj.type or "video/mp4",
                        folder_id=folder_id,
                        original_created_at=probe_res.creation_time if probe_res else None,
                    )
                    repository.upsert_staged_video(
                        drive_file,
                        width=probe_res.display_width if probe_res else None,
                        height=probe_res.display_height if probe_res else None,
                        duration_seconds=probe_res.duration_seconds if probe_res else None,
                        fps=probe_res.fps if probe_res else None,
                        content_sha256=sha256_hex,
                        thumbnail_b64=thumb_b64 or drive.download_thumbnail_b64(drive_file.thumbnail_link),
                    )
                    imported += 1

            bar.progress(1.0, text="Fertig!")
            st.session_state[_PC_UPLOADER_NONCE_KEY] = nonce + 1
            msg = f"{imported} Video(s) in die Queue gelegt"
            if skipped:
                msg += f" • {skipped} Duplikat(e) übersprungen"
            _set_flash("success" if imported > 0 else "warning", msg)
            st.rerun()
        except BotError as exc:
            st.error(f"Upload fehlgeschlagen: {exc}")


def _render_add_videos_card(
    settings: AppSettings,
    repository: SqlBotRepository,
    creds: GoogleOAuthCredentialProvider,
    has_account: bool,
) -> None:
    with st.container(border=True):
        st.subheader("➕ Videos hinzufügen")
        if not has_account:
            st.warning("Bitte unter **⚙️ Settings** zuerst ein Google-Konto verbinden.")
            return

        source = st.radio(
            "Video-Quelle",
            options=["📸 Google Fotos", "💻 Vom Rechner"],
            horizontal=True,
            key=_QUEUE_SOURCE_KEY,
            label_visibility="collapsed",
        )
        if source == "📸 Google Fotos":
            picker = GooglePhotosPickerClient(creds)
            _render_google_photos_importer(settings, repository, picker)
        else:
            _render_pc_uploader(settings, repository, creds)


def _render_controls_card(
    settings: AppSettings,
    repository: SqlBotRepository,
    has_account: bool,
) -> None:
    with st.container(border=True):
        st.subheader("⏱️ Automatischer Upload & Steuerung")

        today_local = get_local_today_str(settings)
        if settings.auto_upload_enabled:
            ran_note = (
                f" • ✅ Heute ({today_local}) bereits gelaufen"
                if settings.last_auto_upload_date == today_local
                else ""
            )
            st.caption(
                f"⏰ Täglich ab **{settings.daily_upload_time} Uhr** ({settings.schedule_timezone}) "
                f"— lädt automatisch das älteste Video (Hochkant ≤ 180s als Short, "
                f"Querformat ohne Einschränkungen){ran_note}."
            )
        else:
            st.caption(
                "⏸️ Automatischer täglicher Upload ist pausiert (unter **⚙️ Settings** aktivierbar)."
            )

        col_live, col_dry, col_sync = st.columns(3, vertical_alignment="center")
        live_clicked = col_live.button(
            "🚀 Nächstes Video jetzt hochladen",
            type="primary",
            use_container_width=True,
            disabled=not has_account,
        )
        dry_clicked = col_dry.button(
            "🧪 Testlauf (Dry-Run)",
            use_container_width=True,
            disabled=not has_account,
        )
        sync_clicked = col_sync.button(
            "🔄 Drive syncen",
            use_container_width=True,
            disabled=not has_account,
        )

        # Status & Spinner IMMER über die gesamte Breite unterhalb der Button-Zeile ausgeben.
        status_area = st.container()

        if sync_clicked:
            with status_area, st.spinner("Synchronisiere Google Drive Staging-Ordner..."):
                try:
                    scanned, missing = UploadPipelineService(settings, repository).sync_drive_queue()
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
                    run = UploadPipelineService(settings, repository).run_scheduled_upload(
                        dry_run=dry_clicked,
                        trigger_source=TriggerSource.STREAMLIT,
                    )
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


def _render_queue_item_card(video: VideoQueueItem, position: int) -> tuple[bool, bool]:
    """Rendert ein Queue-Video mit Thumbnail, Link & Aktionen ohne Status im Column-Layout."""
    with st.container(border=True):
        col_thumb, col_info, col_actions = st.columns(
            [0.9, 3.1, 1.3],
            vertical_alignment="center",
        )
        with col_thumb:
            thumb_bytes = decode_thumbnail_bytes(video.thumbnail_b64)
            if thumb_bytes:
                st.image(thumb_bytes, use_container_width=True)
            else:
                st.markdown('<div class="ytbot-thumb-placeholder">🎬</div>', unsafe_allow_html=True)

        with col_info:
            if position == 1:
                st.markdown('<span class="ytbot-next-badge">🔥 #1 — Als Nächstes dran</span>', unsafe_allow_html=True)
            else:
                st.caption(f"**#{position}** in der Warteschlange")

            is_short = is_video_short(video)
            format_label = "📱 YouTube Short (auto)" if is_short else "🖥️ Standard-Video"
            st.markdown(f"**{video.filename}**")
            st.caption(
                f"{format_label} • 📅 Aufnahme: **{format_recorded_at(video.recorded_at)}** • "
                f"{format_resolution(video.width, video.height)} • "
                f"{format_duration(video.duration_seconds)} • {format_bytes(video.size_bytes)}"
            )
            st.caption("🤖 Titel, Beschreibung & Hashtags werden beim Upload automatisch per KI erstellt.")

        with col_actions:
            drive_url = sanitize_display_url(
                video.drive_web_url or DRIVE_WEB_URL_TEMPLATE.format(file_id=video.drive_file_id)
            )
            st.link_button("▶️ Video öffnen", drive_url, use_container_width=True)
            skip_clicked = st.button(
                "⏭️ Überspringen",
                key=f"q_skip_{video.id}",
                use_container_width=True,
            )
    return skip_clicked, False


def _render_queue_list_card(repository: SqlBotRepository) -> None:
    queued = repository.list_queued_chronological(limit=200)
    st.subheader(f"📋 Warteschlange ({len(queued)}) — ältestes Video zuerst")

    if not queued:
        st.info("Keine Videos in der Warteschlange. Oben Videos aus Google Fotos oder vom Rechner hinzufügen.")
    else:
        skip_target: VideoQueueItem | None = None
        for idx, video in enumerate(queued, start=1):
            skip_clicked, _ = _render_queue_item_card(video, idx)
            if skip_clicked:
                skip_target = video

        if skip_target is not None:
            repository.update_video_status(skip_target.id, VideoQueueStatus.SKIPPED)
            _set_flash("info", f"'{skip_target.filename}' wurde übersprungen.")
            st.rerun()

    skipped = repository.list_videos(status=VideoQueueStatus.SKIPPED, limit=50)
    failed = repository.list_videos(status=VideoQueueStatus.FAILED, limit=50)
    inactive = [*failed, *skipped]
    if not inactive:
        return

    with st.expander(f"Übersprungene & fehlgeschlagene Videos ({len(inactive)})"):
        requeue_target: VideoQueueItem | None = None
        for item in inactive:
            c1, c2 = st.columns([3.5, 1.3], vertical_alignment="center")
            hint = f" — `{item.error_message}`" if item.error_message else ""
            c1.markdown(
                f"{format_status_badge(item.status)} • **{item.filename}** "
                f"(Aufnahme: {format_recorded_at(item.recorded_at)}){hint}"
            )
            if c2.button("🔁 Wieder in Queue", key=f"q_req_{item.id}", use_container_width=True):
                requeue_target = item

        if requeue_target is not None:
            repository.update_video_status(
                requeue_target.id,
                VideoQueueStatus.QUEUED,
                error_message=None,
            )
            _set_flash("success", f"'{requeue_target.filename}' wurde wieder in die Queue aufgenommen.")
            st.rerun()


def render_queue_view(settings: AppSettings, repository: SqlBotRepository) -> None:
    st.header("🎬 Video-Queue")
    _render_flash_banner()

    creds = GoogleOAuthCredentialProvider(settings, repository=repository)
    has_account = creds.has_connected_account()

    _render_add_videos_card(settings, repository, creds, has_account)
    _render_controls_card(settings, repository, has_account)
    _render_queue_list_card(repository)
