"""End-to-End Pipeline-Orchestrierung: Picker Ingest, Drive Sync, Probe, AI, YouTube & Trash."""

from __future__ import annotations

import logging
import secrets
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.ai.metadata_generator import (
    AIBrainVideoMetadataGenerator,
    FallbackVideoMetadataGenerator,
    TemplateVideoMetadataGenerator,
    VideoMetadataGenerator,
    compose_final_metadata,
    is_ai_brain_configured,
)
from src.config.constants import DEFAULT_SHORTS_MAX_DURATION
from src.config.settings import AppSettings
from src.domain.enums import (
    PrivacyStatus,
    RunStatus,
    TriggerSource,
    VideoOrientation,
    VideoQueueStatus,
)
from src.domain.exceptions import BotError
from src.domain.models import (
    MediaProbeResult,
    PickedVideoItem,
    UploadProfile,
    UploadResult,
    UploadRunRecord,
    VideoQueueItem,
)
from src.domain.schemas import GeneratedVideoMetadata
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.media.filter_engine import evaluate_video_for_profile, select_candidates
from src.media.probe import (
    compute_file_sha256,
    extract_video_thumbnail_b64,
    probe_video_file,
    resolve_probe_location_name,
)
from src.notifications.email_channel import EmailNotificationChannel
from src.security.google_oauth import GoogleOAuthCredentialProvider
from src.storage.repository import SqlBotRepository, utc_now_iso

logger = logging.getLogger(__name__)

_AUTO_SHORTS_PROMPT = (
    "Analyze the uploaded vertical video (audio and visuals) and create a punchy, "
    "scroll-stopping YouTube Shorts title (no generic openers like 'Enjoying the...' or 'Nice view of...'), "
    "a natural short description (1-2 vivid sentences), 3 to 5 relevant discoverable hashtags "
    "(no generic spam tags like #viral, #fyp, or #trending), "
    "and 5 to 8 specific lowercase search tags (including 2-3 word search phrases combining "
    "location, activity, and scene, e.g., 'galveston ferry', 'texas coast') in English. "
    "Capture the core action, mood, and setting without clickbait or false claims. If a concrete "
    "place name (city, island, beach, park, or landmark) is given in context or clearly "
    "recognizable from visuals/landmarks/signs/audio, weave it naturally into BOTH the title "
    "and description; never invent an unidentifiable location."
)

_AUTO_STANDARD_PROMPT = (
    "Analyze the uploaded video (audio and visuals) and write a vivid, descriptive "
    "YouTube title (avoid generic openers like 'Enjoying the...' or 'Nice view of...'), "
    "an informative 2-3 sentence description, 3 to 5 relevant discoverable hashtags "
    "(no generic spam tags like #viral, #fyp, or #trending), "
    "and 5 to 8 specific lowercase search tags (including 2-3 word search phrases combining "
    "location, activity, and scene) in English without clickbait or false claims. "
    "If a concrete place name (city, island, beach, park, or landmark) is given in context or "
    "clearly recognizable from visuals/landmarks/signs/audio, weave it naturally into BOTH the "
    "title and description; never invent an unidentifiable location."
)


def is_video_short(video: VideoQueueItem) -> bool:
    """Klassifiziert Hochkant-Videos bis 180s automatisch als YouTube Short."""
    if video.width and video.height:
        is_portrait = video.height > video.width
    else:
        is_portrait = video.orientation == "portrait"
    within_limit = (
        video.duration_seconds is None
        or video.duration_seconds <= DEFAULT_SHORTS_MAX_DURATION
    )
    return bool(is_portrait and within_limit)


