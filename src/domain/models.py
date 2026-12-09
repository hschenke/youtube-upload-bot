"""Unveränderliche Domänen-Dataclasses für den gesamten Bot-Lebenszyklus."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.enums import (
    PrivacyStatus,
    RunStatus,
    SelectionOrder,
    TriggerSource,
    VideoOrientation,
    VideoQueueStatus,
)


@dataclass(frozen=True)
class UploadProfile:
    """Regelwerk für Video-Filterung, Zeitschema, YouTube-Defaults und KI-Prompts."""

    name: str
    display_name: str
    enabled: bool = True
    orientation: VideoOrientation = VideoOrientation.PORTRAIT
    min_aspect_ratio: float | None = 0.45
    max_aspect_ratio: float | None = 0.85
    min_duration_seconds: float | None = 3.0
    max_duration_seconds: float | None = 180.0
    min_width: int | None = 360
    min_height: int | None = 640
    date_from: str | None = None
    date_to: str | None = None
    include_filename_patterns: tuple[str, ...] = ()
    exclude_filename_patterns: tuple[str, ...] = ()
    selection_order: SelectionOrder = SelectionOrder.OLDEST_FIRST
    max_uploads_per_run: int = 1
    privacy_status: PrivacyStatus = PrivacyStatus.PUBLIC
    category_id: str = "22"
    made_for_kids: bool = False
    language: str = "en"
    required_hashtags: tuple[str, ...] = ("#Shorts",)
    default_tags: tuple[str, ...] = ("shorts",)
    description_footer: str = ""
    ai_prompt: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class MediaProbeResult:
    """Ergebnis der exakten Video-Inspektion inklusive effektiver Anzeige-Rotation."""

    raw_width: int
    raw_height: int
    display_width: int
    display_height: int
    rotation_degrees: int
    duration_seconds: float
    fps: float | None = None
    video_codec: str = ""
    has_audio: bool = True
    creation_time: str | None = None
    file_size_bytes: int = 0
    location_lat: float | None = None
    location_lon: float | None = None
    location_name: str | None = None

    @property
    def aspect_ratio(self) -> float:
        if self.display_height <= 0:
            return 0.0
        return round(self.display_width / self.display_height, 4)


@dataclass(frozen=True)
class PickerSessionInfo:
    """Status einer Google Photos Picker API Session."""

    session_id: str
    picker_uri: str
    media_items_set: bool
    expire_time: str | None = None
    poll_interval_seconds: float = 3.0

    @property
    def autoclose_picker_uri(self) -> str:
        """Hängt `/autoclose` an `picker_uri` an, damit Google das Tab nach 'Fertig' schließt."""
        clean = self.picker_uri.strip().rstrip("/")
        if not clean:
            return ""
        return clean if clean.endswith("/autoclose") else f"{clean}/autoclose"


@dataclass(frozen=True)
class PickedVideoItem:
    """Vom Nutzer im Google Photos Picker ausgewähltes Video."""

    media_id: str
    filename: str
    mime_type: str
    base_url: str
    create_time: str | None = None
    fps: float | None = None
    width: int | None = None
    height: int | None = None
    processing_status: str = "READY"


@dataclass(frozen=True)
class PickerSelectionResult:
    """Ergebnis einer Picker-Auswahl inkl. herausgefilterter Nicht-Video-Dateien."""

    videos: tuple[PickedVideoItem, ...]
    ignored_non_video_count: int = 0
    total_picked_count: int = 0


@dataclass(frozen=True)
class DriveVideoFile:
    """Video-Datei im Google Drive Staging-Ordner."""

    drive_file_id: str
    filename: str
    mime_type: str
    size_bytes: int
    created_time: str | None = None
    modified_time: str | None = None
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    photos_media_id: str | None = None
    original_created_at: str | None = None
    trashed: bool = False
    web_view_link: str | None = None
    thumbnail_link: str | None = None


@dataclass(frozen=True)
class VideoQueueItem:
    """Persistierter Queue-Eintrag eines gestagten Videos in SQLite/Turso."""

    id: str
    drive_file_id: str
    filename: str
    mime_type: str = "video/mp4"
    photos_media_id: str | None = None
    content_sha256: str | None = None
    size_bytes: int = 0
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    fps: float | None = None
    orientation: str | None = None
    recorded_at: str | None = None
    imported_at: str = ""
    status: VideoQueueStatus = VideoQueueStatus.QUEUED
    matched_profile: str | None = None
    youtube_video_id: str | None = None
    youtube_url: str | None = None
    title_override: str | None = None
    description_override: str | None = None
    hashtags_override: tuple[str, ...] = ()
    generated_title: str | None = None
    generated_description: str | None = None
    generated_hashtags: tuple[str, ...] = ()
    drive_web_url: str | None = None
    thumbnail_b64: str | None = None
    drive_trashed: bool = False
    error_message: str | None = None
    uploaded_at: str | None = None
    updated_at: str = ""
    account_id: str = ""
    queue_order: int | None = None
    location_name: str | None = None


@dataclass(frozen=True)
class FilterEvaluation:
    """Ergebnis der Profilprüfung eines Videos inklusive verständlicher Ausschlussgründe."""

    matched: bool
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class UploadResult:
    """Ergebnis eines erfolgreichen YouTube Data API v3 Uploads."""

    video_id: str
    youtube_url: str
    title: str
    description: str
    tags: tuple[str, ...]
    privacy_status: PrivacyStatus


@dataclass(frozen=True)
class UploadRunRecord:
    """Protokolleintrag eines Bot-Durchlaufs."""

    run_id: str
    started_at: str
    finished_at: str | None = None
    trigger_source: TriggerSource = TriggerSource.CLI
    profile_name: str = ""
    dry_run: bool = False
    status: RunStatus = RunStatus.SUCCESS
    scanned_count: int = 0
    eligible_count: int = 0
    uploaded_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    uploaded_video_ids: tuple[str, ...] = field(default_factory=tuple)
    summary_message: str = ""
    account_id: str = ""


@dataclass(frozen=True)
class GoogleAccountRecord:
    """Verbundenes Google-Konto inkl. verschlüsseltem Refresh Token."""

    account_id: str
    email: str
    display_name: str = ""
    youtube_channel_id: str | None = None
    youtube_channel_title: str | None = None
    encrypted_refresh_token: str = ""
    scopes: tuple[str, ...] = ()
    is_active: bool = False
    connected_at: str = ""
    updated_at: str = ""
    refresh_token_expires_at: str | None = None
    token_expiry_notified_stage: str = ""
    token_expiry_notified_at: str | None = None


@dataclass(frozen=True)
class OAuthStateRecord:
    """Kurzlebiger PKCE- & CSRF-State für den Web-OAuth-Callback."""

    state: str
    code_verifier: str
    redirect_uri: str
    initiated_by_admin: bool = True
    created_at: str = ""
    expires_at: str = ""


@dataclass(frozen=True)
class WebSessionRecord:
    """Persistierte Browser-Session für verschlüsselte Auto-Anmeldung."""

    session_id: str
    account_id: str
    created_at: str = ""
    expires_at: str = ""
    revoked: bool = False

