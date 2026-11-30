"""View 1: Google Photos Picker Ingest (Auto-Polling & Vorschau) & direkter Drive-Upload."""

from __future__ import annotations

import html
import tempfile
from pathlib import Path

import streamlit as st

from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import PickerSelectionResult, PickerSessionInfo
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.media.probe import compute_file_sha256, probe_video_file
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.security.sanitization import get_safe_filepath, sanitize_filename, validate_picker_open_url
from src.storage.repository import SqlBotRepository
from src.ui.formatters import format_resolution
from src.worker.pipeline import ImportSummary, UploadPipelineService

_PICKER_SESSION_KEY = "ytbot_picker_session"
_PICKER_SELECTION_KEY = "ytbot_picker_selection"
_PICKER_IMPORT_RESULT_KEY = "ytbot_picker_import_result"


def _clear_picker_state(picker: GooglePhotosPickerClient | None = None, session_id: str = "") -> None:
    if picker is not None and session_id:
        picker.delete_session(session_id)
    st.session_state.pop(_PICKER_SESSION_KEY, None)
    st.session_state.pop(_PICKER_SELECTION_KEY, None)


def _fetch_and_store_selection(
    picker: GooglePhotosPickerClient,
    session_id: str,
) -> bool:
    """Prüft den Picker-Status und lädt bei Abschluss sofort die ausgewählten Videos."""
    status = picker.get_session(session_id)
    if not status.media_items_set:
        return False
    selection = picker.list_selection(session_id)
    st.session_state[_PICKER_SELECTION_KEY] = selection
    return True


def _render_live_polling_box(
    picker: GooglePhotosPickerClient,
    session_info: PickerSessionInfo,
) -> None:
    """Prüft automatisch alle 3s den Picker-Status und lädt bei Fertigstellung die Vorschau."""

    @st.fragment(run_every=3)
    def _poll_picker_fragment() -> None:
        try:
            ready = _fetch_and_store_selection(picker, session_info.session_id)
        except BotError as exc:
            st.error(f"Statusabfrage fehlgeschlagen: {exc}")
            return

        if ready:
            st.rerun()

        col_status, col_check = st.columns([2.5, 1.3], vertical_alignment="center")
        col_status.info(
            "⏳ Warte auf Auswahl in Google Fotos (prüft automatisch alle 3 Sekunden – "
            "das Picker-Fenster schließt nach **Fertig** von selbst)."
        )
        if col_check.button("🔄 Status jetzt prüfen", use_container_width=True):
            try:
                if _fetch_and_store_selection(picker, session_info.session_id):
                    st.rerun()
                else:
                    st.toast("Auswahl in Google Fotos noch nicht abgeschlossen.")
            except BotError as exc:
                st.error(f"Statusabfrage fehlgeschlagen: {exc}")

    _poll_picker_fragment()


def _render_selection_preview(
    settings: AppSettings,
    repository: SqlBotRepository,
    picker: GooglePhotosPickerClient,
    session_info: PickerSessionInfo,
    selection: PickerSelectionResult,
) -> None:
    if selection.ignored_non_video_count > 0:
        st.warning(
            f"{selection.ignored_non_video_count} ausgewählte Datei(en) waren keine Videos "
            "(z. B. Fotos) und wurden automatisch herausgefiltert."
        )

    if not selection.videos:
        st.info("In dieser Auswahl waren keine Videos enthalten.")
        if st.button("✖️ Auswahl verwerfen & neu starten"):
            _clear_picker_state(picker, session_info.session_id)
            st.rerun()
        return

    st.success(f"✅ {len(selection.videos)} Video(s) in Google Fotos ausgewählt:")
    preview_rows = []
    for item in selection.videos:
        is_dup = repository.is_already_uploaded(photos_media_id=item.media_id)
        preview_rows.append(
            {
                "Dateiname": item.filename,
                "Aufnahmedatum": (item.create_time or "unbekannt")[:19].replace("T", " "),
                "Auflösung": format_resolution(item.width, item.height),
                "FPS": f"{item.fps:.1f}" if item.fps else "–",
                "Status": "⏭️ Duplikat (bereits hochgeladen)" if is_dup else "✅ Bereit zum Import",
            }
        )
    st.dataframe(preview_rows, use_container_width=True, hide_index=True)

    col_imp, col_cancel = st.columns([2.2, 1.0], vertical_alignment="center")
    with col_imp:
        if st.button(
            f"⬇️ {len(selection.videos)} Video(s) in Drive-Queue importieren",
            type="primary",
            use_container_width=True,
        ):
            progress_bar = st.progress(0.0, text="Starte Übertragung nach Google Drive...")

            def _on_progress(idx: int, total: int, filename: str) -> None:
                progress_bar.progress(
                    min(1.0, (idx - 1) / max(1, total)),
                    text=f"Übertrage {idx}/{total}: {filename} ...",
                )

            try:
                pipeline = UploadPipelineService(settings, repository, picker_client=picker)
                summary = pipeline.import_picked_videos(
                    session_info.session_id,
                    selection.videos,
                    progress_callback=_on_progress,
                )
                progress_bar.progress(1.0, text="Übertragung abgeschlossen!")
                st.session_state[_PICKER_IMPORT_RESULT_KEY] = summary
                _clear_picker_state()
                st.rerun()
            except BotError as exc:
                st.error(f"Import fehlgeschlagen: {exc}")

    with col_cancel:
        if st.button("✖️ Verwerfen / Neu wählen", use_container_width=True):
            _clear_picker_state(picker, session_info.session_id)
            st.rerun()


