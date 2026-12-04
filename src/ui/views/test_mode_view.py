"""Testmodus-Ansicht: Unlisted-Short-Upload & direkter KI-Vergleich (Alt vs. Neu)."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

from src.ai.metadata_generator import is_ai_brain_configured
from src.config.constants import MAX_VIDEO_FILE_SIZE_BYTES
from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord, UploadProfile, UploadResult, VideoQueueItem
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.media.probe import probe_video_file, resolve_probe_location_name
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.security.sanitization import get_safe_filepath, sanitize_display_url, sanitize_filename
from src.storage.repository import SqlBotRepository
from src.ui.formatters import format_bytes, format_duration, format_resolution
from src.worker.test_mode import (
    TestAIEngine,
    TestAIResult,
    build_test_video_context,
    run_single_ai_test,
    upload_test_short_unlisted,
)

_TEST_STATE_KEY = "ytbot_test_mode_state"
_MODE_AI_BRAIN = "🧠 Neu: AI-Brain"
_MODE_GEMINI_DIRECT = "✨ Alt: Gemini Direkt"
_MODE_COMPARE = "⚖️ Beide vergleichen"
_MODE_OPTIONS = (_MODE_AI_BRAIN, _MODE_GEMINI_DIRECT, _MODE_COMPARE)


def _materialize_uploaded_video(
    uploaded_file: Any,
    tmp_dir: str,
) -> tuple[Path, VideoQueueItem, UploadProfile, bool]:
    safe_name = sanitize_filename(getattr(uploaded_file, "name", "test_short.mp4"))
    target = get_safe_filepath(Path(tmp_dir), safe_name)
    uploaded_file.seek(0)
    with target.open("wb") as handle:
        shutil.copyfileobj(uploaded_file, handle, length=1024 * 1024)
    try:
        probe_res = probe_video_file(target)
    except BotError:
        probe_res = None
    location_name = resolve_probe_location_name(probe_res)
    file_size = int(getattr(uploaded_file, "size", 0) or target.stat().st_size)
    mime_type = str(getattr(uploaded_file, "type", "") or "video/mp4")
    video, profile, is_short = build_test_video_context(
        filename=safe_name,
        mime_type=mime_type,
        size_bytes=file_size,
        probe_res=probe_res,
        location_name=location_name,
    )
    return target, video, profile, is_short


def _render_result_card(res: TestAIResult) -> None:
    with st.container(border=True):
        st.markdown(f"**{res.engine_label}**")
        if not res.ok or res.metadata is None:
            st.error(res.error or "Analyse fehlgeschlagen.")
            return
        st.caption(f"Modell: `{res.model_used}` • Dauer: `{res.duration_seconds:.2f}s`")
        st.markdown(f"**Titel:** {res.metadata.title}")
        st.text_area(
            "Beschreibung",
            value=res.metadata.description,
            height=130,
            disabled=True,
            key=f"ytbot_test_desc_{res.engine.value}",
        )
        if res.metadata.hashtags:
            st.caption(f"Hashtags: {' '.join(res.metadata.hashtags)}")
        if res.metadata.tags:
            st.caption(f"Tags: {', '.join(res.metadata.tags)}")


def _perform_unlisted_upload(
    uploaded_file: Any,
    *,
    settings: AppSettings,
    repository: SqlBotRepository,
    account: GoogleAccountRecord,
    result: TestAIResult,
    status_area: Any,
) -> UploadResult | None:
    if result.metadata is None:
        status_area.error("Keine gültigen Metadaten für den Upload vorhanden.")
        return None
    with status_area, st.spinner(
        f"Lade Short mit '{result.engine_label}' als Nicht gelistet auf YouTube hoch..."
    ):
        try:
            with tempfile.TemporaryDirectory(prefix="ytbot_test_up_") as tmp_dir:
                local_path, _, profile, is_short = _materialize_uploaded_video(
                    uploaded_file, tmp_dir
                )
                creds = GoogleOAuthCredentialProvider(
                    settings,
                    repository=repository,
                    account_id=account.account_id,
                )
                yt_client = YouTubeUploaderClient(creds)
                return upload_test_short_unlisted(
                    local_path,
                    metadata=result.metadata,
                    profile=profile,
                    is_short=is_short,
                    youtube_client=yt_client,
                )
        except BotError as exc:
            st.error(f"YouTube-Upload fehlgeschlagen: {exc}")
            return None


def render_test_mode_view(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    """Rendert den isolierten Testmodus für Unlisted-Short-Uploads & KI-Vergleich."""
    channel_label = current_account.youtube_channel_title or current_account.email
    brain_ready = is_ai_brain_configured()
    gemini_ready = settings.has_gemini_configured

    with st.container(border=True):
        st.subheader("🧪 KI-Testmodus (Nicht gelisteter Short-Upload)")
        brain_badge = "Connected" if brain_ready else "Not configured"
        gemini_badge = "Ready" if gemini_ready else "Not configured"
        st.caption(
            f"Kanal: **{channel_label}** • "
            f"AI-Brain: `{brain_badge}` • Gemini Direct: `{gemini_badge}`"
        )
        st.info(
            "Uploads aus diesem Tab erfolgen immer als **🔒 Nicht gelistet (Unlisted)** "
            "und verändern weder Warteschlange, Google Drive noch deinen Tageszeitplan."
        )

        uploaded_file = st.file_uploader(
            "Test-Short auswählen (MP4, MOV, M4V, WEBM)",
            type=["mp4", "mov", "m4v", "webm"],
            accept_multiple_files=False,
            key=f"ytbot_test_uploader_{current_account.account_id}",
        )

        mode_key = f"ytbot_test_mode_choice_{current_account.account_id}"
        if st.session_state.get(mode_key) not in _MODE_OPTIONS:
            st.session_state[mode_key] = _MODE_COMPARE

        selected_mode = st.segmented_control(
            "KI-Engine für Test",
            options=list(_MODE_OPTIONS),
            selection_mode="single",
            required=True,
            key=mode_key,
            width="stretch",
        )

        gemini_model_override = settings.gemini_model
        if selected_mode in {_MODE_GEMINI_DIRECT, _MODE_COMPARE}:
            models = list(settings.allowed_models)
            model_idx = models.index(settings.gemini_model) if settings.gemini_model in models else 0
            gemini_model_override = str(
                st.selectbox(
                    "Gemini Modell (Alt)",
                    options=models,
                    index=model_idx,
                    key=f"ytbot_test_gemini_model_{current_account.account_id}",
                )
            )

        file_too_large = False
        file_sig = ""
        if uploaded_file is not None:
            file_size = int(getattr(uploaded_file, "size", 0) or 0)
            file_sig = f"{current_account.account_id}:{uploaded_file.name}:{file_size}"
            if file_size > MAX_VIDEO_FILE_SIZE_BYTES:
                file_too_large = True
                st.error(
                    f"Datei zu groß ({format_bytes(file_size)} > {format_bytes(MAX_VIDEO_FILE_SIZE_BYTES)})."
                )

        run_preview_clicked = False
        run_and_upload_clicked = False
        compare_clicked = False
        if selected_mode == _MODE_COMPARE:
            compare_clicked = st.button(
                "⚖️ Beide KIs vergleichen (ohne Upload)",
                type="primary",
                disabled=uploaded_file is None or file_too_large,
                width="stretch",
                key="ytbot_test_compare_btn",
            )
        else:
            col_prev, col_up = st.columns(2, vertical_alignment="center")
            run_preview_clicked = col_prev.button(
                "🧪 Nur KI testen (Vorschau)",
                disabled=uploaded_file is None or file_too_large,
                width="stretch",
                key="ytbot_test_preview_btn",
            )
            run_and_upload_clicked = col_up.button(
                "🔒 Testen & Nicht gelistet hochladen",
                type="primary",
                disabled=uploaded_file is None or file_too_large,
                width="stretch",
                key="ytbot_test_run_upload_btn",
            )

        status_area = st.container()

        if uploaded_file is not None and not file_too_large and (
            compare_clicked or run_preview_clicked or run_and_upload_clicked
        ):
            with (
                status_area,
                st.spinner("Analysiere Testvideo mit ausgewählter KI..."),
                tempfile.TemporaryDirectory(prefix="ytbot_test_run_") as tmp_dir,
            ):
                local_path, video, profile, is_short = _materialize_uploaded_video(
                    uploaded_file, tmp_dir
                )
                results: dict[str, TestAIResult] = {}
                if compare_clicked:
                    results[TestAIEngine.AI_BRAIN.value] = run_single_ai_test(
                        local_path,
                        video,
                        profile,
                        engine=TestAIEngine.AI_BRAIN,
                        settings=settings,
                    )
                    results[TestAIEngine.GEMINI_DIRECT.value] = run_single_ai_test(
                        local_path,
                        video,
                        profile,
                        engine=TestAIEngine.GEMINI_DIRECT,
                        settings=settings,
                        gemini_model_override=gemini_model_override,
                    )
                else:
                    target_engine = (
                        TestAIEngine.AI_BRAIN
                        if selected_mode == _MODE_AI_BRAIN
                        else TestAIEngine.GEMINI_DIRECT
                    )
                    results[target_engine.value] = run_single_ai_test(
                        local_path,
                        video,
                        profile,
                        engine=target_engine,
                        settings=settings,
                        gemini_model_override=gemini_model_override,
                    )

                uploaded_res: UploadResult | None = None
                if run_and_upload_clicked:
                    only_result = next(iter(results.values()))
                    if only_result.ok and only_result.metadata is not None:
                        try:
                            creds = GoogleOAuthCredentialProvider(
                                settings,
                                repository=repository,
                                account_id=current_account.account_id,
                            )
                            uploaded_res = upload_test_short_unlisted(
                                local_path,
                                metadata=only_result.metadata,
                                profile=profile,
                                is_short=is_short,
                                youtube_client=YouTubeUploaderClient(creds),
                            )
                        except BotError as exc:
                            st.error(f"YouTube-Upload fehlgeschlagen: {exc}")

            st.session_state[_TEST_STATE_KEY] = {
                "file_sig": file_sig,
                "video": video,
                "is_short": is_short,
                "results": results,
                "upload_result": uploaded_res,
            }

    saved = st.session_state.get(_TEST_STATE_KEY)
    if not isinstance(saved, dict) or (file_sig and saved.get("file_sig") != file_sig):
        return

    video_info: VideoQueueItem = saved["video"]
    is_short_flag = bool(saved.get("is_short"))
    results_map: dict[str, TestAIResult] = saved.get("results") or {}

    with st.container(border=True):
        kind_label = "📱 YouTube Short" if is_short_flag else "🖥️ Standard-Video"
        st.caption(
            f"Video: **{video_info.filename}** • {kind_label} • "
            f"{format_resolution(video_info.width, video_info.height)} • "
            f"{format_duration(video_info.duration_seconds)} • {format_bytes(video_info.size_bytes)}"
        )
        if not is_short_flag:
            st.warning(
                "Hinweis: Das Video wurde nicht als Hochkant-Short (≤ 180 s) erkannt und würde "
                "als reguläres nicht-gelistetes Video hochgeladen."
            )

        ordered_results = list(results_map.values())
        if len(ordered_results) == 2:
            c_left, c_right = st.columns(2)
            with c_left:
                _render_result_card(ordered_results[0])
            with c_right:
                _render_result_card(ordered_results[1])
        elif len(ordered_results) == 1:
            _render_result_card(ordered_results[0])

        upload_trigger: TestAIResult | None = None
        if uploaded_file is not None and any(r.ok for r in ordered_results):
            if len(ordered_results) == 2:
                b_left, b_right = st.columns(2, vertical_alignment="center")
                if ordered_results[0].ok and b_left.button(
                    "🔒 AI-Brain-Version (Nicht gelistet) hochladen",
                    type="primary",
                    width="stretch",
                    key="ytbot_test_upload_brain_btn",
                ):
                    upload_trigger = ordered_results[0]
                if ordered_results[1].ok and b_right.button(
                    "🔒 Gemini-Direkt-Version (Nicht gelistet) hochladen",
                    type="primary",
                    width="stretch",
                    key="ytbot_test_upload_gemini_btn",
                ):
                    upload_trigger = ordered_results[1]
            elif ordered_results[0].ok and st.button(
                "🔒 Dieses Ergebnis als Nicht gelistet hochladen",
                type="primary",
                width="stretch",
                key="ytbot_test_upload_single_btn",
            ):
                upload_trigger = ordered_results[0]

        upload_status_area = st.container()
        if upload_trigger is not None:
            new_upload = _perform_unlisted_upload(
                uploaded_file,
                settings=settings,
                repository=repository,
                account=current_account,
                result=upload_trigger,
                status_area=upload_status_area,
            )
            if new_upload is not None:
                saved["upload_result"] = new_upload

        final_upload = saved.get("upload_result")
        if isinstance(final_upload, UploadResult):
            upload_status_area.success(
                f"Test-Upload als **Nicht gelistet** abgeschlossen: **{final_upload.title}**"
            )
            upload_status_area.link_button(
                "▶️ Nicht gelistetes Video auf YouTube öffnen",
                sanitize_display_url(final_upload.youtube_url),
                type="primary",
                width="stretch",
            )