def build_auto_upload_profile(video: VideoQueueItem) -> tuple[UploadProfile, bool]:
    """Erzeugt das automatische Standard-Profil: Shorts für Hochkant <=180s, sonst uneingeschränkt."""
    is_short = is_video_short(video)
    if is_short:
        return (
            UploadProfile(
                name="shorts",
                display_name="YouTube Shorts",
                enabled=True,
                orientation=VideoOrientation.PORTRAIT,
                min_aspect_ratio=None,
                max_aspect_ratio=None,
                min_duration_seconds=None,
                max_duration_seconds=DEFAULT_SHORTS_MAX_DURATION,
                min_width=None,
                min_height=None,
                privacy_status=PrivacyStatus.PUBLIC,
                category_id="22",
                made_for_kids=False,
                language="en",
                required_hashtags=("#Shorts",),
                default_tags=("shorts", "shortvideo"),
                description_footer="",
                ai_prompt=_AUTO_SHORTS_PROMPT,
            ),
            True,
        )

    return (
        UploadProfile(
            name="standard",
            display_name="YouTube Video",
            enabled=True,
            orientation=VideoOrientation.ANY,
            min_aspect_ratio=None,
            max_aspect_ratio=None,
            min_duration_seconds=None,
            max_duration_seconds=None,
            min_width=None,
            min_height=None,
            privacy_status=PrivacyStatus.PUBLIC,
            category_id="22",
            made_for_kids=False,
            language="en",
            required_hashtags=(),
            default_tags=("video",),
            description_footer="",
            ai_prompt=_AUTO_STANDARD_PROMPT,
        ),
        False,
    )


@dataclass(frozen=True)
class ImportSummary:
    """Ergebnis eines Google-Photos-Picker-Imports in den Drive-Staging-Ordner."""

    picked_videos: int
    imported_count: int
    skipped_duplicates: int
    failed_count: int
    imported_filenames: tuple[str, ...] = ()
    imported_video_ids: tuple[str, ...] = ()


@dataclass
class _RunCounters:
    scanned: int = 0
    eligible: int = 0
    uploaded: int = 0
    skipped: int = 0
    failed: int = 0
    uploaded_video_ids: list[str] | None = None
    errors: list[str] | None = None
    preview_notes: list[str] | None = None

    def __post_init__(self) -> None:
        if self.uploaded_video_ids is None:
            self.uploaded_video_ids = []
        if self.errors is None:
            self.errors = []
        if self.preview_notes is None:
            self.preview_notes = []


