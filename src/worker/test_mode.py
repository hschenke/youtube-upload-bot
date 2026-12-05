"""Isolierter KI-Vergleich (AI-Brain vs. Gemini Direkt) mit persistenter Testdatei."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO

from src.ai.metadata_generator import (
    AIBrainVideoMetadataGenerator,
    GeminiVideoMetadataGenerator,
    MetadataUsageStats,
    VideoMetadataGenerator,
    is_ai_brain_configured,
)
from src.config.constants import DEFAULT_TEST_VIDEOS_DIR, MAX_VIDEO_FILE_SIZE_BYTES
from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus, VideoQueueStatus
from src.domain.exceptions import BotError, InputValidationError
from src.domain.models import MediaProbeResult, UploadProfile, VideoQueueItem
from src.domain.schemas import GeneratedVideoMetadata
from src.media.probe import probe_video_file, resolve_probe_location_name
from src.security.sanitization import get_safe_filepath, sanitize_filename
from src.worker.pipeline import build_auto_upload_profile

logger = logging.getLogger(__name__)
_META_FILENAME = "meta.json"
_TIER_DISPLAY: dict[str, str] = {
    "fast": "Fast",
    "standard": "Standard",
    "deep": "Deep",
    "direct": "Direkt",
    "auto": "Auto",
}
_BUDGET_DISPLAY: dict[str, str] = {
    "free": "Free ($0)",
    "paid": "Paid",
    "direct": "Direkt-Key",
}


class TestAIEngine(StrEnum):
    """Auswählbare KI-Engine im isolierten Vergleich (ohne stillen Cross-Fallback)."""

    AI_BRAIN = "ai_brain"
    GEMINI_DIRECT = "gemini_direct"


@dataclass(frozen=True)
class SavedTestVideo:
    """Persistierte Testvideo-Datei samt Probe-Metadaten pro Google-Konto."""

    video_path: Path
    filename: str
    mime_type: str
    size_bytes: int
    saved_at: str
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    fps: float | None = None
    creation_time: str | None = None
    location_name: str | None = None


@dataclass(frozen=True)
class TestAIResult:
    """Ergebnis eines einzelnen KI-Testlaufs inkl. Modell-, Tier-, Budget- & Token-Telemetrie."""

    engine: TestAIEngine
    engine_label: str
    model_used: str
    duration_seconds: float
    metadata: GeneratedVideoMetadata | None = None
    error: str = ""
    tier_label: str = ""
    budget_label: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    estimated_cost_usd: float = 0.0
    prompt_chars: int = 0

    @property
    def ok(self) -> bool:
        return self.metadata is not None and not self.error

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.thought_tokens


def _infer_orientation(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    ratio_diff = abs(width - height) / max(width, height)
    if ratio_diff <= 0.05:
        return "square"
    return "portrait" if height > width else "landscape"


def _resolve_account_test_dir(account_id: str, base_dir: Path | None = None) -> Path:
    root = (base_dir or Path(DEFAULT_TEST_VIDEOS_DIR)).resolve()
    account_hash = hashlib.sha256((account_id or "default").strip().encode("utf-8")).hexdigest()[:16]
    target_dir = (root / account_hash).resolve()
    if not target_dir.is_relative_to(root):
        raise InputValidationError("Ungültiger Testvideo-Speicherpfad.")
    return target_dir


def save_test_video(
    account_id: str,
    stream: BinaryIO,
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    base_dir: Path | None = None,
    probe_fn: Callable[[Path], MediaProbeResult] = probe_video_file,
    location_fn: Callable[[MediaProbeResult | None], str | None] = resolve_probe_location_name,
) -> SavedTestVideo:
    """Speichert genau ein Testvideo dauerhaft pro Konto (inkl. ffprobe & Location)."""
    if size_bytes > MAX_VIDEO_FILE_SIZE_BYTES:
        raise InputValidationError(
            f"Testvideo überschreitet das Limit ({size_bytes} > {MAX_VIDEO_FILE_SIZE_BYTES} Bytes)."
        )

    delete_saved_test_video(account_id, base_dir=base_dir)
    acct_dir = _resolve_account_test_dir(account_id, base_dir=base_dir)
    acct_dir.mkdir(parents=True, exist_ok=True)

    safe_name = sanitize_filename(filename or "test_video.mp4")
    target_path = get_safe_filepath(acct_dir, safe_name)
    if target_path.name == _META_FILENAME:
        target_path = get_safe_filepath(acct_dir, f"video_{safe_name}")

    stream.seek(0)
    with target_path.open("wb") as handle:
        shutil.copyfileobj(stream, handle, length=1024 * 1024)

    actual_size = target_path.stat().st_size
    if actual_size > MAX_VIDEO_FILE_SIZE_BYTES:
        target_path.unlink(missing_ok=True)
        raise InputValidationError("Testvideo überschreitet das 512-MB-Limit.")

    try:
        probe_res: MediaProbeResult | None = probe_fn(target_path)
    except BotError:
        probe_res = None
    location_name = location_fn(probe_res)
    saved_at = datetime.now(UTC).replace(microsecond=0).isoformat()

    payload = {
        "saved_filename": target_path.name,
        "filename": safe_name,
        "mime_type": (mime_type or "video/mp4").strip(),
        "size_bytes": int(actual_size),
        "saved_at": saved_at,
        "width": probe_res.display_width if probe_res else None,
        "height": probe_res.display_height if probe_res else None,
        "duration_seconds": probe_res.duration_seconds if probe_res else None,
        "fps": probe_res.fps if probe_res else None,
        "creation_time": probe_res.creation_time if probe_res else None,
        "location_name": location_name,
    }
    meta_path = get_safe_filepath(acct_dir, _META_FILENAME)
    meta_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    return SavedTestVideo(
        video_path=target_path,
        filename=safe_name,
        mime_type=payload["mime_type"],
        size_bytes=int(actual_size),
        saved_at=saved_at,
        width=payload["width"],
        height=payload["height"],
        duration_seconds=payload["duration_seconds"],
        fps=payload["fps"],
        creation_time=payload["creation_time"],
        location_name=location_name,
    )


def load_saved_test_video(
    account_id: str,
    *,
    base_dir: Path | None = None,
) -> SavedTestVideo | None:
    """Lädt das gespeicherte Testvideo eines Kontos (falls vorhanden und intakt)."""
    acct_dir = _resolve_account_test_dir(account_id, base_dir=base_dir)
    meta_path = get_safe_filepath(acct_dir, _META_FILENAME)
    if not meta_path.is_file():
        return None
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None

    stored_name = str(raw.get("saved_filename") or "").strip()
    if not stored_name:
        return None
    try:
        video_path = get_safe_filepath(acct_dir, stored_name)
    except (ValueError, InputValidationError):
        return None
    if not video_path.is_file():
        return None

    return SavedTestVideo(
        video_path=video_path,
        filename=str(raw.get("filename") or stored_name),
        mime_type=str(raw.get("mime_type") or "video/mp4"),
        size_bytes=int(raw.get("size_bytes") or video_path.stat().st_size),
        saved_at=str(raw.get("saved_at") or ""),
        width=raw.get("width"),
        height=raw.get("height"),
        duration_seconds=raw.get("duration_seconds"),
        fps=raw.get("fps"),
        creation_time=raw.get("creation_time"),
        location_name=raw.get("location_name"),
    )


def delete_saved_test_video(
    account_id: str,
    *,
    base_dir: Path | None = None,
) -> bool:
    """Löscht das gespeicherte Testvideo samt Metadaten für das angegebene Konto."""
    acct_dir = _resolve_account_test_dir(account_id, base_dir=base_dir)
    if not acct_dir.exists():
        return False
    removed = False
    for child in acct_dir.iterdir():
        if child.is_file():
            child.unlink(missing_ok=True)
            removed = True
    with contextlib.suppress(OSError):
        acct_dir.rmdir()
    return removed


def build_test_video_context(
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    probe_res: MediaProbeResult | None,
    location_name: str | None = None,
) -> tuple[VideoQueueItem, UploadProfile, bool]:
    """Erzeugt ein transientes Test-Video-Objekt und ein Upload-Profil für den KI-Vergleich."""
    width = probe_res.display_width if probe_res else None
    height = probe_res.display_height if probe_res else None
    video = VideoQueueItem(
        id="test_short",
        drive_file_id="",
        filename=filename,
        mime_type=mime_type or "video/mp4",
        size_bytes=max(0, int(size_bytes)),
        width=width,
        height=height,
        duration_seconds=probe_res.duration_seconds if probe_res else None,
        fps=probe_res.fps if probe_res else None,
        orientation=_infer_orientation(width, height),
        recorded_at=probe_res.creation_time if probe_res else None,
        status=VideoQueueStatus.QUEUED,
        location_name=(location_name or "").strip() or None,
    )
    auto_profile, is_short = build_auto_upload_profile(video)
    return video, replace(auto_profile, privacy_status=PrivacyStatus.UNLISTED), is_short


def build_context_from_saved_test_video(
    saved: SavedTestVideo,
) -> tuple[VideoQueueItem, UploadProfile, bool]:
    """Baut VideoQueueItem, UploadProfile und Short-Flag direkt aus `SavedTestVideo`."""
    video = VideoQueueItem(
        id="test_short",
        drive_file_id="",
        filename=saved.filename,
        mime_type=saved.mime_type or "video/mp4",
        size_bytes=max(0, int(saved.size_bytes)),
        width=saved.width,
        height=saved.height,
        duration_seconds=saved.duration_seconds,
        fps=saved.fps,
        orientation=_infer_orientation(saved.width, saved.height),
        recorded_at=saved.creation_time,
        status=VideoQueueStatus.QUEUED,
        location_name=(saved.location_name or "").strip() or None,
    )
    auto_profile, is_short = build_auto_upload_profile(video)
    return video, replace(auto_profile, privacy_status=PrivacyStatus.UNLISTED), is_short


def _format_tier_label(raw_tier: str, fallback: str) -> str:
    clean = (raw_tier or fallback).strip().lower()
    return _TIER_DISPLAY.get(clean, clean.title() if clean else fallback)


def _format_budget_label(raw_budget: str, fallback: str) -> str:
    clean = (raw_budget or fallback).strip().lower()
    return _BUDGET_DISPLAY.get(clean, clean.title() if clean else fallback)


def run_single_ai_test(
    video_path: Path,
    video: VideoQueueItem,
    profile: UploadProfile,
    *,
    engine: TestAIEngine,
    settings: AppSettings,
    gemini_model_override: str = "",
    ai_brain_tier: str = "auto",
    ai_brain_allow_paid: bool | None = None,
    on_action: Callable[[str], None] | None = None,
    ai_brain_generator: VideoMetadataGenerator | None = None,
    gemini_generator: VideoMetadataGenerator | None = None,
) -> TestAIResult:
    """Führt genau eine KI-Engine ohne Cross-Fallback aus und liefert volle Usage-Telemetrie."""
    started = time.monotonic()
    if engine == TestAIEngine.AI_BRAIN:
        label = "Neu: AI-Brain"
        if ai_brain_generator is None and not is_ai_brain_configured():
            return TestAIResult(
                engine=engine,
                engine_label=label,
                model_used="",
                duration_seconds=0.0,
                error="AI_BRAIN_KEY ist nicht konfiguriert.",
            )
        generator: VideoMetadataGenerator = ai_brain_generator or AIBrainVideoMetadataGenerator(
            tier=ai_brain_tier,
            allow_paid=ai_brain_allow_paid,
            on_action=on_action,
        )
        try:
            metadata = generator.generate(video_path, video, profile)
            model_used = str(getattr(generator, "last_model_used", "") or "ai_brain (auto)")
            usage = getattr(generator, "last_usage", None)
            if isinstance(usage, MetadataUsageStats):
                tier_lbl = _format_tier_label(usage.tier, ai_brain_tier)
                budget_fallback = (
                    "paid" if ai_brain_allow_paid else ("free" if ai_brain_allow_paid is False else "free")
                )
                budget_lbl = _format_budget_label(usage.budget_mode, budget_fallback)
                in_tok = usage.input_tokens
                out_tok = usage.output_tokens
                thought_tok = usage.thought_tokens
                est_cost = usage.estimated_cost_usd
                prompt_chars = usage.prompt_chars
            else:
                tier_lbl = _format_tier_label(ai_brain_tier, "auto")
                budget_lbl = _format_budget_label(
                    "paid" if ai_brain_allow_paid else "free", "free"
                )
                in_tok = out_tok = thought_tok = prompt_chars = 0
                est_cost = 0.0
            return TestAIResult(
                engine=engine,
                engine_label=label,
                model_used=model_used,
                duration_seconds=round(time.monotonic() - started, 2),
                metadata=metadata,
                tier_label=tier_lbl,
                budget_label=budget_lbl,
                input_tokens=in_tok,
                output_tokens=out_tok,
                thought_tokens=thought_tok,
                estimated_cost_usd=est_cost,
                prompt_chars=prompt_chars,
            )
        except Exception as exc:
            logger.warning("KI-Vergleich AI-Brain fehlgeschlagen: %s", type(exc).__name__)
            return TestAIResult(
                engine=engine,
                engine_label=label,
                model_used="",
                duration_seconds=round(time.monotonic() - started, 2),
                error=f"{type(exc).__name__}: {str(exc)[:220]}",
            )

    label = "Alt: Gemini Direkt"
    eff_settings = settings
    clean_override = gemini_model_override.strip()
    if clean_override and clean_override in settings.allowed_models:
        eff_settings = replace(settings, gemini_model=clean_override)

    if gemini_generator is None and not eff_settings.has_gemini_configured:
        return TestAIResult(
            engine=engine,
            engine_label=label,
            model_used="",
            duration_seconds=0.0,
            error="GEMINI_API_KEY ist nicht konfiguriert.",
        )

    try:
        if on_action is not None:
            on_action(f"✨ Gemini Direkt via {eff_settings.gemini_model}...")
        gen: VideoMetadataGenerator = gemini_generator or GeminiVideoMetadataGenerator(eff_settings)
        metadata = gen.generate(video_path, video, profile)
        model_used = str(getattr(gen, "last_model_used", "") or eff_settings.gemini_model)
        usage = getattr(gen, "last_usage", None)
        if isinstance(usage, MetadataUsageStats):
            in_tok = usage.input_tokens
            out_tok = usage.output_tokens
            thought_tok = usage.thought_tokens
            est_cost = usage.estimated_cost_usd
            prompt_chars = usage.prompt_chars
        else:
            in_tok = out_tok = thought_tok = prompt_chars = 0
            est_cost = 0.0
        return TestAIResult(
            engine=engine,
            engine_label=label,
            model_used=model_used,
            duration_seconds=round(time.monotonic() - started, 2),
            metadata=metadata,
            tier_label="Direkt",
            budget_label="Direkt-Key",
            input_tokens=in_tok,
            output_tokens=out_tok,
            thought_tokens=thought_tok,
            estimated_cost_usd=est_cost,
            prompt_chars=prompt_chars,
        )
    except Exception as exc:
        logger.warning("KI-Vergleich Gemini Direkt fehlgeschlagen: %s", type(exc).__name__)
        return TestAIResult(
            engine=engine,
            engine_label=label,
            model_used="",
            duration_seconds=round(time.monotonic() - started, 2),
            error=f"{type(exc).__name__}: {str(exc)[:220]}",
        )
