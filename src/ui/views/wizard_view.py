"""Fast 4-Schritte Upload-Wizard (Desktop & Mobile optimiert): Quelle -> Prüfen -> KI/Titel -> YouTube."""

from __future__ import annotations

import html
import tempfile
from pathlib import Path

import streamlit as st

from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus, VideoQueueStatus
from src.domain.exceptions import BotError
from src.domain.models import (
    PickerSelectionResult,
    PickerSessionInfo,
    UploadProfile,
    UploadResult,
    VideoQueueItem,
)
from src.domain.schemas import normalize_hashtag
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.media.filter_engine import evaluate_video_for_profile
from src.media.probe import compute_file_sha256, probe_video_file
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.security.sanitization import (
    get_safe_filepath,
    sanitize_display_url,
    sanitize_filename,
    validate_picker_open_url,
)
from src.storage.repository import SqlBotRepository
from src.ui.formatters import format_duration, format_resolution
from src.worker.pipeline import ImportSummary, UploadPipelineService

_WIZARD_STEP_KEY = "ytbot_wizard_step"
_WIZARD_SOURCE_KEY = "ytbot_wizard_source"
_WIZARD_PICKER_SESSION_KEY = "ytbot_wizard_picker_session"
_WIZARD_PICKER_SELECTION_KEY = "ytbot_wizard_picker_selection"
_WIZARD_SELECTED_IDS_KEY = "ytbot_wizard_selected_video_ids"
_WIZARD_ACTIVE_VIDEO_ID_KEY = "ytbot_wizard_active_video_id"
_WIZARD_PROFILE_KEY = "ytbot_wizard_profile"
_WIZARD_RESULT_KEY = "ytbot_wizard_upload_result"
_WIZARD_IMPORT_SUMMARY_KEY = "ytbot_wizard_import_summary"

_STEP_LABELS = (
    "① Video wählen",
    "② Prüfen & Profil",
    "③ Titel & KI",
    "④ Fertig",
)


def _reset_wizard(picker: GooglePhotosPickerClient | None = None) -> None:
    session_info: PickerSessionInfo | None = st.session_state.get(_WIZARD_PICKER_SESSION_KEY)
    if picker is not None and session_info is not None:
        picker.delete_session(session_info.session_id)
    for key in (
        _WIZARD_STEP_KEY,
        _WIZARD_PICKER_SESSION_KEY,
        _WIZARD_PICKER_SELECTION_KEY,
        _WIZARD_SELECTED_IDS_KEY,
        _WIZARD_ACTIVE_VIDEO_ID_KEY,
        _WIZARD_RESULT_KEY,
        _WIZARD_IMPORT_SUMMARY_KEY,
    ):
        st.session_state.pop(key, None)


def _render_stepper(current_step: int) -> None:
    parts: list[str] = ['<div class="ytbot-stepper">']
    for idx, label in enumerate(_STEP_LABELS, start=1):
        css_cls = (
            "ytbot-step-done"
            if idx < current_step
            else ("ytbot-step-active" if idx == current_step else "ytbot-step")
        )
        parts.append(f'<div class="{css_cls}">{html.escape(label)}</div>')
    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def _default_profile_name(profiles: list[UploadProfile]) -> str:
    saved = str(st.session_state.get(_WIZARD_PROFILE_KEY) or "").strip()
    names = [p.name for p in profiles]
    if saved in names:
        return saved
    if "shorts" in names:
        return "shorts"
    return names[0] if names else ""