def _render_picker_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("1. Aus Google Fotos importieren")
        st.caption(
            "💡 **Tipp für Google Fotos:** Die Google Picker API erlaubt technisch keinen "
            "Vorfilter auf 'Nur Videos'. Gib im geöffneten Google-Fotos-Fenster einfach oben im "
            "Suchfeld **Videos** ein – versehentlich markierte Fotos filtern wir automatisch heraus."
        )

        creds = GoogleOAuthCredentialProvider(settings, repository=repository)
        if not creds.has_connected_account():
            st.warning(
                "Es ist noch kein Google-Konto verbunden. Bitte unter **⚙️ System & Setup** "
                "über den Google-Login anmelden."
            )
            return

        picker = GooglePhotosPickerClient(creds)
        last_summary: ImportSummary | None = st.session_state.pop(_PICKER_IMPORT_RESULT_KEY, None)
        if last_summary is not None:
            names_text = (
                f" ({', '.join(last_summary.imported_filenames)})"
                if last_summary.imported_filenames
                else ""
            )
            st.success(
                f"Import abgeschlossen: **{last_summary.imported_count}** neu gestagt{names_text}, "
                f"**{last_summary.skipped_duplicates}** Duplikate übersprungen, "
                f"**{last_summary.failed_count}** fehlgeschlagen."
            )

        session_info: PickerSessionInfo | None = st.session_state.get(_PICKER_SESSION_KEY)
        selection: PickerSelectionResult | None = st.session_state.get(_PICKER_SELECTION_KEY)

        col_num, col_start = st.columns([1.0, 2.5], vertical_alignment="bottom")
        with col_num:
            max_items = st.number_input("Max. Videos", min_value=1, max_value=100, value=25)
        with col_start:
            btn_type = "secondary" if session_info is not None else "primary"
            if st.button(
                "📸 Neue Google-Fotos-Auswahl starten",
                type=btn_type,
                use_container_width=True,
            ):
                try:
                    new_session = picker.create_session(max_item_count=int(max_items))
                    st.session_state[_PICKER_SESSION_KEY] = new_session
                    st.session_state.pop(_PICKER_SELECTION_KEY, None)
                    st.rerun()
                except BotError as exc:
                    st.error(f"Picker-Session konnte nicht gestartet werden: {exc}")

        if session_info is None:
            return

        st.divider()
        if selection is None:
            safe_autoclose = validate_picker_open_url(session_info.autoclose_picker_uri)
            col_open, col_abort = st.columns([2.5, 1.0], vertical_alignment="center")
            with col_open:
                if safe_autoclose == "#":
                    st.error("Ungültige Google Picker URL erhalten.")
                else:
                    escaped_url = html.escape(safe_autoclose, quote=True)
                    st.markdown(
                        f'<a href="{escaped_url}" target="google_photos_picker" '
                        'class="ytbot-link-primary">🔗 Google Fotos öffnen & Videos wählen</a>',
                        unsafe_allow_html=True,
                    )
            with col_abort:
                if st.button("✖️ Abbrechen", use_container_width=True):
                    _clear_picker_state(picker, session_info.session_id)
                    st.rerun()

            _render_live_polling_box(picker, session_info)
        else:
            _render_selection_preview(settings, repository, picker, session_info, selection)


def _render_direct_upload_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("2. Alternativ: Video direkt hochladen")
        creds = GoogleOAuthCredentialProvider(settings, repository=repository)
        if not creds.has_connected_account():
            st.caption("Verbundenes Google-Konto erforderlich.")
            return

        uploaded_files = st.file_uploader(
            "MP4/MOV-Videos direkt in den Drive Staging-Ordner hochladen",
            type=["mp4", "mov", "m4v", "webm"],
            accept_multiple_files=True,
        )
        if not uploaded_files:
            return

        if st.button("☁️ In Drive Staging-Ordner hochladen", type="primary"):
            drive = GoogleDriveStagingClient(
                creds,
                folder_id=settings.drive_staging_folder_id,
                folder_name=settings.drive_staging_folder_name,
            )
            folder_id = drive.ensure_staging_folder()
            imported = 0
            for file_obj in uploaded_files:
                safe_name = sanitize_filename(file_obj.name)
                with tempfile.TemporaryDirectory(prefix="ytbot_direct_") as tmp_dir:
                    target = get_safe_filepath(Path(tmp_dir), safe_name)
                    target.write_bytes(file_obj.getbuffer())
                    sha256_hex = compute_file_sha256(target)
                    try:
                        probe_res = probe_video_file(target)
                    except BotError:
                        probe_res = None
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
                    )
                    imported += 1
            st.success(f"{imported} Video(s) erfolgreich in Drive gestagt.")


def render_picker_import_view(settings: AppSettings, repository: SqlBotRepository) -> None:
    st.header("📸 Google Fotos Import")
    _render_picker_section(settings, repository)
    _render_direct_upload_section(settings, repository)
