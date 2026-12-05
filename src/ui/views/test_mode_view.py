"""YT-Verwaltung: Reiner KI-Vergleich (AI-Brain vs. Gemini Direkt) mit persistenter Testdatei."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

import streamlit as st

from src.ai.metadata_generator import is_ai_brain_configured
from src.config.constants import MAX_VIDEO_FILE_SIZE_BYTES
from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord, VideoQueueItem
from src.security.sanitization import sanitize_filename
from src.storage.repository import SqlBotRepository
from src.ui.formatters import format_bytes, format_duration, format_resolution
from src.worker.test_mode import (
    SavedTestVideo,
    TestAIEngine,
    TestAIResult,
    build_context_from_saved_test_video,
    delete_saved_test_video,
    load_saved_test_video,
    run_single_ai_test,
    save_test_video,
)

_TEST_STATE_KEY = "ytbot_test_mode_state"
_UPLOADER_NONCE_KEY = "ytbot_mgmt_uploader_nonce"
_MODE_COMPARE = "⚖️ Beide vergleichen"
_MODE_AI_BRAIN = "🧠 Nur AI-Brain (Neu)"
_MODE_GEMINI_DIRECT = "✨ Nur Gemini Direkt (Alt)"
_MODE_OPTIONS = (_MODE_COMPARE, _MODE_AI_BRAIN, _MODE_GEMINI_DIRECT)

_TIER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("auto", "Policy (auto)"),
    ("fast", "Fast"),
    ("standard", "Standard"),
    ("deep", "Deep"),
)
_BUDGET_OPTIONS: tuple[tuple[bool | None, str], ...] = (
    (None, "Policy (auto)"),
    (False, "Free ($0)"),
    (True, "Paid erlaubt"),
)
_EXPECTED_SECONDS_BY_ENGINE: dict[str, float] = {
    "ai_brain:fast": 16.0,
    "ai_brain:standard": 28.0,
    "ai_brain:deep": 38.0,
    "ai_brain:auto": 26.0,
    "gemini_direct": 22.0,
}

T = TypeVar("T")


def _format_cost_summary(res: TestAIResult) -> str:
    if res.budget_label == "Free ($0)":
        return "$0.00 (Free)"
    usd = float(res.estimated_cost_usd or 0.0)
    cents = usd * 100.0
    cents_str = f"{cents:.2f}".replace(".", ",")
    if res.engine == TestAIEngine.GEMINI_DIRECT:
        if usd > 0.0:
            return f"~${usd:.4f} ({cents_str} ct, falls Paid-Key)"
        return "k. A. (keine Token-Daten)"
    if usd > 0.0:
        return f"${usd:.4f} ({cents_str} ct)"
    return "$0.0000 (Paid)"


def _format_tokens_summary(res: TestAIResult, video: VideoQueueItem) -> str:
    parts: list[str] = []
    if res.total_tokens > 0:
        tok_detail = f"{res.input_tokens:,} In / {res.output_tokens:,} Out".replace(",", ".")
        if res.thought_tokens > 0:
            tok_detail += f" / {res.thought_tokens:,} Thinking".replace(",", ".")
        total_str = f"{res.total_tokens:,}".replace(",", ".")
        parts.append(f"Tokens: {tok_detail} ({total_str} gesamt)")
    else:
        parts.append("Tokens: k. A.")

    ctx_parts: list[str] = []
    if res.prompt_chars > 0:
        ctx_parts.append(f"{res.prompt_chars:,} Zeichen Prompt".replace(",", "."))
    if video.duration_seconds is not None:
        ctx_parts.append(f"{format_duration(video.duration_seconds)} Video")
    if ctx_parts:
        parts.append(f"Kontext: {' + '.join(ctx_parts)}")
    return " • ".join(parts)


def _run_engine_with_progress(
    bar: Any,
    *,
    fn: Callable[[Callable[[str], None]], T],
    phase_start: float,
    phase_end: float,
    expected_seconds: float,
    label: str,
) -> T:
    """Führt einen KI-Lauf asynchron aus und aktualisiert den Fortschrittsbalken mit % & ETA."""
    action_lock = threading.Lock()
    latest_action = {"text": label}

    def _on_action(msg: str) -> None:
        clean = (msg or "").strip()
        if clean:
            with action_lock:
                latest_action["text"] = clean

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(fn, _on_action)
        while not future.done():
            elapsed = time.monotonic() - started
            ratio = min(0.94, elapsed / max(1.0, expected_seconds))
            pct = phase_start + (phase_end - phase_start) * ratio
            pct_int = max(1, min(99, int(round(pct * 100))))
            rem = max(0, int(round(expected_seconds - elapsed)))
            eta_txt = f"~{rem}s verbleibend" if rem > 0 else "läuft noch…"
            with action_lock:
                step_txt = latest_action["text"]
            bar.progress(
                min(0.99, max(0.01, pct)),
                text=f"{pct_int}% • {step_txt} ({elapsed:.0f}s, {eta_txt})",
            )
            time.sleep(0.25)
        result = future.result()

    end_pct_int = max(1, min(99, int(round(phase_end * 100))))
    bar.progress(min(0.99, phase_end), text=f"{end_pct_int}% • {label} fertig.")
    return result


def _render_result_card(res: TestAIResult, video: VideoQueueItem) -> None:
    with st.container(border=True):
        st.markdown(f"**{res.engine_label}**")
        if not res.ok or res.metadata is None:
            st.error(res.error or "Analyse fehlgeschlagen.")
            return
        tier_part = f" • Variante: `{res.tier_label}`" if res.tier_label else ""
        budget_part = f" • Budget: `{res.budget_label}`" if res.budget_label else ""
        st.caption(
            f"Modell: `{res.model_used}`{tier_part}{budget_part} • Dauer: `{res.duration_seconds:.2f}s`"
        )
        st.caption(
            f"Verbrauch: `{_format_cost_summary(res)}` • {_format_tokens_summary(res, video)}"
        )
        st.markdown(f"**Titel:** {res.metadata.title}")
        st.text_area(
            "Beschreibung",
            value=res.metadata.description,
            height=135,
            disabled=True,
            key=f"ytbot_mgmt_desc_{res.engine.value}",
        )
        if res.metadata.hashtags:
            st.caption(f"Hashtags: {' '.join(res.metadata.hashtags)}")
        if res.metadata.tags:
            st.caption(f"Tags: {', '.join(res.metadata.tags)}")


def _handle_new_test_upload(
    uploaded_file: Any,
    *,
    account_id: str,
    status_area: Any,
) -> None:
    if uploaded_file is None:
        return
    file_size = int(getattr(uploaded_file, "size", 0) or 0)
    if file_size > MAX_VIDEO_FILE_SIZE_BYTES:
        status_area.error(
            f"Datei zu groß ({format_bytes(file_size)} > {format_bytes(MAX_VIDEO_FILE_SIZE_BYTES)})."
        )
        return
    safe_name = sanitize_filename(getattr(uploaded_file, "name", "test_video.mp4"))
    mime_type = str(getattr(uploaded_file, "type", "") or "video/mp4")
    with status_area, st.spinner(f"Speichere '{safe_name}' & lese Video-Metadaten..."):
        try:
            save_test_video(
                account_id,
                uploaded_file,
                filename=safe_name,
                mime_type=mime_type,
                size_bytes=file_size,
            )
            st.session_state[_UPLOADER_NONCE_KEY] = (
                int(st.session_state.get(_UPLOADER_NONCE_KEY) or 0) + 1
            )
            st.session_state.pop(_TEST_STATE_KEY, None)
            st.rerun()
        except BotError as exc:
            st.error(f"Testdatei konnte nicht gespeichert werden: {exc}")


def _render_saved_video_section(
    account_id: str,
    saved_video: SavedTestVideo | None,
) -> SavedTestVideo | None:
    nonce = int(st.session_state.get(_UPLOADER_NONCE_KEY) or 0)
    file_status_area = st.container()

    if saved_video is not None:
        video_item, _, is_short = build_context_from_saved_test_video(saved_video)
        kind_badge = "📱 YouTube Short" if is_short else "🖥️ Standard-Video"
        loc_part = f" • 📍 {video_item.location_name}" if video_item.location_name else ""

        col_info, col_del = st.columns([3.4, 1.1], vertical_alignment="center")
        col_info.markdown(
            f"💾 **Gespeicherte Testdatei:** `{saved_video.filename}`  \n"
            f"{kind_badge} • {format_resolution(video_item.width, video_item.height)} • "
            f"{format_duration(video_item.duration_seconds)} • {format_bytes(saved_video.size_bytes)}"
            f"{loc_part}"
        )
        if col_del.button(
            "🗑️ Testdatei löschen",
            key=f"ytbot_mgmt_delete_testfile_{account_id}",
            width="stretch",
        ):
            delete_saved_test_video(account_id)
            st.session_state.pop(_TEST_STATE_KEY, None)
            st.rerun()

        with st.expander("📁 Andere Testdatei hochladen & ersetzen"):
            replacement = st.file_uploader(
                "Neues Testvideo auswählen (MP4, MOV, M4V, WEBM)",
                type=["mp4", "mov", "m4v", "webm"],
                accept_multiple_files=False,
                key=f"ytbot_mgmt_uploader_{account_id}_{nonce}",
            )
            if replacement is not None:
                _handle_new_test_upload(
                    replacement,
                    account_id=account_id,
                    status_area=file_status_area,
                )
        return saved_video

    new_upload = st.file_uploader(
        "Testvideo hochladen & speichern (MP4, MOV, M4V, WEBM)",
        type=["mp4", "mov", "m4v", "webm"],
        accept_multiple_files=False,
        key=f"ytbot_mgmt_uploader_{account_id}_{nonce}",
    )
    if new_upload is not None:
        _handle_new_test_upload(
            new_upload,
            account_id=account_id,
            status_area=file_status_area,
        )
    return None


def render_test_mode_view(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    """Rendert die Seite `🛠️ YT-Verwaltung` mit reinem KI-Vergleich & persistenter Testdatei."""
    _ = repository
    channel_label = current_account.youtube_channel_title or current_account.email
    brain_ready = is_ai_brain_configured()
    gemini_ready = settings.has_gemini_configured

    with st.container(border=True):
        st.subheader("🛠️ YT-Verwaltung • 🧠 KI-Vergleich")
        brain_badge = "Connected" if brain_ready else "Not configured"
        gemini_badge = "Ready" if gemini_ready else "Not configured"
        st.caption(
            f"Kanal: **{channel_label}** • "
            f"AI-Brain: `{brain_badge}` • Gemini Direct: `{gemini_badge}` • "
            "Reiner KI-Vergleich ohne YouTube-Upload"
        )

        saved_video = _render_saved_video_section(
            current_account.account_id,
            load_saved_test_video(current_account.account_id),
        )

        mode_key = f"ytbot_mgmt_mode_{current_account.account_id}"
        if st.session_state.get(mode_key) not in _MODE_OPTIONS:
            st.session_state[mode_key] = _MODE_COMPARE

        selected_mode = st.segmented_control(
            "KI-Vergleichsmodus",
            options=list(_MODE_OPTIONS),
            selection_mode="single",
            required=True,
            key=mode_key,
            width="stretch",
        )

        use_brain = selected_mode in {_MODE_COMPARE, _MODE_AI_BRAIN}
        use_gemini = selected_mode in {_MODE_COMPARE, _MODE_GEMINI_DIRECT}

        selected_tier = "auto"
        selected_allow_paid: bool | None = None
        gemini_model_override = settings.gemini_model

        if use_brain and use_gemini:
            c_tier, c_budget, c_gem = st.columns(3)
        elif use_brain:
            c_tier, c_budget = st.columns(2)
            c_gem = None
        else:
            c_tier = c_budget = None
            c_gem = st.container()

        if c_tier is not None and c_budget is not None:
            tier_vals = [val for val, _ in _TIER_OPTIONS]
            tier_labels = dict(_TIER_OPTIONS)
            selected_tier = str(
                c_tier.selectbox(
                    "AI-Brain Tier",
                    options=tier_vals,
                    index=0,
                    format_func=lambda v: tier_labels.get(v, v),
                    key=f"ytbot_mgmt_tier_{current_account.account_id}",
                )
            )
            budget_vals = [val for val, _ in _BUDGET_OPTIONS]
            budget_labels = dict(_BUDGET_OPTIONS)
            selected_allow_paid = c_budget.selectbox(
                "AI-Brain Budget",
                options=budget_vals,
                index=0,
                format_func=lambda v: budget_labels.get(v, str(v)),
                key=f"ytbot_mgmt_budget_{current_account.account_id}",
            )

        if c_gem is not None:
            models = list(settings.allowed_models)
            model_idx = models.index(settings.gemini_model) if settings.gemini_model in models else 0
            gemini_model_override = str(
                c_gem.selectbox(
                    "Gemini Modell (Alt)",
                    options=models,
                    index=model_idx,
                    key=f"ytbot_mgmt_gemini_model_{current_account.account_id}",
                )
            )

        btn_label = "⚖️ KI-Vergleich starten" if selected_mode == _MODE_COMPARE else "🧪 KI-Analyse starten"
        run_clicked = st.button(
            btn_label,
            type="primary",
            disabled=saved_video is None,
            width="stretch",
            key="ytbot_mgmt_run_compare_btn",
        )

        status_area = st.container()

        if run_clicked and saved_video is not None:
            video, profile, is_short = build_context_from_saved_test_video(saved_video)
            results: dict[str, TestAIResult] = {}
            with status_area:
                bar = st.progress(0.03, text="3% • Starte KI-Analyse...")
                if selected_mode == _MODE_COMPARE:
                    brain_est = _EXPECTED_SECONDS_BY_ENGINE.get(
                        f"ai_brain:{selected_tier}", 26.0
                    )
                    results[TestAIEngine.AI_BRAIN.value] = _run_engine_with_progress(
                        bar,
                        fn=lambda cb: run_single_ai_test(
                            saved_video.video_path,
                            video,
                            profile,
                            engine=TestAIEngine.AI_BRAIN,
                            settings=settings,
                            ai_brain_tier=selected_tier,
                            ai_brain_allow_paid=selected_allow_paid,
                            on_action=cb,
                        ),
                        phase_start=0.05,
                        phase_end=0.52,
                        expected_seconds=brain_est,
                        label="AI-Brain (Neu)",
                    )
                    results[TestAIEngine.GEMINI_DIRECT.value] = _run_engine_with_progress(
                        bar,
                        fn=lambda cb: run_single_ai_test(
                            saved_video.video_path,
                            video,
                            profile,
                            engine=TestAIEngine.GEMINI_DIRECT,
                            settings=settings,
                            gemini_model_override=gemini_model_override,
                            on_action=cb,
                        ),
                        phase_start=0.52,
                        phase_end=0.98,
                        expected_seconds=_EXPECTED_SECONDS_BY_ENGINE["gemini_direct"],
                        label="Gemini Direkt (Alt)",
                    )
                else:
                    target_engine = (
                        TestAIEngine.AI_BRAIN
                        if selected_mode == _MODE_AI_BRAIN
                        else TestAIEngine.GEMINI_DIRECT
                    )
                    est = (
                        _EXPECTED_SECONDS_BY_ENGINE.get(f"ai_brain:{selected_tier}", 26.0)
                        if target_engine == TestAIEngine.AI_BRAIN
                        else _EXPECTED_SECONDS_BY_ENGINE["gemini_direct"]
                    )
                    lbl = (
                        "AI-Brain (Neu)"
                        if target_engine == TestAIEngine.AI_BRAIN
                        else "Gemini Direkt (Alt)"
                    )
                    results[target_engine.value] = _run_engine_with_progress(
                        bar,
                        fn=lambda cb: run_single_ai_test(
                            saved_video.video_path,
                            video,
                            profile,
                            engine=target_engine,
                            settings=settings,
                            gemini_model_override=gemini_model_override,
                            ai_brain_tier=selected_tier,
                            ai_brain_allow_paid=selected_allow_paid,
                            on_action=cb,
                        ),
                        phase_start=0.05,
                        phase_end=0.98,
                        expected_seconds=est,
                        label=lbl,
                    )
                bar.progress(1.0, text="100% • KI-Analyse abgeschlossen!")

            st.session_state[_TEST_STATE_KEY] = {
                "account_id": current_account.account_id,
                "filename": saved_video.filename,
                "video": video,
                "is_short": is_short,
                "results": results,
            }

    saved_state = st.session_state.get(_TEST_STATE_KEY)
    if (
        not isinstance(saved_state, dict)
        or saved_video is None
        or saved_state.get("account_id") != current_account.account_id
        or saved_state.get("filename") != saved_video.filename
    ):
        return

    video_info: VideoQueueItem = saved_state["video"]
    is_short_flag = bool(saved_state.get("is_short"))
    results_map: dict[str, TestAIResult] = saved_state.get("results") or {}
    ordered_results = list(results_map.values())
    if not ordered_results:
        return

    with st.container(border=True):
        kind_label = "📱 YouTube Short" if is_short_flag else "🖥️ Standard-Video"
        st.caption(
            f"Video: **{video_info.filename}** • {kind_label} • "
            f"{format_resolution(video_info.width, video_info.height)} • "
            f"{format_duration(video_info.duration_seconds)} • {format_bytes(video_info.size_bytes)}"
        )
        if len(ordered_results) == 2:
            c_left, c_right = st.columns(2)
            with c_left:
                _render_result_card(ordered_results[0], video_info)
            with c_right:
                _render_result_card(ordered_results[1], video_info)
        else:
            _render_result_card(ordered_results[0], video_info)