def _render_step1_google_photos(
    picker: GooglePhotosPickerClient,
) -> None:
    st.caption("💡 Im Google-Fotos-Fenster einfach oben **Videos** suchen.")
    session_info: PickerSessionInfo | None = st.session_state.get(_WIZARD_PICKER_SESSION_KEY)

    if session_info is None:
        col_max, col_go = st.columns([1.0, 2.5], vertical_alignment="bottom")
        max_items = col_max.number_input("Max. Videos", min_value=1, max_value=100, value=25)
        if col_go.button(
            "📸 Google-Fotos-Auswahl starten",
            type="primary",
            use_container_width=True,
        ):
            try:
                new_session = picker.create_session(max_item_count=int(max_items))
                st.session_state[_WIZARD_PICKER_SESSION_KEY] = new_session
                st.session_state.pop(_WIZARD_PICKER_SELECTION_KEY, None)
                st.rerun()
            except BotError as exc:
                st.error(f"Picker-Session konnte nicht gestartet werden: {exc}")
        return

    safe_autoclose = validate_picker_open_url(session_info.autoclose_picker_uri)
    col_open, col_cancel = st.columns([2.5, 1.0], vertical_alignment="center")
    with col_open:
        if safe_autoclose == "#":
            st.error("Ungültige Google Picker URL erhalten.")
        else:
            st.link_button(
                "🔗 Google Fotos öffnen & Videos wählen",
                safe_autoclose,
                type="primary",
                use_container_width=True,
            )
    with col_cancel:
        if st.button("✖️ Abbrechen", use_container_width=True):
            _reset_wizard(picker)
            st.rerun()

    @st.fragment(run_every=3)
    def _poll_fragment() -> None:
        try:
            status = picker.get_session(session_info.session_id)
            if status.media_items_set:
                selection = picker.list_selection(session_info.session_id)
                st.session_state[_WIZARD_PICKER_SELECTION_KEY] = selection
                st.session_state[_WIZARD_STEP_KEY] = 2
                st.rerun()
        except BotError as exc:
            st.error(f"Statusabfrage fehlgeschlagen: {exc}")
            return

        col_msg, col_btn = st.columns([2.5, 1.2], vertical_alignment="center")
        col_msg.info("⏳ Warte auf **Fertig** in Google Fotos (prüft automatisch alle 3s)…")
        if col_btn.button("🔄 Jetzt prüfen", use_container_width=True):
            try:
                status = picker.get_session(session_info.session_id)
                if status.media_items_set:
                    st.session_state[_WIZARD_PICKER_SELECTION_KEY] = picker.list_selection(
                        session_info.session_id
                    )
                    st.session_state[_WIZARD_STEP_KEY] = 2
                    st.rerun()
                else:
                    st.toast("Auswahl in Google Fotos noch nicht bestätigt.")
            except BotError as exc:
                st.error(f"Statusabfrage fehlgeschlagen: {exc}")

    _poll_fragment()


def _render_step1_drive_queue(
    settings: AppSettings,
    repository: SqlBotRepository,
) -> None:
    col_info, col_sync = st.columns([2.4, 1.2], vertical_alignment="center")
    col_info.caption("Wähle ein bereits gestagtes Video aus deiner Drive-Queue:")
    if col_sync.button("🔄 Drive syncen", use_container_width=True):
        try:
            scanned, missing = UploadPipelineService(settings, repository).sync_drive_queue()
            st.toast(f"Sync OK: {scanned} in Drive, {missing} bereinigt", icon="✅")
            st.rerun()
        except BotError as exc:
            st.error(f"Sync fehlgeschlagen: {exc}")

    queued = repository.list_videos(status=VideoQueueStatus.QUEUED, limit=100)
    if not queued:
        st.info("Aktuell keine Videos in der Warteschlange.")
        return

    for item in queued[:20]:
        res_txt = format_resolution(item.width, item.height)
        dur_txt = format_duration(item.duration_seconds)
        c1, c2 = st.columns([3.0, 1.1], vertical_alignment="center")
        c1.markdown(f"**{item.filename}**  \n`{res_txt}` • `{dur_txt}`")
        if c2.button("Auswählen →", key=f"wiz_pick_{item.id}", type="primary", use_container_width=True):
            st.session_state[_WIZARD_SELECTED_IDS_KEY] = [item.id]
            st.session_state[_WIZARD_ACTIVE_VIDEO_ID_KEY] = item.id
            st.session_state[_WIZARD_STEP_KEY] = 3
            st.rerun()


