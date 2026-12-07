"""Repository-Schicht für Profile, Video-Queue, Duplikatschutz und Upload-Läufe."""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.config.constants import (
    DEFAULT_QUERY_LIMIT,
    DRIVE_WEB_URL_TEMPLATE,
    HISTORY_UPLOADED_DISPLAY_LIMIT,
    OAUTH_STATE_TTL_SECONDS,
    RESEND_API_KEY_PURPOSE,
    WEB_SESSION_TTL_SECONDS,
)
from src.config.settings import AppSettings
from src.domain.enums import VideoQueueStatus
from src.domain.exceptions import GoogleAuthError, InputValidationError, StorageError
from src.domain.models import (
    DriveVideoFile,
    GoogleAccountRecord,
    OAuthStateRecord,
    UploadProfile,
    UploadRunRecord,
    VideoQueueItem,
    WebSessionRecord,
)
from src.security.crypto import decrypt_secret, encrypt_secret, has_valid_encrypted_token_format
from src.security.sanitization import (
    is_reserved_test_email,
    mask_email_for_log,
    validate_email_address,
)
from src.storage.executor import SqlExecutor
from src.storage.row_mappers import (
    row_to_google_account,
    row_to_oauth_state,
    row_to_upload_profile,
    row_to_upload_run,
    row_to_video_queue_item,
    row_to_web_session,
)
from src.storage.schema import SCHEMA_STATEMENTS
from src.storage.sqlite_executor import SqliteExecutor
from src.storage.turso_executor import TursoExecutor
from src.worker.schedule import normalize_daily_time, parse_skipped_upload_dates

_ACCOUNT_SCOPED_SETTINGS = frozenset(
    {
        "auto_upload_enabled",
        "daily_upload_time",
        "schedule_timezone",
        "last_auto_upload_date",
        "last_empty_notice_date",
        "skipped_upload_dates",
        "drive_staging_folder_name",
        "drive_staging_folder_id",
        "use_ai_brain",
        "gemini_model",
        "email_to",
        "notify_on_upload",
        "notify_on_error",
        "notify_on_empty_queue",
    }
)
_STRICT_ACCOUNT_ONLY_SETTINGS = frozenset(
    {
        "drive_staging_folder_id",
        "last_auto_upload_date",
        "last_empty_notice_date",
        "skipped_upload_dates",
    }
)
_KNOWN_TEST_ACCOUNT_IDS = frozenset(
    {"acc_ui_1", "acc_ui_2", "acc_brain_ui", "acc_hist_views", "acc_a", "acc_b"}
)
_KNOWN_TEST_ACCOUNT_PREFIXES = (
    "acc_ui_",
    "acc_test_",
    "acc_demo_",
    "acc_mock_",
    "test_acc_",
)
_KNOWN_TEST_DRIVE_ID_PREFIXES = ("drv_q_", "drv_up_", "drv_hv_")
_KNOWN_TEST_RUN_ID_PREFIXES = ("run_ui_", "run_hv_")
logger = logging.getLogger(__name__)


def _is_known_test_account_id(account_id: str) -> bool:
    clean = (account_id or "").strip()
    if not clean:
        return False
    return clean in _KNOWN_TEST_ACCOUNT_IDS or clean.startswith(_KNOWN_TEST_ACCOUNT_PREFIXES)


def _escape_like_prefix(raw: str) -> str:
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _resend_key_setting_name(account_id: str) -> str:
    return f"acct:{account_id.strip()}:resend_api_key_enc"


