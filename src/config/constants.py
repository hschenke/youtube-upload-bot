"""Zentrale, benannte Konstanten für youtube-upload-bot (keine Magic Values)."""

from __future__ import annotations

# --- Pfade & Defaults ---
DEFAULT_LOCAL_DB_PATH = "data/youtube_bot.db"
DEFAULT_TEST_VIDEOS_DIR = "data/test_videos"
DEFAULT_SETTINGS_YAML_PATH = "config/settings.yaml"
DEFAULT_STAGING_FOLDER_NAME = "youtube-upload-bot-staging"

# --- Google API Endpunkte & Scopes ---
GOOGLE_OAUTH_AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105
GOOGLE_OAUTH_USERINFO_URI = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_OAUTH_REVOKE_URI = "https://oauth2.googleapis.com/revoke"
YOUTUBE_CHANNELS_API_URI = "https://www.googleapis.com/youtube/v3/channels"
PHOTOS_PICKER_API_BASE = "https://photospicker.googleapis.com/v1"
YOUTUBE_WATCH_URL_TEMPLATE = "https://www.youtube.com/watch?v={video_id}"
YOUTUBE_SHORTS_URL_TEMPLATE = "https://youtube.com/shorts/{video_id}"
DRIVE_WEB_URL_TEMPLATE = "https://drive.google.com/file/d/{file_id}/view"

GOOGLE_REQUIRED_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/photospicker.mediaitems.readonly",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
GOOGLE_LEAST_PRIVILEGE_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/photospicker.mediaitems.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
GOOGLE_WEB_OAUTH_SCOPES: tuple[str, ...] = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/photospicker.mediaitems.readonly",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)

ALLOWED_GOOGLE_MEDIA_HOST_SUFFIXES: tuple[str, ...] = (
    ".googleusercontent.com",
    ".googleapis.com",
)

# --- HTTP, Streaming & Dateilimits ---
DEFAULT_HTTP_TIMEOUT_SECONDS = 30.0
MEDIA_DOWNLOAD_TIMEOUT_SECONDS = (10.0, 120.0)
DRIVE_CHUNK_SIZE_BYTES = 5 * 1024 * 1024
YOUTUBE_CHUNK_SIZE_BYTES = 5 * 1024 * 1024
STREAM_READ_CHUNK_SIZE_BYTES = 1024 * 1024
HASH_CHUNK_SIZE_BYTES = 1024 * 1024
MAX_VIDEO_FILE_SIZE_BYTES = 512 * 1024 * 1024
DEFAULT_HTTP_RETRIES = 3
RETRY_BACKOFF_BASE_SECONDS = 1.5

# --- FFprobe & Medienanalyse ---
FFPROBE_TIMEOUT_SECONDS = 30
FFMPEG_THUMBNAIL_TIMEOUT_SECONDS = 20
THUMBNAIL_MAX_WIDTH = 240
MAX_THUMBNAIL_BYTES = 256 * 1024
SQUARE_ASPECT_TOLERANCE = 0.05
DEFAULT_PICKER_MAX_ITEMS = 50
DEFAULT_SHORTS_MIN_DURATION = 3.0
DEFAULT_SHORTS_MAX_DURATION = 180.0

# --- YouTube Limits ---
YOUTUBE_MAX_TITLE_LENGTH = 100
YOUTUBE_MAX_DESCRIPTION_LENGTH = 5000
YOUTUBE_MAX_TAG_CHARS = 500
YOUTUBE_DEFAULT_CATEGORY_ID = "22"
YOUTUBE_UPLOAD_MAX_RETRIES = 3
YOUTUBE_VIDEOS_LIST_MAX_IDS = 50
YOUTUBE_VIEWS_CACHE_TTL_SECONDS = 900.0
YOUTUBE_VIEWS_ERROR_BACKOFF_SECONDS = 60.0
UI_DATA_CACHE_TTL_SECONDS = 60.0
UI_SWR_POLL_INTERVAL_SECONDS = 2
UI_WARMUP_DELAY_SECONDS = 0.4
AI_BRAIN_POLICY_CACHE_TTL_SECONDS = 300.0
AI_BRAIN_VERSION_CACHE_TTL_SECONDS = AI_BRAIN_POLICY_CACHE_TTL_SECONDS