def _render_step1_direct_upload(
    settings: AppSettings,
    repository: SqlBotRepository,
    creds: GoogleOAuthCredentialProvider,
) -> None:
    uploaded_files = st.file_uploader(
        "MP4/MOV-Videos direkt hochladen",
        type=["mp4", "mov", "m4v", "webm"],
        accept_multiple_files=True,
    )
    if not uploaded_files:
        return

    if st.button("⬆️ In Drive übernehmen & weiter →", type="primary", use_container_width=True):
        drive = GoogleDriveStagingClient(
            creds,
            folder_id=settings.drive_staging_folder_id,
            folder_name=settings.drive_staging_folder_name,
        )
        folder_id = drive.ensure_staging_folder()
        imported_ids: list[str] = []
        progress = st.progress(0.0, text="Lade hoch...")
        total = len(uploaded_files)

        for idx, file_obj in enumerate(uploaded_files, start=1):
            safe_name = sanitize_filename(file_obj.name)
            progress.progress((idx - 1) / total, text=f"Übertrage {idx}/{total}: {safe_name}")
            with tempfile.TemporaryDirectory(prefix="ytbot_wiz_up_") as tmp_dir:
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
                staged = repository.upsert_staged_video(
                    drive_file,
                    width=probe_res.display_width if probe_res else None,
                    height=probe_res.display_height if probe_res else None,
                    duration_seconds=probe_res.duration_seconds if probe_res else None,
                    fps=probe_res.fps if probe_res else None,
                    content_sha256=sha256_hex,
                )
                imported_ids.append(staged.id)

        progress.progress(1.0, text="Fertig!")
        if imported_ids:
            st.session_state[_WIZARD_SELECTED_IDS_KEY] = imported_ids
            st.session_state[_WIZARD_ACTIVE_VIDEO_ID_KEY] = imported_ids[0]
            st.session_state[_WIZARD_STEP_KEY] = 3
            st.rerun()


def _render_step1(
    settings: AppSettings,
    repository: SqlBotRepository,
    creds: GoogleOAuthCredentialProvider,
    picker: GooglePhotosPickerClient,
) -> None:
    with st.container(border=True):
        st.subheader("① Video-Quelle wählen")
        source = st.radio(
            "Quelle",
            options=["📸 Google Fotos", "📁 Drive-Queue", "⬆️ Datei hochladen"],
            horizontal=True,
            key=_WIZARD_SOURCE_KEY,
            label_visibility="collapsed",
        )
        st.divider()
        if source == "📸 Google Fotos":
            _render_step1_google_photos(picker)
        elif source == "📁 Drive-Queue":
            _render_step1_drive_queue(settings, repository)
        else:
            _render_step1_direct_upload(settings, repository, creds)


def _render_step2(
    settings: AppSettings,
    repository: SqlBotRepository,
    picker: GooglePhotosPickerClient,
    profiles: list[UploadProfile],
) -> None:
    session_info: PickerSessionInfo | None = st.session_state.get(_WIZARD_PICKER_SESSION_KEY)
    selection: PickerSelectionResult | None = st.session_state.get(_WIZARD_PICKER_SELECTION_KEY)

    if session_info is None or selection is None:
        st.session_state[_WIZARD_STEP_KEY] = 1
        st.rerun()
        return

    with st.container(border=True):
        st.subheader("② Auswahl prüfen & Profil festlegen")

        if selection.ignored_non_video_count > 0:
            st.warning(
                f"{selection.ignored_non_video_count} Foto(s)/Nicht-Videos wurden automatisch gefiltert."
            )

        if not selection.videos:
            st.info("Es wurden keine Videos ausgewählt.")
            if st.button("← Zurück zur Auswahl", type="primary"):
                _reset_wizard(picker)
                st.rerun()
            return

        for item in selection.videos:
            is_dup = repository.is_already_uploaded(photos_media_id=item.media_id)
            badge = "⏭️ Bereits hochgeladen" if is_dup else "✅ Bereit"
            meta_txt = (
                f"{format_resolution(item.width, item.height)} • "
                f"{(item.create_time or 'unbekannt')[:10]}"
            )
            st.markdown(f"- **{item.filename}** ({meta_txt}) — {badge}")

        st.divider()
        profile_names = [p.name for p in profiles]
        def_name = _default_profile_name(profiles)
        idx = profile_names.index(def_name) if def_name in profile_names else 0
        chosen_profile = st.selectbox("Ziel-Profil", options=profile_names, index=idx)
        st.session_state[_WIZARD_PROFILE_KEY] = chosen_profile

        col_back, col_next = st.columns([1.0, 2.2], vertical_alignment="center")
        if col_back.button("← Zurück", use_container_width=True):
            _reset_wizard(picker)
            st.rerun()

        if col_next.button(
            f"⬇️ {len(selection.videos)} Video(s) übernehmen & weiter →",
            type="primary",
            use_container_width=True,
        ):
            bar = st.progress(0.0, text="Übertrage Videos nach Drive...")

            def _on_progress(step_idx: int, total: int, filename: str) -> None:
                bar.progress(
                    min(1.0, (step_idx - 1) / max(1, total)),
                    text=f"Übertrage {step_idx}/{total}: {filename}",
                )

            try:
                pipeline = UploadPipelineService(settings, repository, picker_client=picker)
                summary: ImportSummary = pipeline.import_picked_videos(
                    session_info.session_id,
                    selection.videos,
                    progress_callback=_on_progress,
                )
                bar.progress(1.0, text="Übertragen!")
                st.session_state[_WIZARD_IMPORT_SUMMARY_KEY] = summary
                st.session_state.pop(_WIZARD_PICKER_SESSION_KEY, None)
                st.session_state.pop(_WIZARD_PICKER_SELECTION_KEY, None)

                if summary.imported_video_ids:
                    st.session_state[_WIZARD_SELECTED_IDS_KEY] = list(summary.imported_video_ids)
                    st.session_state[_WIZARD_ACTIVE_VIDEO_ID_KEY] = summary.imported_video_ids[0]
                    st.session_state[_WIZARD_STEP_KEY] = 3
                    st.rerun()
                else:
                    st.warning(
                        f"Kein neues Video übernommen ({summary.skipped_duplicates} Duplikate, "
                        f"{summary.failed_count} Fehler)."
                    )
            except BotError as exc:
                st.error(f"Übernahme fehlgeschlagen: {exc}")