class UploadPipelineService:
    """Koordiniert Ingest, Drive-Sync, Chronologie-Queue, KI-Metadaten, Upload und Cleanup."""

    def __init__(
        self,
        settings: AppSettings,
        repository: SqlBotRepository,
        *,
        account_id: str | None = None,
        picker_account_id: str | None = None,
        picker_client: GooglePhotosPickerClient | None = None,
        drive_client: GoogleDriveStagingClient | None = None,
        youtube_client: YouTubeUploaderClient | None = None,
        metadata_generator: VideoMetadataGenerator | None = None,
        notifier: EmailNotificationChannel | None = None,
        probe_fn: Callable[[Path], MediaProbeResult] = probe_video_file,
        thumbnail_fn: Callable[[Path], str | None] = extract_video_thumbnail_b64,
    ) -> None:
        self._settings = settings
        self._repo = repository
        if account_id is not None:
            resolved_account_id = account_id.strip()
        else:
            active_acc = repository.get_active_google_account()
            resolved_account_id = active_acc.account_id if active_acc is not None else ""
        self._account_id = resolved_account_id
        self._picker_account_id = (
            picker_account_id.strip() if picker_account_id is not None else self._account_id
        )

        target_creds = GoogleOAuthCredentialProvider(
            settings,
            repository=repository,
            account_id=self._account_id or None,
        )
        picker_creds = (
            target_creds
            if self._picker_account_id == self._account_id
            else GoogleOAuthCredentialProvider(
                settings,
                repository=repository,
                account_id=self._picker_account_id or None,
            )
        )
        self._picker = picker_client or GooglePhotosPickerClient(picker_creds)
        self._drive = drive_client or GoogleDriveStagingClient(
            target_creds,
            folder_id=settings.drive_staging_folder_id,
            folder_name=settings.drive_staging_folder_name,
        )
        self._youtube = youtube_client or YouTubeUploaderClient(target_creds)
        self._metadata_gen = metadata_generator or self._build_metadata_generator(settings)
        self._fallback_gen = TemplateVideoMetadataGenerator()
        self._notifier = notifier or EmailNotificationChannel(settings)
        self._probe_fn = probe_fn
        self._thumbnail_fn = thumbnail_fn

    @staticmethod
    def _build_metadata_generator(settings: AppSettings) -> VideoMetadataGenerator:
        _ = settings
        chain: list[tuple[str, VideoMetadataGenerator]] = []
        if is_ai_brain_configured():
            chain.append(("AI-Brain", AIBrainVideoMetadataGenerator()))
        chain.append(("Template", TemplateVideoMetadataGenerator()))
        return FallbackVideoMetadataGenerator(chain)

    def import_from_picker_session(self, session_id: str) -> ImportSummary:
        """Streamt gewählte Picker-Videos per Temp-Datei nach Drive und persistiert Metadaten."""
        items = self._picker.list_video_items(session_id)
        return self.import_picked_videos(session_id, items)

    def import_picked_videos(
        self,
        session_id: str,
        items: Sequence[PickedVideoItem],
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> ImportSummary:
        """Importiert eine bereits abgerufene Liste von Picker-Videos nach Drive Staging."""
        total = len(items)
        if not items:
            self._picker.delete_session(session_id)
            return ImportSummary(0, 0, 0, 0, ())

        folder_id = self._drive.ensure_staging_folder()
        imported = 0
        skipped = 0
        failed = 0
        imported_names: list[str] = []
        imported_ids: list[str] = []

        for idx, item in enumerate(items, start=1):
            if progress_callback is not None:
                progress_callback(idx, total, item.filename)
            if self._repo.is_already_uploaded(
                photos_media_id=item.media_id,
                account_id=self._account_id,
                include_queued=True,
            ):
                skipped += 1
                continue
            try:
                with tempfile.TemporaryDirectory(prefix="ytbot_ingest_") as tmp_dir:
                    local_path = self._picker.download_video_to_path(item, Path(tmp_dir))
                    sha256_hex = compute_file_sha256(local_path)
                    if self._repo.is_already_uploaded(
                        content_sha256=sha256_hex,
                        account_id=self._account_id,
                        include_queued=True,
                    ):
                        skipped += 1
                        continue
                    probe_res = self._try_probe(local_path)
                    thumb_b64 = self._try_extract_thumbnail(local_path)
                    location_name = resolve_probe_location_name(probe_res)
                    drive_file = self._drive.upload_video_file(
                        local_path,
                        filename=item.filename,
                        mime_type=item.mime_type,
                        folder_id=folder_id,
                        photos_media_id=item.media_id,
                        original_created_at=item.create_time
                        or (probe_res.creation_time if probe_res else None),
                    )
                    if not thumb_b64:
                        thumb_b64 = self._try_download_drive_thumbnail(drive_file.thumbnail_link)
                    staged = self._repo.upsert_staged_video(
                        drive_file,
                        account_id=self._account_id,
                        width=probe_res.display_width if probe_res else item.width,
                        height=probe_res.display_height if probe_res else item.height,
                        duration_seconds=probe_res.duration_seconds if probe_res else None,
                        fps=probe_res.fps if probe_res else item.fps,
                        content_sha256=sha256_hex,
                        thumbnail_b64=thumb_b64,
                        location_name=location_name,
                    )
                    imported += 1
                    imported_names.append(item.filename)
                    imported_ids.append(staged.id)
            except Exception as exc:
                failed += 1
                logger.exception("Import von Picker-Video '%s' fehlgeschlagen: %s", item.filename, exc)

        self._picker.delete_session(session_id)
        return ImportSummary(
            total,
            imported,
            skipped,
            failed,
            tuple(imported_names),
            tuple(imported_ids),
        )

    def delete_queued_video(self, video_id: str) -> bool:
        """Verschiebt die Staging-Kopie in Drive in den Papierkorb und löscht den DB-Eintrag."""
        video = self._repo.get_video_by_id(video_id)
        if video is None:
            return False
        if self._account_id and video.account_id and video.account_id != self._account_id:
            return False
        if video.drive_file_id and not video.drive_trashed:
            self._trash_drive_copy_safely(video.drive_file_id)
        return self._repo.delete_video(video.id)

    def clear_queued_videos(self) -> int:
        """Entfernt alle wartenden Queue-Videos des Kontos inkl. Drive-Staging-Kopien."""
        queued = self._repo.list_queued_chronological(
            limit=1000,
            account_id=self._account_id or None,
        )
        deleted_count = 0
        for video in queued:
            if video.drive_file_id and not video.drive_trashed:
                self._trash_drive_copy_safely(video.drive_file_id)
            if self._repo.delete_video(video.id):
                deleted_count += 1
        return deleted_count

    def sync_drive_queue(self) -> tuple[int, int]:
        """Synchronisiert alle Videos aus dem Drive-Staging-Ordner in die Queue-Tabelle."""
        staged_files = self._drive.list_staged_videos()
        active_ids: set[str] = set()
        for drive_file in staged_files:
            active_ids.add(drive_file.drive_file_id)
            existing = self._repo.get_video_by_drive_id(drive_file.drive_file_id)
            thumb_b64 = None
            if (existing is None or not existing.thumbnail_b64) and drive_file.thumbnail_link:
                thumb_b64 = self._try_download_drive_thumbnail(drive_file.thumbnail_link)
            self._repo.upsert_staged_video(
                drive_file,
                account_id=self._account_id,
                thumbnail_b64=thumb_b64,
            )
        missing_skipped = self._repo.mark_missing_drive_videos_skipped(
            active_ids,
            account_id=self._account_id,
        )
        return len(staged_files), missing_skipped

    def run_scheduled_upload(
        self,
        *,
        profile_name: str = "",
        dry_run: bool = False,
        privacy_override: PrivacyStatus | None = None,
        max_uploads_override: int | None = None,
        video_id: str = "",
        trigger_source: TriggerSource = TriggerSource.CLI,
    ) -> UploadRunRecord:
        """Führt Sync, chronologische Auswahl, KI-Metadaten, Upload und Cleanup aus."""
        run_id = f"run_{secrets.token_hex(6)}"
        started_at = utc_now_iso()
        counters = _RunCounters()
        clean_profile = profile_name.strip().lower()

        try:
            scanned, _ = self.sync_drive_queue()
            counters.scanned = scanned
            if clean_profile:
                profiles = self._resolve_target_profiles(clean_profile)
                all_queued = self._repo.list_queued_chronological(
                    limit=1000,
                    account_id=self._account_id,
                )
                for profile in profiles:
                    self._process_profile(
                        profile=profile,
                        queued_videos=all_queued,
                        dry_run=dry_run,
                        privacy_override=privacy_override,
                        max_uploads_override=max_uploads_override,
                        target_video_id=video_id.strip(),
                        counters=counters,
                    )
                    all_queued = self._repo.list_queued_chronological(
                        limit=1000,
                        account_id=self._account_id,
                    )
            else:
                self._process_chronological_queue(
                    dry_run=dry_run,
                    privacy_override=privacy_override,
                    max_uploads_override=max_uploads_override,
                    target_video_id=video_id.strip(),
                    counters=counters,
                )
        except Exception as exc:
            logger.exception("Kritischer Pipeline-Fehler in Run '%s': %s", run_id, exc)
            counters.failed += 1
            if counters.errors is not None:
                counters.errors.append(str(exc))

        run_status = self._determine_run_status(counters)
        summary = self._build_run_summary(counters, dry_run=dry_run)
        profile_label = clean_profile or "auto"
        run_record = UploadRunRecord(
            run_id=run_id,
            started_at=started_at,
            finished_at=utc_now_iso(),
            trigger_source=trigger_source,
            profile_name=profile_label,
            dry_run=dry_run,
            status=run_status,
            scanned_count=counters.scanned,
            eligible_count=counters.eligible,
            uploaded_count=counters.uploaded,
            skipped_count=counters.skipped,
            failed_count=counters.failed,
            uploaded_video_ids=tuple(counters.uploaded_video_ids or ()),
            summary_message=summary,
            account_id=self._account_id,
        )
        self._repo.record_upload_run(run_record)
        self._send_run_notifications(run_record, counters.errors or [], profile_name=profile_label)
        return run_record

    def _process_chronological_queue(
        self,
        *,
        dry_run: bool,
        privacy_override: PrivacyStatus | None,
        max_uploads_override: int | None,
        target_video_id: str,
        counters: _RunCounters,
    ) -> None:
        candidates = self._repo.list_queued_chronological(
            limit=1000,
            account_id=self._account_id,
        )
        if target_video_id:
            candidates = [c for c in candidates if c.id == target_video_id]

        counters.eligible += len(candidates)
        upload_limit = (
            max_uploads_override if max_uploads_override and max_uploads_override > 0 else 1
        )
        uploaded_count = 0
        for candidate in candidates:
            if uploaded_count >= upload_limit:
                break
            outcome = self._process_single_candidate(
                candidate=candidate,
                explicit_profile=None,
                dry_run=dry_run,
                privacy_override=privacy_override,
                counters=counters,
            )
            if outcome == "uploaded":
                uploaded_count += 1

    def _resolve_target_profiles(self, profile_name: str) -> list[UploadProfile]:
        clean = profile_name.strip().lower()
        if clean:
            profile = self._repo.get_profile(clean)
            if profile is None:
                raise BotError(f"Upload-Profil '{clean}' nicht gefunden.")
            return [profile]
        profiles = self._repo.list_profiles(enabled_only=True)
        if not profiles:
            raise BotError("Keine aktiven Upload-Profile konfiguriert.")
        return profiles

    def _process_profile(
        self,
        *,
        profile: UploadProfile,
        queued_videos: list[VideoQueueItem],
        dry_run: bool,
        privacy_override: PrivacyStatus | None,
        max_uploads_override: int | None,
        target_video_id: str,
        counters: _RunCounters,
    ) -> None:
        candidates = select_candidates(queued_videos, profile)
        if target_video_id:
            candidates = [c for c in candidates if c.id == target_video_id]

        counters.eligible += len(candidates)
        upload_limit = (
            max_uploads_override
            if max_uploads_override and max_uploads_override > 0
            else max(1, profile.max_uploads_per_run)
        )
        uploaded_for_profile = 0

        for candidate in candidates:
            if uploaded_for_profile >= upload_limit:
                break
            outcome = self._process_single_candidate(
                candidate=candidate,
                explicit_profile=profile,
                dry_run=dry_run,
                privacy_override=privacy_override,
                counters=counters,
            )
            if outcome == "uploaded":
                uploaded_for_profile += 1

    def _process_single_candidate(
        self,
        *,
        candidate: VideoQueueItem,
        explicit_profile: UploadProfile | None,
        dry_run: bool,
        privacy_override: PrivacyStatus | None,
        counters: _RunCounters,
    ) -> str:
        with tempfile.TemporaryDirectory(prefix="ytbot_run_") as tmp_dir:
            try:
                local_path = self._drive.download_video_to_path(
                    candidate.drive_file_id,
                    candidate.filename,
                    Path(tmp_dir),
                )
                sha256_hex = compute_file_sha256(local_path)
                probe_res = self._probe_fn(local_path)
                thumb_b64 = (
                    None if candidate.thumbnail_b64 else self._try_extract_thumbnail(local_path)
                )
                resolved_location = (
                    candidate.location_name
                    if candidate.location_name
                    else resolve_probe_location_name(probe_res)
                )
                self._repo.update_probe_metadata(
                    candidate.id,
                    width=probe_res.display_width,
                    height=probe_res.display_height,
                    duration_seconds=probe_res.duration_seconds,
                    fps=probe_res.fps,
                    content_sha256=sha256_hex,
                    recorded_at=probe_res.creation_time,
                    thumbnail_b64=thumb_b64,
                    location_name=resolved_location,
                )
                refreshed = self._repo.get_video_by_id(candidate.id) or candidate

                if explicit_profile is not None:
                    evaluation = evaluate_video_for_profile(refreshed, explicit_profile)
                    if not evaluation.matched:
                        logger.info(
                            "Video '%s' nach exaktem ffprobe für '%s' ausgeschlossen: %s",
                            refreshed.filename,
                            explicit_profile.name,
                            "; ".join(evaluation.reasons),
                        )
                        counters.skipped += 1
                        return "skipped"
                    effective_profile = explicit_profile
                    is_short = explicit_profile.orientation == VideoOrientation.PORTRAIT
                else:
                    effective_profile, is_short = build_auto_upload_profile(refreshed)

                if self._repo.is_already_uploaded(
                    drive_file_id=refreshed.drive_file_id,
                    photos_media_id=refreshed.photos_media_id,
                    content_sha256=sha256_hex,
                    account_id=self._account_id,
                ):
                    self._repo.update_video_status(
                        refreshed.id,
                        VideoQueueStatus.SKIPPED,
                        error_message="Duplikat: identischer Video-Hash bereits hochgeladen.",
                    )
                    counters.skipped += 1
                    return "skipped"

                metadata = self._generate_metadata(local_path, refreshed, effective_profile)
                if dry_run:
                    kind_label = "Short" if is_short else "Video"
                    logger.info(
                        "[DRY-RUN] Würde '%s' (%s) als '%s' hochladen.",
                        refreshed.filename,
                        kind_label,
                        metadata.title,
                    )
                    counters.uploaded += 1
                    if counters.uploaded_video_ids is not None:
                        counters.uploaded_video_ids.append(f"dry:{refreshed.id}")
                    if counters.preview_notes is not None:
                        counters.preview_notes.append(
                            f"{refreshed.filename} ({kind_label}) -> Titel: '{metadata.title}'"
                        )
                    return "uploaded"

                if not self._repo.claim_video_for_upload(refreshed.id, effective_profile.name):
                    counters.skipped += 1
                    return "skipped"

                privacy = privacy_override or effective_profile.privacy_status
                upload_res = self._youtube.upload_video(
                    local_path,
                    metadata=metadata,
                    privacy_status=privacy,
                    category_id=effective_profile.category_id,
                    made_for_kids=effective_profile.made_for_kids,
                    is_short=is_short,
                )
                drive_trashed = self._trash_drive_copy_safely(refreshed.drive_file_id)
                self._repo.mark_video_uploaded(
                    refreshed.id,
                    profile_name=effective_profile.name,
                    youtube_video_id=upload_res.video_id,
                    youtube_url=upload_res.youtube_url,
                    generated_title=upload_res.title,
                    generated_description=upload_res.description,
                    generated_hashtags=metadata.hashtags,
                    drive_trashed=drive_trashed,
                )
                counters.uploaded += 1
                if counters.uploaded_video_ids is not None:
                    counters.uploaded_video_ids.append(upload_res.video_id)
                self._notify_single_upload(
                    upload_res,
                    profile_name=effective_profile.name,
                    thumbnail_b64=refreshed.thumbnail_b64,
                )
                return "uploaded"
            except Exception as exc:
                counters.failed += 1
                if counters.errors is not None:
                    counters.errors.append(f"{candidate.filename}: {exc}")
                self._repo.update_video_status(
                    candidate.id,
                    VideoQueueStatus.FAILED,
                    error_message=str(exc)[:400],
                )
                logger.exception("Verarbeitung von '%s' fehlgeschlagen: %s", candidate.filename, exc)
                return "failed"

    def _generate_metadata(
        self,
        local_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        if video.title_override and video.description_override:
            manual = GeneratedVideoMetadata(
                title=video.title_override,
                description=video.description_override,
                hashtags=list(video.hashtags_override),
                tags=list(profile.default_tags),
            )
            return compose_final_metadata(manual, profile, video)
        try:
            return self._metadata_gen.generate(local_path, video, profile)
        except Exception as exc:
            logger.warning(
                "KI-Metadaten fehlgeschlagen für '%s' – nutze Template-Fallback: %s",
                video.filename,
                exc,
            )
            return self._fallback_gen.generate(local_path, video, profile)

    def _trash_drive_copy_safely(self, drive_file_id: str) -> bool:
        try:
            self._drive.trash_file(drive_file_id)
            return True
        except Exception as exc:
            logger.warning(
                "YouTube-Upload war erfolgreich, Drive-Papierkorb für '%s' fehlgeschlagen: %s",
                drive_file_id,
                exc,
            )
            return False

    def _try_probe(self, video_path: Path) -> MediaProbeResult | None:
        try:
            return self._probe_fn(video_path)
        except Exception as exc:
            logger.warning("ffprobe beim Ingest übersprungen (%s): %s", video_path.name, exc)
            return None

    def _try_extract_thumbnail(self, video_path: Path) -> str | None:
        try:
            return self._thumbnail_fn(video_path)
        except Exception as exc:
            logger.debug("Thumbnail-Extraktion übersprungen (%s): %s", video_path.name, exc)
            return None

    def _try_download_drive_thumbnail(self, thumbnail_link: str | None) -> str | None:
        if not thumbnail_link:
            return None
        downloader = getattr(self._drive, "download_thumbnail_b64", None)
        if not callable(downloader):
            return None
        return downloader(thumbnail_link)

    def _resolve_channel_label(self) -> str:
        if not self._account_id:
            return ""
        acc = self._repo.get_google_account(self._account_id)
        if acc is None:
            return ""
        channel = (acc.youtube_channel_title or "").strip()
        return f"{channel} ({acc.email})" if channel else acc.email

    def _notify_single_upload(
        self,
        result: UploadResult,
        *,
        profile_name: str,
        thumbnail_b64: str | None = None,
    ) -> None:
        remaining = len(
            self._repo.list_videos(
                status=VideoQueueStatus.QUEUED,
                limit=1000,
                account_id=self._account_id,
            )
        )
        self._notifier.send_upload_success(
            result,
            profile_name=profile_name,
            remaining_in_queue=remaining,
            channel_label=self._resolve_channel_label(),
            thumbnail_b64=thumbnail_b64,
        )

    def _send_run_notifications(
        self,
        run_record: UploadRunRecord,
        errors: list[str],
        *,
        profile_name: str,
    ) -> None:
        if run_record.dry_run:
            return
        channel_label = self._resolve_channel_label()
        if run_record.status == RunStatus.EMPTY:
            self._notifier.send_empty_queue_notice(
                profile_name,
                channel_label=channel_label,
            )
        elif run_record.failed_count > 0 and errors:
            self._notifier.send_error_notice(
                run_record,
                "\n".join(errors),
                channel_label=channel_label,
            )

    @staticmethod
    def _determine_run_status(counters: _RunCounters) -> RunStatus:
        if counters.failed > 0 and counters.uploaded > 0:
            return RunStatus.PARTIAL
        if counters.failed > 0 and counters.uploaded == 0:
            return RunStatus.FAILED
        if counters.eligible == 0 and counters.uploaded == 0:
            return RunStatus.EMPTY
        return RunStatus.SUCCESS

    @staticmethod
    def _build_run_summary(counters: _RunCounters, *, dry_run: bool) -> str:
        prefix = "[DRY-RUN] " if dry_run else ""
        base = (
            f"{prefix}Gescannt: {counters.scanned}, Passend: {counters.eligible}, "
            f"Hochgeladen: {counters.uploaded}, Übersprungen: {counters.skipped}, "
            f"Fehler: {counters.failed}."
        )
        if counters.preview_notes:
            return f"{base} ({' | '.join(counters.preview_notes)})"
        return base