# --- AI-Brain Framework ---
AI_BRAIN_CALLER_NAME = "YouTube-Upload-Bot"
AI_BRAIN_APP_ID = "youtube-upload-bot"
AI_BRAIN_APP_ICON = "🎬"
AI_BRAIN_VIDEO_METADATA_TASK_ID = "video_metadata"
AI_BRAIN_VIDEO_METADATA_TASK_LABEL = "Video Metadata"
AI_BRAIN_VIDEO_METADATA_PAID_MODE = "single"

# --- Gemini API (aktuelle Modelle; keine Legacy-Modelle!) ---
CANDIDATE_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-4-argon",
)
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
LLM_TIMEOUT_SECONDS = 90.0
LLM_MAX_ATTEMPTS = 3
GEMINI_FILE_POLL_INTERVAL_SECONDS = 3.0
GEMINI_FILE_MAX_WAIT_SECONDS = 120.0

# --- Datenbank & Turso ---
TURSO_HTTP_TIMEOUT_SECONDS = 25.0
TURSO_BATCH_SIZE = 20
SQLITE_BUSY_TIMEOUT_MS = 10000
DEFAULT_QUERY_LIMIT = 200
HISTORY_UPLOADED_DISPLAY_LIMIT = 10

# --- E-Mail & GitHub Actions ---
EMAIL_HTTP_TIMEOUT_SECONDS = 20.0
GITHUB_API_TIMEOUT_SECONDS = 20.0
DEFAULT_SMTP_PORT = 587

# --- Authentifizierung & OAuth ---
OAUTH_STATE_TTL_SECONDS = 3600
OAUTH_TOKEN_EXPIRY_WARNING_HOURS = 48
OAUTH_TOKEN_EXPIRY_URGENT_HOURS = 12
OAUTH_TOKEN_EXPIRY_STAGE_NONE = ""
OAUTH_TOKEN_EXPIRY_STAGE_WARNING = "48h"  # noqa: S105
OAUTH_TOKEN_EXPIRY_STAGE_URGENT = "12h"  # noqa: S105
OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED = "expired"  # noqa: S105
WEB_SESSION_COOKIE_NAME = "ytbot_session"
WEB_SESSION_TTL_SECONDS = 30 * 24 * 3600
WEB_SESSION_COOKIE_PURPOSE = b"web_session_cookie_v1"
RESEND_API_KEY_PURPOSE = b"resend_api_key_v1"

# --- Täglicher Auto-Upload Zeitplan & Anzeige ---
DEFAULT_DAILY_UPLOAD_TIME = "18:00"
DEFAULT_SCHEDULE_TIMEZONE = "Europe/Berlin"
SUPPORTED_SCHEDULE_TIMEZONES: tuple[str, ...] = (
    "Europe/Berlin",
    "Europe/Vienna",
    "Europe/Zurich",
    "UTC",
)
FULL_HOUR_UPLOAD_OPTIONS: tuple[str, ...] = tuple(f"{hour:02d}:00" for hour in range(24))
DISPLAY_DATETIME_FORMAT = "%d.%m.%Y - %H:%M"
DISPLAY_SHORT_YEAR_DATETIME_FORMAT = "%d.%m.%y - %H:%M"
GERMAN_WEEKDAYS_SHORT: tuple[str, ...] = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")

# --- Reverse Geocoding (OpenStreetMap Nominatim) ---
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
GEOCODING_TIMEOUT_SECONDS = 10.0
GEOCODING_USER_AGENT = "YouTubeUploadBot/0.8 (https://github.com/hschenke/youtube-upload-bot)"
GEOCODING_MIN_INTERVAL_SECONDS = 1.1
GEOCODING_MAX_RETRIES = 2
GEOCODING_RETRY_BACKOFF_SECONDS = 1.5
GEOCODING_CACHE_COORD_PRECISION = 3