def _seed_editor_fields(video: VideoQueueItem, profile: UploadProfile) -> None:
    key_prefix = f"wiz_edit_{video.id}"
    if f"{key_prefix}_title" not in st.session_state:
        st.session_state[f"{key_prefix}_title"] = (
            video.title_override
            or video.generated_title
            or Path(video.filename).stem.replace("_", " ").replace("-", " ")
        )
    if f"{key_prefix}_desc" not in st.session_state:
        st.session_state[f"{key_prefix}_desc"] = (
            video.description_override or video.generated_description or ""
        )
    if f"{key_prefix}_tags" not in st.session_state:
        tags = video.hashtags_override or video.generated_hashtags or profile.required_hashtags
        st.session_state[f"{key_prefix}_tags"] = ", ".join(tags)


def _render_step3(
    settings: AppSettings,
    repository: SqlBotRepository,
    profiles: list[UploadProfile],
) -> None:
    selected_ids: list[str] = list(st.session_state.get(_WIZARD_SELECTED_IDS_KEY) or [])
    active_id = str(st.session_state.get(_WIZARD_ACTIVE_VIDEO_ID_KEY) or "")
    if not active_id and selected_ids:
        active_id = selected_ids[0]

    video = repository.get_video_by_id(active_id) if active_id else None
    if video is None:
        st.session_state[_WIZARD_STEP_KEY] = 1
        st.rerun()
        return

    with st.container(border=True):
        st.subheader("③ Titel, KI & YouTube-Upload")

        if len(selected_ids) > 1:
            items = [repository.get_video_by_id(vid) for vid in selected_ids]
            valid_items = [item for item in items if item is not None]
            if valid_items:
                chosen = st.selectbox(
                    "Video auswählen",
                    options=[item.id for item in valid_items],
                    index=next(
                        (i for i, item in enumerate(valid_items) if item.id == video.id),
                        0,
                    ),
                    format_func=lambda vid: next(
                        (it.filename for it in valid_items if it.id == vid), vid
                    ),
                )
                if chosen != video.id:
                    st.session_state[_WIZARD_ACTIVE_VIDEO_ID_KEY] = chosen
                    st.rerun()

        profile_names = [p.name for p in profiles]
        def_name = _default_profile_name(profiles)
        p_idx = profile_names.index(def_name) if def_name in profile_names else 0
        col_prof, col_vis = st.columns(2)
        chosen_profile_name = col_prof.selectbox("Profil", options=profile_names, index=p_idx)
        st.session_state[_WIZARD_PROFILE_KEY] = chosen_profile_name
        profile = next(p for p in profiles if p.name == chosen_profile_name)

        privacies = [p.value for p in PrivacyStatus]
        vis_idx = privacies.index(profile.privacy_status.value)
        chosen_privacy = PrivacyStatus(
            col_vis.selectbox("YouTube-Sichtbarkeit", options=privacies, index=vis_idx)
        )

        eval_res = evaluate_video_for_profile(video, profile)
        check_badge = "✅ Passt zum Profil" if eval_res.matched else f"⚠️ {', '.join(eval_res.reasons)}"
        st.info(
            f"**{video.filename}** • {format_resolution(video.width, video.height)} • "
            f"{format_duration(video.duration_seconds)} • {check_badge}"
        )

        _seed_editor_fields(video, profile)
        key_prefix = f"wiz_edit_{video.id}"

        if st.button("✨ Titel, Beschreibung & Hashtags per KI generieren", use_container_width=True):
            with st.spinner("Gemini analysiert das Video..."):
                try:
                    generated = UploadPipelineService(settings, repository).generate_metadata_preview(
                        video.id, profile.name
                    )
                    st.session_state[f"{key_prefix}_title"] = generated.title
                    st.session_state[f"{key_prefix}_desc"] = generated.description
                    st.session_state[f"{key_prefix}_tags"] = ", ".join(generated.hashtags)
                    st.toast("KI-Metadaten erzeugt!", icon="✨")
                    st.rerun()
                except BotError as exc:
                    st.error(f"KI-Analyse fehlgeschlagen: {exc}")

        title_val = st.text_input("Titel (max. 100 Zeichen)", key=f"{key_prefix}_title", max_chars=100)
        desc_val = st.text_area("Beschreibung", key=f"{key_prefix}_desc", height=110)
        tags_val = st.text_input("Hashtags (kommagetrennt)", key=f"{key_prefix}_tags")
        parsed_hashtags = [norm for raw in tags_val.split(",") if (norm := normalize_hashtag(raw))]

        col_up, col_save = st.columns(2)
        if col_up.button("🚀 Jetzt auf YouTube hochladen", type="primary", use_container_width=True):
            with st.spinner("Lade Video auf YouTube hoch..."):
                try:
                    result = UploadPipelineService(settings, repository).upload_single_staged_video(
                        video.id,
                        profile_name=profile.name,
                        title=title_val,
                        description=desc_val or title_val,
                        hashtags=parsed_hashtags,
                        privacy_status=chosen_privacy,
                    )
                    st.session_state[_WIZARD_RESULT_KEY] = result
                    st.session_state[_WIZARD_STEP_KEY] = 4
                    st.rerun()
                except BotError as exc:
                    st.error(f"Upload fehlgeschlagen: {exc}")

        if col_save.button("🕒 Für Auto-Upload speichern", use_container_width=True):
            repository.update_manual_metadata(
                video.id,
                title_override=title_val.strip() or None,
                description_override=desc_val.strip() or None,
                hashtags_override=parsed_hashtags,
            )
            st.success("Metadaten gespeichert! Der tägliche Zeitplan lädt das Video automatisch hoch.")

        if st.button("← Anderes Video wählen"):
            _reset_wizard()
            st.rerun()