def utc_now_iso() -> str:
    """Liefert den aktuellen UTC-Zeitstempel im ISO-8601-Format."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def infer_orientation(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    ratio_diff = abs(width - height) / max(width, height)
    if ratio_diff <= 0.05:
        return "square"
    return "portrait" if height > width else "landscape"


class SqlBotRepository:
    """Zentrales Repository für alle Persistenzoperationen (SQLite & Turso)."""

    def __init__(self, executor: SqlExecutor) -> None:
        self._executor = executor
        self._ensure_schema()

    @property
    def backend_name(self) -> str:
        return self._executor.backend_name

    @property
    def is_remote_backend(self) -> bool:
        return isinstance(self._executor, TursoExecutor)

    def _validate_remote_account_write(self, account: GoogleAccountRecord) -> None:
        if not self.is_remote_backend:
            return
        if not (account.account_id or "").strip():
            raise StorageError(
                "Leere account_id darf nicht in der Produktiv-Datenbank (Turso) gespeichert werden."
            )
        try:
            validated_email = validate_email_address(account.email)
        except InputValidationError as exc:
            raise StorageError(f"Ungültige Konto-E-Mail für Produktiv-Datenbank: {exc}") from exc
        if is_reserved_test_email(validated_email):
            raise StorageError(
                "Test-/Platzhalter-E-Mail-Adressen dürfen nicht in der Produktiv-Datenbank (Turso) gespeichert werden."
            )
        if not has_valid_encrypted_token_format(account.encrypted_refresh_token):
            raise StorageError(
                "Ungültiges oder unverschlüsseltes OAuth-Token darf nicht in der Produktiv-Datenbank (Turso) gespeichert werden."
            )

    def _validate_remote_setting_write(self, storage_key: str, value: str) -> None:
        if not self.is_remote_backend:
            return
        if (
            (storage_key == "email_to" or storage_key.endswith(":email_to"))
            and value.strip()
            and is_reserved_test_email(value)
        ):
            raise StorageError(
                "Test-/Platzhalter-E-Mail-Adressen dürfen nicht in der Produktiv-Datenbank (Turso) gespeichert werden."
            )

    def _ensure_schema(self) -> None:
        statements = [(stmt, ()) for stmt in SCHEMA_STATEMENTS]
        self._executor.execute_batch(statements)
        self._migrate_legacy_tables()

    def _migrate_legacy_tables(self) -> None:
        """Fügt neue Spalten & Indizes idempotent in bestehende SQLite/Turso-Tabellen ein."""
        q_cols = {
            str(row.get("name") or "").strip().lower()
            for row in self._executor.execute("PRAGMA table_info(video_queue)").rows
        }
        r_cols = {
            str(row.get("name") or "").strip().lower()
            for row in self._executor.execute("PRAGMA table_info(upload_runs)").rows
        }
        migrations: list[tuple[str, tuple[object, ...]]] = []
        if "drive_web_url" not in q_cols:
            migrations.append(("ALTER TABLE video_queue ADD COLUMN drive_web_url TEXT", ()))
        if "thumbnail_b64" not in q_cols:
            migrations.append(("ALTER TABLE video_queue ADD COLUMN thumbnail_b64 TEXT", ()))
        if "account_id" not in q_cols:
            migrations.append(
                ("ALTER TABLE video_queue ADD COLUMN account_id TEXT NOT NULL DEFAULT ''", ())
            )
        if "queue_order" not in q_cols:
            migrations.append(("ALTER TABLE video_queue ADD COLUMN queue_order INTEGER", ()))
        if "location_name" not in q_cols:
            migrations.append(("ALTER TABLE video_queue ADD COLUMN location_name TEXT", ()))
        if "account_id" not in r_cols:
            migrations.append(
                ("ALTER TABLE upload_runs ADD COLUMN account_id TEXT NOT NULL DEFAULT ''", ())
            )
        migrations.extend(
            [
                (
                    "CREATE INDEX IF NOT EXISTS idx_video_queue_account_status "
                    "ON video_queue(account_id, status)",
                    (),
                ),
                (
                    "CREATE INDEX IF NOT EXISTS idx_upload_runs_account_started "
                    "ON upload_runs(account_id, started_at DESC)",
                    (),
                ),
            ]
        )
        self._executor.execute_batch(migrations)
        self._backfill_legacy_account_ids()

    def _backfill_legacy_account_ids(self) -> None:
        """Ordnet bestehende Altdaten ohne `account_id` dem aktuell aktiven Konto zu."""
        active = self.get_active_google_account()
        if active is None:
            return
        self._executor.execute_batch(
            [
                (
                    "UPDATE video_queue SET account_id = ? "
                    "WHERE account_id = '' OR account_id IS NULL",
                    (active.account_id,),
                ),
                (
                    "UPDATE upload_runs SET account_id = ? "
                    "WHERE account_id = '' OR account_id IS NULL",
                    (active.account_id,),
                ),
            ]
        )

    def close(self) -> None:
        self._executor.close()

    # --- Profile ---

    def seed_default_profiles(self, profiles: Sequence[UploadProfile]) -> None:
        """Legt YAML-Standardprofile nur an, wenn sie noch nicht in der DB existieren."""
        existing = {p.name for p in self.list_profiles()}
        for profile in profiles:
            if profile.name not in existing:
                self.upsert_profile(profile)

    def list_profiles(self, enabled_only: bool = False) -> list[UploadProfile]:
        sql = "SELECT * FROM upload_profiles"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY name ASC"
        res = self._executor.execute(sql)
        return [row_to_upload_profile(row) for row in res.rows]

    def get_profile(self, name: str) -> UploadProfile | None:
        res = self._executor.execute(
            "SELECT * FROM upload_profiles WHERE name = ? LIMIT 1",
            (name.strip().lower(),),
        )
        return row_to_upload_profile(res.rows[0]) if res.rows else None

    def upsert_profile(self, profile: UploadProfile) -> None:
        now = utc_now_iso()
        self._executor.execute(
            """
            INSERT INTO upload_profiles (
                name, display_name, enabled, orientation,
                min_aspect_ratio, max_aspect_ratio,
                min_duration_seconds, max_duration_seconds,
                min_width, min_height, date_from, date_to,
                include_filename_patterns_json, exclude_filename_patterns_json,
                selection_order, max_uploads_per_run,
                privacy_status, category_id, made_for_kids, language,
                required_hashtags_json, default_tags_json,
                description_footer, ai_prompt, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                display_name = excluded.display_name,
                enabled = excluded.enabled,
                orientation = excluded.orientation,
                min_aspect_ratio = excluded.min_aspect_ratio,
                max_aspect_ratio = excluded.max_aspect_ratio,
                min_duration_seconds = excluded.min_duration_seconds,
                max_duration_seconds = excluded.max_duration_seconds,
                min_width = excluded.min_width,
                min_height = excluded.min_height,
                date_from = excluded.date_from,
                date_to = excluded.date_to,
                include_filename_patterns_json = excluded.include_filename_patterns_json,
                exclude_filename_patterns_json = excluded.exclude_filename_patterns_json,
                selection_order = excluded.selection_order,
                max_uploads_per_run = excluded.max_uploads_per_run,
                privacy_status = excluded.privacy_status,
                category_id = excluded.category_id,
                made_for_kids = excluded.made_for_kids,
                language = excluded.language,
                required_hashtags_json = excluded.required_hashtags_json,
                default_tags_json = excluded.default_tags_json,
                description_footer = excluded.description_footer,
                ai_prompt = excluded.ai_prompt,
                updated_at = excluded.updated_at
            """,
            (
                profile.name.strip().lower(),
                profile.display_name.strip(),
                1 if profile.enabled else 0,
                profile.orientation.value,
                profile.min_aspect_ratio,
                profile.max_aspect_ratio,
                profile.min_duration_seconds,
                profile.max_duration_seconds,
                profile.min_width,
                profile.min_height,
                profile.date_from,
                profile.date_to,
                json.dumps(list(profile.include_filename_patterns)),
                json.dumps(list(profile.exclude_filename_patterns)),
                profile.selection_order.value,
                int(profile.max_uploads_per_run),
                profile.privacy_status.value,
                profile.category_id,
                1 if profile.made_for_kids else 0,
                profile.language,
                json.dumps(list(profile.required_hashtags)),
                json.dumps(list(profile.default_tags)),
                profile.description_footer,
                profile.ai_prompt,
                now,
            ),
        )

    # --- Video-Queue & Duplikatschutz ---

    def is_already_uploaded(
        self,
        *,
        drive_file_id: str | None = None,
        photos_media_id: str | None = None,
        content_sha256: str | None = None,
        account_id: str | None = None,
        include_queued: bool = False,
    ) -> bool:
        """Dreifache Duplikatsprüfung über Drive-ID, Photos-ID und Content-SHA256 (pro Konto)."""
        clauses: list[str] = []
        params: list[str] = []
        if drive_file_id:
            clauses.append("drive_file_id = ?")
            params.append(drive_file_id)
        if photos_media_id:
            clauses.append("photos_media_id = ?")
            params.append(photos_media_id)
        if content_sha256:
            clauses.append("content_sha256 = ?")
            params.append(content_sha256)
        if not clauses:
            return False

        status_clause = (
            "status IN ('uploaded', 'queued', 'uploading')"
            if include_queued
            else "status = 'uploaded'"
        )
        where_expr = " OR ".join(clauses)
        if account_id:
            sql = f"SELECT id FROM video_queue WHERE {status_clause} AND account_id = ? AND ({where_expr}) LIMIT 1"  # noqa: S608
            exec_params = [account_id, *params]
        else:
            sql = f"SELECT id FROM video_queue WHERE {status_clause} AND ({where_expr}) LIMIT 1"  # noqa: S608
            exec_params = params
        res = self._executor.execute(sql, exec_params)
        return bool(res.rows)

    def get_video_by_id(self, video_id: str) -> VideoQueueItem | None:
        res = self._executor.execute(
            "SELECT * FROM video_queue WHERE id = ? LIMIT 1",
            (video_id,),
        )
        return row_to_video_queue_item(res.rows[0]) if res.rows else None

    def get_video_by_drive_id(self, drive_file_id: str) -> VideoQueueItem | None:
        res = self._executor.execute(
            "SELECT * FROM video_queue WHERE drive_file_id = ? LIMIT 1",
            (drive_file_id,),
        )
        return row_to_video_queue_item(res.rows[0]) if res.rows else None

    def upsert_staged_video(
        self,
        drive_file: DriveVideoFile,
        *,
        account_id: str = "",
        width: int | None = None,
        height: int | None = None,
        duration_seconds: float | None = None,
        fps: float | None = None,
        content_sha256: str | None = None,
        thumbnail_b64: str | None = None,
        location_name: str | None = None,
    ) -> VideoQueueItem:
        """Synchronisiert eine Drive-Staging-Datei idempotent in `video_queue`."""
        now = utc_now_iso()
        clean_account_id = (account_id or "").strip()
        clean_location = (location_name or "").strip() or None
        existing = self.get_video_by_drive_id(drive_file.drive_file_id)
        eff_width = width if width is not None else drive_file.width
        eff_height = height if height is not None else drive_file.height
        eff_duration = (
            duration_seconds if duration_seconds is not None else drive_file.duration_seconds
        )
        orientation = infer_orientation(eff_width, eff_height)
        recorded_at = drive_file.original_created_at or drive_file.created_time
        drive_web_url = (
            drive_file.web_view_link
            or DRIVE_WEB_URL_TEMPLATE.format(file_id=drive_file.drive_file_id)
        )

        if existing is None:
            new_id = f"vid_{secrets.token_hex(8)}"
            self._executor.execute(
                """
                INSERT INTO video_queue (
                    id, drive_file_id, filename, mime_type, photos_media_id, content_sha256,
                    size_bytes, width, height, duration_seconds, fps, orientation,
                    recorded_at, imported_at, status, drive_web_url, thumbnail_b64,
                    drive_trashed, updated_at, account_id, location_name
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    drive_file.drive_file_id,
                    drive_file.filename,
                    drive_file.mime_type,
                    drive_file.photos_media_id,
                    content_sha256,
                    drive_file.size_bytes,
                    eff_width,
                    eff_height,
                    eff_duration,
                    fps,
                    orientation,
                    recorded_at,
                    now,
                    VideoQueueStatus.QUEUED.value,
                    drive_web_url,
                    thumbnail_b64,
                    1 if drive_file.trashed else 0,
                    now,
                    clean_account_id,
                    clean_location,
                ),
            )
            created = self.get_video_by_id(new_id)
            if created is None:
                raise RuntimeError("Video konnte nach Insert nicht gelesen werden.")
            return created

        recorded_expr = (
            "COALESCE(?, recorded_at)"
            if drive_file.original_created_at
            else "COALESCE(recorded_at, ?)"
        )
        self._executor.execute(
            f"""
            UPDATE video_queue SET
                filename = ?,
                mime_type = ?,
                photos_media_id = COALESCE(photos_media_id, ?),
                content_sha256 = COALESCE(content_sha256, ?),
                size_bytes = CASE WHEN ? > 0 THEN ? ELSE size_bytes END,
                width = COALESCE(?, width),
                height = COALESCE(?, height),
                duration_seconds = COALESCE(?, duration_seconds),
                fps = COALESCE(?, fps),
                orientation = COALESCE(?, orientation),
                recorded_at = {recorded_expr},
                drive_web_url = COALESCE(?, drive_web_url),
                thumbnail_b64 = COALESCE(?, thumbnail_b64),
                drive_trashed = ?,
                account_id = CASE WHEN account_id = '' THEN ? ELSE account_id END,
                location_name = COALESCE(?, location_name),
                updated_at = ?
            WHERE id = ?
            """,  # noqa: S608
            (
                drive_file.filename,
                drive_file.mime_type,
                drive_file.photos_media_id,
                content_sha256,
                drive_file.size_bytes,
                drive_file.size_bytes,
                eff_width,
                eff_height,
                eff_duration,
                fps,
                orientation,
                recorded_at,
                drive_web_url,
                thumbnail_b64,
                1 if drive_file.trashed else 0,
                clean_account_id,
                clean_location,
                now,
                existing.id,
            ),
        )
        updated = self.get_video_by_id(existing.id)
        if updated is None:
            raise RuntimeError("Video konnte nach Update nicht gelesen werden.")
        return updated

    def update_probe_metadata(
        self,
        video_id: str,
        *,
        width: int,
        height: int,
        duration_seconds: float,
        fps: float | None,
        content_sha256: str,
        recorded_at: str | None = None,
        thumbnail_b64: str | None = None,
        location_name: str | None = None,
    ) -> None:
        orientation = infer_orientation(width, height)
        clean_location = (location_name or "").strip() or None
        self._executor.execute(
            """
            UPDATE video_queue SET
                width = ?,
                height = ?,
                duration_seconds = ?,
                fps = ?,
                orientation = ?,
                content_sha256 = ?,
                recorded_at = COALESCE(recorded_at, ?),
                thumbnail_b64 = COALESCE(?, thumbnail_b64),
                location_name = COALESCE(location_name, ?),
                updated_at = ?
            WHERE id = ?
            """,
            (
                width,
                height,
                duration_seconds,
                fps,
                orientation,
                content_sha256,
                recorded_at,
                thumbnail_b64,
                clean_location,
                utc_now_iso(),
                video_id,
            ),
        )

    def list_queued_chronological(
        self,
        limit: int = DEFAULT_QUERY_LIMIT,
        *,
        account_id: str | None = None,
    ) -> list[VideoQueueItem]:
        """Liefert wartende Videos sortiert nach `queue_order` und Aufnahmedatum (ältestes zuerst)."""
        if account_id is not None:
            res = self._executor.execute(
                """
                SELECT * FROM video_queue
                WHERE status = ? AND account_id = ?
                ORDER BY CASE WHEN queue_order IS NULL THEN 1 ELSE 0 END ASC,
                    queue_order ASC, COALESCE(recorded_at, imported_at) ASC, filename ASC, id ASC
                LIMIT ?
                """,
                (VideoQueueStatus.QUEUED.value, account_id, int(limit)),
            )
        else:
            res = self._executor.execute(
                """
                SELECT * FROM video_queue
                WHERE status = ?
                ORDER BY CASE WHEN queue_order IS NULL THEN 1 ELSE 0 END ASC,
                    queue_order ASC, COALESCE(recorded_at, imported_at) ASC, filename ASC, id ASC
                LIMIT ?
                """,
                (VideoQueueStatus.QUEUED.value, int(limit)),
            )
        return [row_to_video_queue_item(row) for row in res.rows]

    def move_queued_video(
        self,
        video_id: str,
        direction: str,
        *,
        account_id: str | None = None,
    ) -> bool:
        """Verschiebt ein Queue-Video um eine Position nach oben (`up`) oder unten (`down`)."""
        clean_dir = direction.strip().lower()
        if clean_dir not in {"up", "down"}:
            raise ValueError(f"Ungültige Richtung '{direction}' (erlaubt: up/down).")

        ordered = self.list_queued_chronological(limit=1000, account_id=account_id)
        idx = next((i for i, item in enumerate(ordered) if item.id == video_id), None)
        if idx is None:
            return False

        swap_idx = idx - 1 if clean_dir == "up" else idx + 1
        if swap_idx < 0 or swap_idx >= len(ordered):
            return False

        ordered[idx], ordered[swap_idx] = ordered[swap_idx], ordered[idx]
        now = utc_now_iso()
        statements = [
            (
                "UPDATE video_queue SET queue_order = ?, updated_at = ? WHERE id = ?",
                ((pos + 1) * 10, now, item.id),
            )
            for pos, item in enumerate(ordered)
        ]
        self._executor.execute_batch(statements)
        return True

    def delete_video(self, video_id: str) -> bool:
        """Löscht einen Queue-Eintrag dauerhaft aus `video_queue`."""
        res = self._executor.execute("DELETE FROM video_queue WHERE id = ?", (video_id,))
        return res.affected_rows > 0

    @staticmethod
    def _build_video_filter_clause(
        status: VideoQueueStatus | None,
        account_id: str | None,
    ) -> tuple[str, list[object]]:
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if account_id is not None:
            clauses.append("account_id = ?")
            params.append(account_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def count_videos(
        self,
        status: VideoQueueStatus | None = None,
        *,
        account_id: str | None = None,
    ) -> int:
        """Liefert die Gesamtanzahl passender Videos in `video_queue` ohne DB-Begrenzung."""
        where_sql, params = self._build_video_filter_clause(status, account_id)
        res = self._executor.execute(
            f"SELECT COUNT(*) AS cnt FROM video_queue {where_sql}",  # noqa: S608
            params,
        )
        return int(res.rows[0]["cnt"]) if res.rows else 0

    def list_videos(
        self,
        status: VideoQueueStatus | None = None,
        limit: int = DEFAULT_QUERY_LIMIT,
        *,
        account_id: str | None = None,
    ) -> list[VideoQueueItem]:
        where_sql, params = self._build_video_filter_clause(status, account_id)
        order_sql = (
            "COALESCE(uploaded_at, updated_at, imported_at) DESC, id DESC"
            if status == VideoQueueStatus.UPLOADED
            else "imported_at DESC, id DESC"
        )
        params.append(int(limit))
        res = self._executor.execute(
            f"SELECT * FROM video_queue {where_sql} ORDER BY {order_sql} LIMIT ?",  # noqa: S608
            params,
        )
        return [row_to_video_queue_item(row) for row in res.rows]

    def get_queue_snapshot(
        self,
        *,
        account_id: str,
        queued_limit: int = DEFAULT_QUERY_LIMIT,
        inactive_limit: int = 50,
    ) -> tuple[list[VideoQueueItem], list[VideoQueueItem], list[VideoQueueItem]]:
        """Lädt Queue, fehlgeschlagene und übersprungene Videos gebündelt in einem DB-Batch."""
        clean_acct = (account_id or "").strip()
        results = self._executor.execute_batch(
            [
                (
                    """
                    SELECT * FROM video_queue
                    WHERE status = ? AND account_id = ?
                    ORDER BY CASE WHEN queue_order IS NULL THEN 1 ELSE 0 END ASC,
                        queue_order ASC, COALESCE(recorded_at, imported_at) ASC, filename ASC, id ASC
                    LIMIT ?
                    """,
                    (VideoQueueStatus.QUEUED.value, clean_acct, int(queued_limit)),
                ),
                (
                    """
                    SELECT * FROM video_queue
                    WHERE status = ? AND account_id = ?
                    ORDER BY imported_at DESC, id DESC
                    LIMIT ?
                    """,
                    (VideoQueueStatus.FAILED.value, clean_acct, int(inactive_limit)),
                ),
                (
                    """
                    SELECT * FROM video_queue
                    WHERE status = ? AND account_id = ?
                    ORDER BY imported_at DESC, id DESC
                    LIMIT ?
                    """,
                    (VideoQueueStatus.SKIPPED.value, clean_acct, int(inactive_limit)),
                ),
            ]
        )
        queued = [row_to_video_queue_item(row) for row in results[0].rows]
        failed = [row_to_video_queue_item(row) for row in results[1].rows]
        skipped = [row_to_video_queue_item(row) for row in results[2].rows]
        return queued, failed, skipped

    def get_history_snapshot(
        self,
        *,
        account_id: str,
        uploaded_limit: int = HISTORY_UPLOADED_DISPLAY_LIMIT,
        runs_limit: int = 30,
    ) -> tuple[int, list[VideoQueueItem], list[UploadRunRecord]]:
        """Lädt Upload-Gesamtzahl, Historien-Videos und letzte Läufe in einem DB-Batch."""
        clean_acct = (account_id or "").strip()
        results = self._executor.execute_batch(
            [
                (
                    "SELECT COUNT(*) AS cnt FROM video_queue WHERE status = ? AND account_id = ?",
                    (VideoQueueStatus.UPLOADED.value, clean_acct),
                ),
                (
                    """
                    SELECT * FROM video_queue
                    WHERE status = ? AND account_id = ?
                    ORDER BY COALESCE(uploaded_at, updated_at, imported_at) DESC, id DESC
                    LIMIT ?
                    """,
                    (VideoQueueStatus.UPLOADED.value, clean_acct, int(uploaded_limit)),
                ),
                (
                    "SELECT * FROM upload_runs WHERE account_id = ? ORDER BY started_at DESC LIMIT ?",
                    (clean_acct, int(runs_limit)),
                ),
            ]
        )
        total_uploaded = int(results[0].rows[0]["cnt"]) if results[0].rows else 0
        uploaded_items = [row_to_video_queue_item(row) for row in results[1].rows]
        runs = [row_to_upload_run(row) for row in results[2].rows]
        return total_uploaded, uploaded_items, runs

    def get_upload_watch_state(self, *, account_id: str) -> tuple[str | None, int]:
        """Liest `last_auto_upload_date` und aktuelle Queue-Größe in einem DB-Batch."""
        clean_acct = (account_id or "").strip()
        setting_key = f"acct:{clean_acct}:last_auto_upload_date"
        results = self._executor.execute_batch(
            [
                (
                    "SELECT value FROM app_settings WHERE key = ? LIMIT 1",
                    (setting_key,),
                ),
                (
                    "SELECT COUNT(*) AS cnt FROM video_queue WHERE status = ? AND account_id = ?",
                    (VideoQueueStatus.QUEUED.value, clean_acct),
                ),
            ]
        )
        last_date = (
            str(results[0].rows[0]["value"]).strip() or None
            if results[0].rows
            else None
        )
        queued_count = int(results[1].rows[0]["cnt"]) if results[1].rows else 0
        return last_date, queued_count

    def claim_video_for_upload(self, video_id: str, profile_name: str) -> bool:
        """Setzt Status atomar auf `uploading`, falls das Video noch `queued` ist."""
        res = self._executor.execute(
            """
            UPDATE video_queue
            SET status = ?, matched_profile = ?, error_message = NULL, updated_at = ?
            WHERE id = ? AND status = ?
            """,
            (
                VideoQueueStatus.UPLOADING.value,
                profile_name,
                utc_now_iso(),
                video_id,
                VideoQueueStatus.QUEUED.value,
            ),
        )
        return res.affected_rows > 0

    def mark_video_uploaded(
        self,
        video_id: str,
        *,
        profile_name: str,
        youtube_video_id: str,
        youtube_url: str,
        generated_title: str,
        generated_description: str,
        generated_hashtags: Sequence[str],
        drive_trashed: bool,
    ) -> None:
        now = utc_now_iso()
        self._executor.execute(
            """
            UPDATE video_queue SET
                status = ?,
                matched_profile = ?,
                youtube_video_id = ?,
                youtube_url = ?,
                generated_title = ?,
                generated_description = ?,
                generated_hashtags_json = ?,
                drive_trashed = ?,
                error_message = NULL,
                uploaded_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                VideoQueueStatus.UPLOADED.value,
                profile_name,
                youtube_video_id,
                youtube_url,
                generated_title,
                generated_description,
                json.dumps(list(generated_hashtags)),
                1 if drive_trashed else 0,
                now,
                now,
                video_id,
            ),
        )

    def mark_drive_trashed(self, video_id: str, trashed: bool = True) -> None:
        self._executor.execute(
            "UPDATE video_queue SET drive_trashed = ?, updated_at = ? WHERE id = ?",
            (1 if trashed else 0, utc_now_iso(), video_id),
        )

    def update_video_status(
        self,
        video_id: str,
        status: VideoQueueStatus,
        *,
        error_message: str | None = None,
    ) -> None:
        self._executor.execute(
            "UPDATE video_queue SET status = ?, error_message = ?, updated_at = ? WHERE id = ?",
            (status.value, error_message, utc_now_iso(), video_id),
        )

    def update_manual_metadata(
        self,
        video_id: str,
        *,
        title_override: str | None,
        description_override: str | None,
        hashtags_override: Sequence[str],
    ) -> None:
        self._executor.execute(
            """
            UPDATE video_queue SET
                title_override = ?,
                description_override = ?,
                hashtags_override_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                title_override or None,
                description_override or None,
                json.dumps(list(hashtags_override)),
                utc_now_iso(),
                video_id,
            ),
        )

    def mark_missing_drive_videos_skipped(
        self,
        active_drive_ids: set[str],
        *,
        account_id: str | None = None,
    ) -> int:
        """Markiert lokal als `queued` geführte Videos, die in Drive nicht mehr existieren."""
        queued = self.list_videos(
            status=VideoQueueStatus.QUEUED,
            limit=1000,
            account_id=account_id,
        )
        skipped_count = 0
        for item in queued:
            if item.drive_file_id not in active_drive_ids:
                self.update_video_status(
                    item.id,
                    VideoQueueStatus.SKIPPED,
                    error_message="Datei im Google Drive Staging-Ordner nicht mehr vorhanden.",
                )
                skipped_count += 1
        return skipped_count

    # --- Upload-Läufe & Einstellungen ---

    def record_upload_run(self, run: UploadRunRecord) -> None:
        self._executor.execute(
            """
            INSERT INTO upload_runs (
                run_id, started_at, finished_at, trigger_source, profile_name,
                dry_run, status, scanned_count, eligible_count, uploaded_count,
                skipped_count, failed_count, uploaded_video_ids_json, summary_message,
                account_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                finished_at = excluded.finished_at,
                status = excluded.status,
                scanned_count = excluded.scanned_count,
                eligible_count = excluded.eligible_count,
                uploaded_count = excluded.uploaded_count,
                skipped_count = excluded.skipped_count,
                failed_count = excluded.failed_count,
                uploaded_video_ids_json = excluded.uploaded_video_ids_json,
                summary_message = excluded.summary_message,
                account_id = COALESCE(NULLIF(excluded.account_id, ''), upload_runs.account_id)
            """,
            (
                run.run_id,
                run.started_at,
                run.finished_at,
                run.trigger_source.value,
                run.profile_name,
                1 if run.dry_run else 0,
                run.status.value,
                run.scanned_count,
                run.eligible_count,
                run.uploaded_count,
                run.skipped_count,
                run.failed_count,
                json.dumps(list(run.uploaded_video_ids)),
                run.summary_message,
                run.account_id,
            ),
        )

    def list_upload_runs(
        self,
        limit: int = 50,
        *,
        account_id: str | None = None,
    ) -> list[UploadRunRecord]:
        if account_id is not None:
            res = self._executor.execute(
                "SELECT * FROM upload_runs WHERE account_id = ? ORDER BY started_at DESC LIMIT ?",
                (account_id, int(limit)),
            )
        else:
            res = self._executor.execute(
                "SELECT * FROM upload_runs ORDER BY started_at DESC LIMIT ?",
                (int(limit),),
            )
        return [row_to_upload_run(row) for row in res.rows]

    def get_setting(self, key: str, default: str = "") -> str:
        res = self._executor.execute(
            "SELECT value FROM app_settings WHERE key = ? LIMIT 1",
            (key,),
        )
        return str(res.rows[0]["value"]) if res.rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._validate_remote_setting_write(key, value)
        self._executor.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, utc_now_iso()),
        )

    def set_account_setting(self, account_id: str, key: str, value: str) -> None:
        """Speichert ein Laufzeit-Setting kontospezifisch (oder global bei leerer Konto-ID)."""
        clean_id = (account_id or "").strip()
        storage_key = (
            f"acct:{clean_id}:{key}"
            if clean_id and key in _ACCOUNT_SCOPED_SETTINGS
            else key
        )
        self.set_setting(storage_key, value)

    def save_account_resend_api_key(
        self,
        account_id: str,
        raw_api_key: str,
        encryption_key: str,
    ) -> None:
        """Speichert einen kontospezifischen Resend API-Key AES-256-GCM-verschlüsselt in der DB."""
        clean_id = (account_id or "").strip()
        clean_api_key = (raw_api_key or "").strip()
        if not clean_id:
            raise StorageError("Konto-ID darf zum Speichern des Resend API-Keys nicht leer sein.")
        if not clean_api_key:
            self.delete_account_resend_api_key(clean_id)
            return
        encrypted = encrypt_secret(
            clean_api_key,
            encryption_key,
            purpose=RESEND_API_KEY_PURPOSE,
        )
        self.set_setting(_resend_key_setting_name(clean_id), encrypted)

    def delete_account_resend_api_key(self, account_id: str) -> None:
        """Entfernt einen gespeicherten kontospezifischen Resend API-Key."""
        clean_id = (account_id or "").strip()
        if not clean_id:
            return
        self._executor.execute(
            "DELETE FROM app_settings WHERE key = ?",
            (_resend_key_setting_name(clean_id),),
        )

    def has_account_resend_api_key(self, account_id: str) -> bool:
        """Prüft, ob für das Konto ein eigener verschlüsselter Resend API-Key gespeichert ist."""
        clean_id = (account_id or "").strip()
        if not clean_id:
            return False
        return bool(self.get_setting(_resend_key_setting_name(clean_id)).strip())

    def load_runtime_settings(
        self,
        base: AppSettings,
        *,
        account_id: str | None = None,
    ) -> AppSettings:
        """Lädt Laufzeiteinstellungen inkl. automatischer Konto-E-Mail und eigenem Resend-Key."""
        res = self._executor.execute("SELECT key, value FROM app_settings")
        stored = {str(r["key"]): str(r["value"]) for r in res.rows} if res.rows else {}
        clean_acct = (account_id or "").strip()

        account_rec = self.get_google_account(clean_acct) if clean_acct else None
        resolved_email_to = (
            account_rec.email.strip()
            if (account_rec is not None and account_rec.email.strip())
            else ""
        )

        resolved_resend_key = base.resend_api_key
        if clean_acct and base.has_oauth_encryption_configured:
            enc_blob = stored.get(_resend_key_setting_name(clean_acct), "").strip()
            if enc_blob:
                try:
                    resolved_resend_key = decrypt_secret(
                        enc_blob,
                        base.oauth_encryption_key,
                        purpose=RESEND_API_KEY_PURPOSE,
                    )
                except GoogleAuthError:
                    logger.warning(
                        "Resend API-Key für Konto '%s' konnte nicht entschlüsselt werden.",
                        clean_acct,
                    )

        def _lookup_raw(key: str) -> str | None:
            if clean_acct and key in _ACCOUNT_SCOPED_SETTINGS:
                acct_key = f"acct:{clean_acct}:{key}"
                if acct_key in stored:
                    return stored[acct_key]
                if key in _STRICT_ACCOUNT_ONLY_SETTINGS:
                    return None
            return stored.get(key)

        def _pick_str(key: str, fallback: str) -> str:
            raw = _lookup_raw(key)
            return raw.strip() if raw is not None else fallback

        def _pick_bool(key: str, fallback: bool) -> bool:
            raw_val = _lookup_raw(key)
            if raw_val is None:
                return fallback
            raw = raw_val.strip().lower()
            if raw in {"1", "true", "yes", "on"}:
                return True
            if raw in {"0", "false", "no", "off"}:
                return False
            return fallback

        def _pick_int(key: str, fallback: int) -> int:
            raw_val = _lookup_raw(key)
            if raw_val is None:
                return fallback
            try:
                return int(raw_val.strip())
            except ValueError:
                return fallback

        model = _pick_str("gemini_model", base.gemini_model)
        if base.allowed_models and model not in base.allowed_models:
            model = base.gemini_model

        provider = _pick_str("email_provider", base.email_provider).lower()
        if provider not in {"resend", "smtp"}:
            provider = base.email_provider

        raw_allowed = _pick_str("allowed_google_emails", "")
        allowed_emails = (
            tuple(
                email.strip().lower()
                for email in raw_allowed.split(",")
                if email.strip()
            )
            if "allowed_google_emails" in stored
            else base.allowed_google_emails
        )

        return replace(
            base,
            allowed_google_emails=allowed_emails,
            use_ai_brain=_pick_bool("use_ai_brain", base.use_ai_brain),
            gemini_model=model,
            drive_staging_folder_name=_pick_str(
                "drive_staging_folder_name", base.drive_staging_folder_name
            )
            or base.drive_staging_folder_name,
            drive_staging_folder_id=_pick_str(
                "drive_staging_folder_id", base.drive_staging_folder_id
            ),
            email_provider=provider,
            resend_api_key=resolved_resend_key,
            email_to=resolved_email_to or _pick_str("email_to", base.email_to),
            email_from=_pick_str("email_from", base.email_from) or base.email_from,
            smtp_host=_pick_str("smtp_host", base.smtp_host),
            smtp_port=_pick_int("smtp_port", base.smtp_port),
            smtp_user=_pick_str("smtp_user", base.smtp_user),
            notify_on_upload=_pick_bool("notify_on_upload", base.notify_on_upload),
            notify_on_error=_pick_bool("notify_on_error", base.notify_on_error),
            notify_on_empty_queue=_pick_bool("notify_on_empty_queue", base.notify_on_empty_queue),
            streamlit_app_url=_pick_str("streamlit_app_url", base.streamlit_app_url),
            github_repo=_pick_str("github_repo", base.github_repo),
            github_branch=_pick_str("github_branch", base.github_branch) or base.github_branch,
            github_workflow_file=_pick_str("github_workflow_file", base.github_workflow_file)
            or base.github_workflow_file,
            auto_upload_enabled=_pick_bool("auto_upload_enabled", base.auto_upload_enabled),
            daily_upload_time=normalize_daily_time(
                _pick_str("daily_upload_time", base.daily_upload_time),
                base.daily_upload_time,
            ),
            schedule_timezone=_pick_str("schedule_timezone", base.schedule_timezone)
            or base.schedule_timezone,
            last_auto_upload_date=_pick_str(
                "last_auto_upload_date", base.last_auto_upload_date
            ),
            last_empty_notice_date=_pick_str(
                "last_empty_notice_date", base.last_empty_notice_date
            ),
            skipped_upload_dates=parse_skipped_upload_dates(
                _pick_str("skipped_upload_dates", "")
            ),
        )

    def _update_skipped_upload_dates(
        self,
        account_id: str,
        iso_date: str,
        *,
        add: bool,
        min_keep_date: str = "",
    ) -> tuple[str, ...]:
        clean_id = (account_id or "").strip()
        clean_date = date.fromisoformat(iso_date.strip()).isoformat()
        raw = self.get_setting(f"acct:{clean_id}:skipped_upload_dates" if clean_id else "skipped_upload_dates", "")
        current = set(parse_skipped_upload_dates(raw, min_date_iso=min_keep_date))
        if add:
            current.add(clean_date)
        else:
            current.discard(clean_date)
        updated = parse_skipped_upload_dates(sorted(current), min_date_iso=min_keep_date)
        self.set_account_setting(clean_id, "skipped_upload_dates", ",".join(updated))
        return updated

    def add_skipped_upload_date(
        self,
        account_id: str,
        iso_date: str,
        *,
        min_keep_date: str = "",
    ) -> tuple[str, ...]:
        """Markiert einen Upload-Tag (`YYYY-MM-DD`) pro Konto als übersprungen."""
        return self._update_skipped_upload_dates(
            account_id, iso_date, add=True, min_keep_date=min_keep_date
        )

    def remove_skipped_upload_date(
        self,
        account_id: str,
        iso_date: str,
        *,
        min_keep_date: str = "",
    ) -> tuple[str, ...]:
        """Hebt einen zuvor übersprungenen Upload-Tag (`YYYY-MM-DD`) pro Konto wieder auf."""
        return self._update_skipped_upload_dates(
            account_id, iso_date, add=False, min_keep_date=min_keep_date
        )

    def clear_skipped_upload_dates(self, account_id: str) -> None:
        """Entfernt alle übersprungenen Upload-Tage für das angegebene Konto."""
        self.set_account_setting((account_id or "").strip(), "skipped_upload_dates", "")

    def save_runtime_settings(
        self,
        updates: Mapping[str, str],
        *,
        account_id: str | None = None,
    ) -> None:
        """Speichert nicht-geheime Laufzeiteinstellungen gebündelt (optional kontospezifisch)."""
        if not updates:
            return
        now = utc_now_iso()
        clean_acct = (account_id or "").strip()

        def _storage_key(key: str) -> str:
            if clean_acct and key in _ACCOUNT_SCOPED_SETTINGS:
                return f"acct:{clean_acct}:{key}"
            return key

        statements: list[tuple[str, Sequence[object]]] = []
        for key, value in updates.items():
            storage_key = _storage_key(str(key))
            val_str = str(value)
            self._validate_remote_setting_write(storage_key, val_str)
            statements.append(
                (
                    """
                    INSERT INTO app_settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                    """,
                    (storage_key, val_str, now),
                )
            )
        self._executor.execute_batch(statements)

    # --- Google OAuth Konten & PKCE-States ---

    def create_oauth_state(
        self,
        *,
        state: str,
        code_verifier: str,
        redirect_uri: str,
        ttl_seconds: int = OAUTH_STATE_TTL_SECONDS,
        initiated_by_admin: bool = True,
    ) -> None:
        now_dt = datetime.now(UTC).replace(microsecond=0)
        expires_dt = now_dt + timedelta(seconds=max(60, int(ttl_seconds)))
        now_iso = now_dt.isoformat()
        self._executor.execute_batch(
            [
                ("DELETE FROM oauth_states WHERE expires_at <= ?", (now_iso,)),
                (
                    """
                    INSERT INTO oauth_states (
                        state, code_verifier, redirect_uri, initiated_by_admin, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        state,
                        code_verifier,
                        redirect_uri,
                        1 if initiated_by_admin else 0,
                        now_iso,
                        expires_dt.isoformat(),
                    ),
                ),
            ]
        )

    def consume_oauth_state(self, state: str) -> OAuthStateRecord | None:
        """Liest und löscht einen OAuth-State atomar (Einmal-Verwendung gegen Replay)."""
        clean_state = state.strip()
        if not clean_state:
            return None
        res = self._executor.execute(
            "SELECT * FROM oauth_states WHERE state = ? LIMIT 1",
            (clean_state,),
        )
        if not res.rows:
            return None
        record = row_to_oauth_state(res.rows[0])
        del_res = self._executor.execute(
            "DELETE FROM oauth_states WHERE state = ?",
            (clean_state,),
        )
        if del_res.affected_rows != 1:
            return None
        if record.expires_at <= utc_now_iso():
            return None
        return record

    def register_consumed_oauth_nonce(self, nonce: str, expires_at_iso: str) -> bool:
        """Speichert eine einmalige OAuth-Nonce atomar (liefert False bei Replay-Versuch)."""
        clean_nonce = nonce.strip()
        if not clean_nonce:
            return False
        now_iso = utc_now_iso()
        state_key = f"nonce:{clean_nonce}"
        try:
            self._executor.execute_batch(
                [
                    ("DELETE FROM oauth_states WHERE expires_at <= ?", (now_iso,)),
                    (
                        """
                        INSERT INTO oauth_states (
                            state, code_verifier, redirect_uri, initiated_by_admin, created_at, expires_at
                        ) VALUES (?, '', '', 1, ?, ?)
                        """,
                        (state_key, now_iso, expires_at_iso),
                    ),
                ]
            )
            return True
        except StorageError:
            return False

    def upsert_google_account(
        self,
        account: GoogleAccountRecord,
        *,
        set_active: bool = True,
    ) -> None:
        self._validate_remote_account_write(account)
        now = utc_now_iso()
        statements: list[tuple[str, Sequence[object]]] = []
        if set_active:
            statements.append(("UPDATE google_accounts SET is_active = 0 WHERE is_active = 1", ()))
        statements.append(
            (
                """
                INSERT INTO google_accounts (
                    account_id, email, display_name, youtube_channel_id,
                    youtube_channel_title, encrypted_refresh_token, scopes_json,
                    is_active, connected_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    email = excluded.email,
                    display_name = excluded.display_name,
                    youtube_channel_id = excluded.youtube_channel_id,
                    youtube_channel_title = excluded.youtube_channel_title,
                    encrypted_refresh_token = excluded.encrypted_refresh_token,
                    scopes_json = excluded.scopes_json,
                    is_active = excluded.is_active,
                    updated_at = excluded.updated_at
                """,
                (
                    account.account_id,
                    account.email,
                    account.display_name,
                    account.youtube_channel_id,
                    account.youtube_channel_title,
                    account.encrypted_refresh_token,
                    json.dumps(list(account.scopes)),
                    1 if (set_active or account.is_active) else 0,
                    account.connected_at or now,
                    now,
                ),
            )
        )
        self._executor.execute_batch(statements)

    def list_google_accounts(self) -> list[GoogleAccountRecord]:
        res = self._executor.execute(
            "SELECT * FROM google_accounts ORDER BY is_active DESC, updated_at DESC"
        )
        return [row_to_google_account(row) for row in res.rows]

    def get_active_google_account(self) -> GoogleAccountRecord | None:
        res = self._executor.execute(
            "SELECT * FROM google_accounts WHERE is_active = 1 ORDER BY updated_at DESC LIMIT 1"
        )
        if res.rows:
            return row_to_google_account(res.rows[0])
        fallback = self._executor.execute(
            "SELECT * FROM google_accounts ORDER BY updated_at DESC LIMIT 1"
        )
        return row_to_google_account(fallback.rows[0]) if fallback.rows else None

    def get_google_account(self, account_id: str) -> GoogleAccountRecord | None:
        res = self._executor.execute(
            "SELECT * FROM google_accounts WHERE account_id = ? LIMIT 1",
            (account_id.strip(),),
        )
        return row_to_google_account(res.rows[0]) if res.rows else None

    def set_active_google_account(self, account_id: str) -> bool:
        target = self.get_google_account(account_id)
        if target is None:
            return False
        now = utc_now_iso()
        self._executor.execute_batch(
            [
                ("UPDATE google_accounts SET is_active = 0 WHERE is_active = 1", ()),
                (
                    "UPDATE google_accounts SET is_active = 1, updated_at = ? WHERE account_id = ?",
                    (now, target.account_id),
                ),
            ]
        )
        return True

    def delete_google_account(
        self,
        account_id: str,
        *,
        purge_account_data: bool = False,
    ) -> None:
        clean_id = account_id.strip()
        if not clean_id:
            return
        existing = self.get_google_account(clean_id)
        should_purge = purge_account_data or (
            existing is not None and is_reserved_test_email(existing.email)
        )
        if should_purge:
            prefix_like = f"acct:{_escape_like_prefix(clean_id)}:%"
            self._executor.execute_batch(
                [
                    ("DELETE FROM web_sessions WHERE account_id = ?", (clean_id,)),
                    (
                        "DELETE FROM app_settings WHERE key LIKE ? ESCAPE '\\'",
                        (prefix_like,),
                    ),
                    ("DELETE FROM video_queue WHERE account_id = ?", (clean_id,)),
                    ("DELETE FROM upload_runs WHERE account_id = ?", (clean_id,)),
                    ("DELETE FROM google_accounts WHERE account_id = ?", (clean_id,)),
                ]
            )
        else:
            self.revoke_web_sessions_for_account(clean_id)
            self.delete_account_resend_api_key(clean_id)
            self._executor.execute("DELETE FROM google_accounts WHERE account_id = ?", (clean_id,))
        remaining = self.list_google_accounts()
        if remaining and not any(acc.is_active for acc in remaining):
            self.set_active_google_account(remaining[0].account_id)

    def purge_test_data(self) -> dict[str, Any]:
        """Entfernt Testkonten (*@example.com etc.) sowie verwaiste Test-Fixtures vollständig."""
        accounts = self.list_google_accounts()
        test_accounts = [acc for acc in accounts if is_reserved_test_email(acc.email)]
        test_account_ids = {
            acc.account_id.strip() for acc in test_accounts if acc.account_id.strip()
        }
        valid_account_ids = {
            acc.account_id.strip()
            for acc in accounts
            if acc.account_id.strip() and acc.account_id.strip() not in test_account_ids
        }

        orphaned_test_ids: set[str] = set()
        for table in ("video_queue", "upload_runs", "web_sessions"):
            rows = self._executor.execute(f"SELECT DISTINCT account_id FROM {table}").rows  # noqa: S608
            for row in rows:
                aid = str(row.get("account_id") or "").strip()
                if _is_known_test_account_id(aid) and aid not in valid_account_ids:
                    orphaned_test_ids.add(aid)

        settings_rows = self._executor.execute("SELECT key, value FROM app_settings").rows
        for row in settings_rows:
            key = str(row.get("key") or "")
            if key.startswith("acct:"):
                parts = key.split(":", 2)
                if len(parts) >= 2:
                    aid = parts[1].strip()
                    if _is_known_test_account_id(aid) and aid not in valid_account_ids:
                        orphaned_test_ids.add(aid)

        purge_account_ids = test_account_ids | orphaned_test_ids

        accounts_deleted = 0
        videos_deleted = 0
        runs_deleted = 0
        sessions_deleted = 0
        settings_deleted = 0

        for aid in sorted(purge_account_ids):
            prefix_like = f"acct:{_escape_like_prefix(aid)}:%"
            results = self._executor.execute_batch(
                [
                    ("DELETE FROM web_sessions WHERE account_id = ?", (aid,)),
                    (
                        "DELETE FROM app_settings WHERE key LIKE ? ESCAPE '\\'",
                        (prefix_like,),
                    ),
                    ("DELETE FROM video_queue WHERE account_id = ?", (aid,)),
                    ("DELETE FROM upload_runs WHERE account_id = ?", (aid,)),
                    ("DELETE FROM google_accounts WHERE account_id = ?", (aid,)),
                ]
            )
            sessions_deleted += results[0].affected_rows
            settings_deleted += results[1].affected_rows
            videos_deleted += results[2].affected_rows
            runs_deleted += results[3].affected_rows
            accounts_deleted += results[4].affected_rows

        for acc in test_accounts:
            if not acc.account_id.strip():
                res = self._executor.execute(
                    "DELETE FROM google_accounts WHERE account_id = '' AND email = ?",
                    (acc.email,),
                )
                accounts_deleted += res.affected_rows

        remaining_videos = self._executor.execute(
            "SELECT id, account_id, drive_file_id FROM video_queue"
        ).rows
        video_delete_stmts: list[tuple[str, Sequence[object]]] = []
        for row in remaining_videos:
            aid = str(row.get("account_id") or "").strip()
            drive_id = str(row.get("drive_file_id") or "").strip()
            vid_id = str(row.get("id") or "").strip()
            if (
                vid_id
                and aid not in valid_account_ids
                and drive_id.startswith(_KNOWN_TEST_DRIVE_ID_PREFIXES)
            ):
                video_delete_stmts.append(("DELETE FROM video_queue WHERE id = ?", (vid_id,)))
        if video_delete_stmts:
            for res_item in self._executor.execute_batch(video_delete_stmts):
                videos_deleted += res_item.affected_rows

        remaining_runs = self._executor.execute(
            "SELECT run_id, account_id FROM upload_runs"
        ).rows
        run_delete_stmts: list[tuple[str, Sequence[object]]] = []
        for row in remaining_runs:
            aid = str(row.get("account_id") or "").strip()
            run_id = str(row.get("run_id") or "").strip()
            if (
                run_id
                and aid not in valid_account_ids
                and run_id.startswith(_KNOWN_TEST_RUN_ID_PREFIXES)
            ):
                run_delete_stmts.append(("DELETE FROM upload_runs WHERE run_id = ?", (run_id,)))
        if run_delete_stmts:
            for res_item in self._executor.execute_batch(run_delete_stmts):
                runs_deleted += res_item.affected_rows

        remaining_settings = self._executor.execute("SELECT key, value FROM app_settings").rows
        setting_delete_stmts: list[tuple[str, Sequence[object]]] = []
        for row in remaining_settings:
            key = str(row.get("key") or "")
            value = str(row.get("value") or "")
            if (key == "email_to" or key.endswith(":email_to")) and is_reserved_test_email(value):
                setting_delete_stmts.append(("DELETE FROM app_settings WHERE key = ?", (key,)))
        if setting_delete_stmts:
            for res_item in self._executor.execute_batch(setting_delete_stmts):
                settings_deleted += res_item.affected_rows

        remaining = self.list_google_accounts()
        if remaining and not any(acc.is_active for acc in remaining):
            self.set_active_google_account(remaining[0].account_id)

        return {
            "accounts_deleted": accounts_deleted,
            "videos_deleted": videos_deleted,
            "runs_deleted": runs_deleted,
            "sessions_deleted": sessions_deleted,
            "settings_deleted": settings_deleted,
            "purged_account_ids": sorted(purge_account_ids),
            "purged_emails_masked": [mask_email_for_log(acc.email) for acc in test_accounts],
            "remaining_accounts_count": len(remaining),
        }

    # --- Persistente Browser-Sessions (`web_sessions`) ---

    def create_web_session(
        self,
        *,
        session_id: str,
        account_id: str,
        ttl_seconds: int = WEB_SESSION_TTL_SECONDS,
    ) -> WebSessionRecord:
        """Erstellt eine serverseitige Web-Session und bereinigt abgelaufene Einträge."""
        now_dt = datetime.now(UTC).replace(microsecond=0)
        expires_dt = now_dt + timedelta(seconds=max(60, int(ttl_seconds)))
        now_iso = now_dt.isoformat()
        expires_iso = expires_dt.isoformat()
        self._executor.execute_batch(
            [
                ("DELETE FROM web_sessions WHERE expires_at <= ?", (now_iso,)),
                (
                    """
                    INSERT INTO web_sessions (session_id, account_id, created_at, expires_at, revoked)
                    VALUES (?, ?, ?, ?, 0)
                    """,
                    (session_id, account_id, now_iso, expires_iso),
                ),
            ]
        )
        return WebSessionRecord(
            session_id=session_id,
            account_id=account_id,
            created_at=now_iso,
            expires_at=expires_iso,
            revoked=False,
        )

    def get_valid_web_session(self, session_id: str) -> WebSessionRecord | None:
        """Liefert eine aktive, nicht widerrufene und nicht abgelaufene Web-Session."""
        clean_id = (session_id or "").strip()
        if not clean_id:
            return None
        res = self._executor.execute(
            "SELECT * FROM web_sessions WHERE session_id = ? AND revoked = 0 LIMIT 1",
            (clean_id,),
        )
        if not res.rows:
            return None
        record = row_to_web_session(res.rows[0])
        if record.expires_at <= utc_now_iso():
            return None
        return record

    def update_web_session_account(self, session_id: str, account_id: str) -> None:
        """Aktualisiert das aktive Konto einer bestehenden Web-Session nach Konto-Umschaltung."""
        clean_sid = (session_id or "").strip()
        clean_aid = (account_id or "").strip()
        if not clean_sid or not clean_aid:
            return
        self._executor.execute(
            "UPDATE web_sessions SET account_id = ? WHERE session_id = ? AND revoked = 0",
            (clean_aid, clean_sid),
        )

    def revoke_web_session(self, session_id: str) -> None:
        """Widerruft eine Browser-Session beim expliziten Abmelden serverseitig."""
        clean_sid = (session_id or "").strip()
        if not clean_sid:
            return
        self._executor.execute(
            "UPDATE web_sessions SET revoked = 1 WHERE session_id = ?",
            (clean_sid,),
        )

    def revoke_web_sessions_for_account(self, account_id: str) -> None:
        """Widerruft alle Browser-Sessions eines getrennten Google-Kontos."""
        clean_aid = (account_id or "").strip()
        if not clean_aid:
            return
        self._executor.execute(
            "UPDATE web_sessions SET revoked = 1 WHERE account_id = ?",
            (clean_aid,),
        )


def create_repository(settings: AppSettings) -> SqlBotRepository:
    """Erstellt ein Repository mit Turso (wenn konfiguriert) oder lokalem SQLite."""
    executor: SqlExecutor
    if settings.has_turso_configured:
        executor = TursoExecutor(settings.turso_url, settings.turso_key)
    else:
        executor = SqliteExecutor(settings.local_db_path)

    repo = SqlBotRepository(executor)
    if settings.default_profiles:
        repo.seed_default_profiles(settings.default_profiles)
    return repo
