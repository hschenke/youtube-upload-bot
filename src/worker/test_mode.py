"""Isolierter Testmodus für Unlisted-Short-Uploads und KI-Vergleich (AI-Brain vs. Gemini Direkt)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from src.ai.metadata_generator import (
    AIBrainVideoMetadataGenerator,
    GeminiVideoMetadataGenerator,
    VideoMetadataGenerator,
    is_ai_brain_configured,
)
from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus, VideoQueueStatus
from src.domain.models import MediaProbeResult, UploadProfile, UploadResult, VideoQueueItem
from src.domain.schemas import GeneratedVideoMetadata
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.worker.pipeline import build_auto_upload_profile

logger = logging.getLogger(__name__)


class TestAIEngine(StrEnum):
    """Auswählbare KI-Engine im isolierten Testmodus (ohne stillen Cross-Fallback)."""

    AI_BRAIN = "ai_brain"
    GEMINI_DIRECT = "gemini_direct"


@dataclass(frozen=True)
class TestAIResult:
    """Ergebnis eines einzelnen KI-Testlaufs für ein Testvideo."""

    engine: TestAIEngine
    engine_label: str
    model_used: str
    duration_seconds: float
    metadata: GeneratedVideoMetadata | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.metadata is not None and not self.error


def build_test_video_context(
    *,
    filename: str,
    mime_type: str,
    size_bytes: int,
    probe_res: MediaProbeResult | None,
    location_name: str | None = None,
) -> tuple[VideoQueueItem, UploadProfile, bool]:
    """Erzeugt ein transientes Test-Video-Objekt und ein strikt nicht-gelistetes Upload-Profil."""
    width = probe_res.display_width if probe_res else None
    height = probe_res.display_height if probe_res else None
    orientation: str | None = None
    if width and height:
        ratio_diff = abs(width - height) / max(width, height)
        if ratio_diff <= 0.05:
            orientation = "square"
        else:
            orientation = "portrait" if height > width else "landscape"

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
        orientation=orientation,
        recorded_at=probe_res.creation_time if probe_res else None,
        status=VideoQueueStatus.QUEUED,
        location_name=(location_name or "").strip() or None,
    )
    auto_profile, is_short = build_auto_upload_profile(video)
    unlisted_profile = replace(auto_profile, privacy_status=PrivacyStatus.UNLISTED)
    return video, unlisted_profile, is_short


def run_single_ai_test(
    video_path: Path,
    video: VideoQueueItem,
    profile: UploadProfile,
    *,
    engine: TestAIEngine,
    settings: AppSettings,
    gemini_model_override: str = "",
    ai_brain_generator: VideoMetadataGenerator | None = None,
    gemini_generator: VideoMetadataGenerator | None = None,
) -> TestAIResult:
    """Führt genau eine KI-Engine ohne Cross-Fallback aus, um Alt vs. Neu sauber zu vergleichen."""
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
        generator: VideoMetadataGenerator = ai_brain_generator or AIBrainVideoMetadataGenerator()
        try:
            metadata = generator.generate(video_path, video, profile)
            model_used = str(getattr(generator, "last_model_used", "") or "ai_brain (auto)")
            return TestAIResult(
                engine=engine,
                engine_label=label,
                model_used=model_used,
                duration_seconds=round(time.monotonic() - started, 2),
                metadata=metadata,
            )
        except Exception as exc:
            logger.warning("Testmodus AI-Brain fehlgeschlagen: %s", type(exc).__name__)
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
        gen: VideoMetadataGenerator = gemini_generator or GeminiVideoMetadataGenerator(eff_settings)
        metadata = gen.generate(video_path, video, profile)
        model_used = str(getattr(gen, "last_model_used", "") or eff_settings.gemini_model)
        return TestAIResult(
            engine=engine,
            engine_label=label,
            model_used=model_used,
            duration_seconds=round(time.monotonic() - started, 2),
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Testmodus Gemini Direkt fehlgeschlagen: %s", type(exc).__name__)
        return TestAIResult(
            engine=engine,
            engine_label=label,
            model_used="",
            duration_seconds=round(time.monotonic() - started, 2),
            error=f"{type(exc).__name__}: {str(exc)[:220]}",
        )


def upload_test_short_unlisted(
    video_path: Path,
    *,
    metadata: GeneratedVideoMetadata,
    profile: UploadProfile,
    is_short: bool,
    youtube_client: YouTubeUploaderClient,
) -> UploadResult:
    """Lädt das Test-Video strikt als `unlisted` hoch ohne Queue, Drive oder Zeitplan zu ändern."""
    return youtube_client.upload_video(
        video_path,
        metadata=metadata,
        privacy_status=PrivacyStatus.UNLISTED,
        category_id=profile.category_id,
        made_for_kids=profile.made_for_kids,
        is_short=is_short,
    )