def _render_step4() -> None:
    result: UploadResult | None = st.session_state.get(_WIZARD_RESULT_KEY)
    if result is None:
        st.session_state[_WIZARD_STEP_KEY] = 1
        st.rerun()
        return

    with st.container(border=True):
        st.subheader("④ Fertig auf YouTube! 🎉")
        st.success(f"**{result.title}** wurde erfolgreich hochgeladen (`{result.privacy_status.value}`).")
        st.caption("🗑️ Die temporäre Drive-Kopie wurde automatisch in den Papierkorb verschoben.")

        col_yt, col_next = st.columns(2)
        col_yt.link_button(
            "▶️ Auf YouTube ansehen",
            sanitize_display_url(result.youtube_url),
            type="primary",
            use_container_width=True,
        )
        if col_next.button("➕ Nächstes Video starten", use_container_width=True):
            _reset_wizard()
            st.rerun()


def render_upload_wizard_view(settings: AppSettings, repository: SqlBotRepository) -> None:
    st.header("🚀 Upload-Wizard")

    creds = GoogleOAuthCredentialProvider(settings, repository=repository)
    if not creds.has_connected_account():
        st.warning("Bitte unter **⚙️ Settings** zuerst ein Google-Konto verbinden.")
        return

    profiles = repository.list_profiles()
    if not profiles:
        st.error("Keine Upload-Profile in der Datenbank vorhanden.")
        return

    current_step = int(st.session_state.get(_WIZARD_STEP_KEY) or 1)
    _render_stepper(current_step)

    picker = GooglePhotosPickerClient(creds)
    if current_step == 1:
        _render_step1(settings, repository, creds, picker)
    elif current_step == 2:
        _render_step2(settings, repository, picker, profiles)
    elif current_step == 3:
        _render_step3(settings, repository, profiles)
    else:
        _render_step4()
