"""Tests für verschlüsselte Browser-Cookies, Multi-Account-Isolation & Cross-Account-Picking."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import pytest
from src.config.constants import WEB_SESSION_COOKIE_PURPOSE
from src.config.settings import load_app_settings, parse_resend_api_keys
from src.domain.enums import RunStatus, TriggerSource
from src.domain.exceptions import StorageError
from src.domain.models import (
    DriveVideoFile,
    GoogleAccountRecord,
    MediaProbeResult,
    PickedVideoItem,
    UploadRunRecord,
)
from src.security.crypto import encrypt_secret, generate_encryption_key
from src.security.web_session import issue_web_session_cookie, resolve_web_session_cookie
from src.storage.repository import SqlBotRepository, create_repository
from src.storage.sqlite_executor import SqliteExecutor
from src.worker.cli_worker import main as cli_main
from src.worker.pipeline import UploadPipelineService


def _seed_two_accounts(repo: SqlBotRepository) -> tuple[GoogleAccountRecord, GoogleAccountRecord]:
    acc_a = GoogleAccountRecord(
        account_id="acc_a",
        email="alpha@example.com",
        display_name="Alpha",
        youtube_channel_id="ch_a",
        youtube_channel_title="Kanal Alpha",
        encrypted_refresh_token="enc_a",
    )
    acc_b = GoogleAccountRecord(
        account_id="acc_b",
        email="beta@example.com",
        display_name="Beta",
        youtube_channel_id="ch_b",
        youtube_channel_title="Kanal Beta",
        encrypted_refresh_token="enc_b",
    )
    repo.upsert_google_account(acc_a, set_active=True)
    repo.upsert_google_account(acc_b, set_active=False)
    return acc_a, acc_b


def test_encrypted_web_session_cookie_roundtrip_switch_and_revocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "web_sess.db"))
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())
    monkeypatch.delenv("TURSO_URL", raising=False)

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        acc_a, acc_b = _seed_two_accounts(repo)
        sid, token = issue_web_session_cookie(settings, repo, acc_a.account_id)
        assert token.startswith("v1:")

        # URL-kodiertes Cookie (wie aus st.context.cookies) muss problemlos funktionieren
        resolved = resolve_web_session_cookie(quote(token), settings, repo)
        assert resolved is not None
        assert resolved[0].session_id == sid
        assert resolved[1].account_id == acc_a.account_id

        # Konto-Umschaltung aktualisiert serverseitige Session ohne Token-Änderung
        repo.update_web_session_account(sid, acc_b.account_id)
        resolved_b = resolve_web_session_cookie(token, settings, repo)
        assert resolved_b is not None
        assert resolved_b[1].account_id == acc_b.account_id

        # Manipulation wird abgewiesen
        tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        assert resolve_web_session_cookie(tampered, settings, repo) is None

        # Abgelaufenes Cookie wird abgewiesen
        expired_payload = json.dumps(
            {"sid": sid, "exp": int((datetime.now(UTC) - timedelta(seconds=10)).timestamp())}
        )
        expired_cookie = encrypt_secret(
            expired_payload,
            settings.oauth_encryption_key,
            purpose=WEB_SESSION_COOKIE_PURPOSE,
        )
        assert resolve_web_session_cookie(expired_cookie, settings, repo) is None

        # Serverseitiger Logout macht selbst gültiges Cookie sofort unbrauchbar
        repo.revoke_web_session(sid)
        assert resolve_web_session_cookie(token, settings, repo) is None
    finally:
        repo.close()


def test_multi_account_queue_runs_settings_isolation_and_legacy_backfill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "legacy_v5.db"
    legacy = SqliteExecutor(str(db_path))
    # Bestehende v0.5.0-Tabellen ohne account_id + altes Konto + Altvideo
    legacy.execute_batch(
        [
            (
                """
                CREATE TABLE google_accounts (
                    account_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    youtube_channel_id TEXT,
                    youtube_channel_title TEXT,
                    encrypted_refresh_token TEXT NOT NULL,
                    scopes_json TEXT NOT NULL DEFAULT '[]',
                    is_active INTEGER NOT NULL DEFAULT 0,
                    connected_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                (),
            ),
            (
                """
                CREATE TABLE video_queue (
                    id TEXT PRIMARY KEY,
                    drive_file_id TEXT NOT NULL UNIQUE,
                    filename TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT 'video/mp4',
                    photos_media_id TEXT,
                    content_sha256 TEXT,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    width INTEGER,
                    height INTEGER,
                    duration_seconds REAL,
                    fps REAL,
                    orientation TEXT,
                    recorded_at TEXT,
                    imported_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    matched_profile TEXT,
                    youtube_video_id TEXT,
                    youtube_url TEXT,
                    title_override TEXT,
                    description_override TEXT,
                    hashtags_override_json TEXT NOT NULL DEFAULT '[]',
                    generated_title TEXT,
                    generated_description TEXT,
                    generated_hashtags_json TEXT NOT NULL DEFAULT '[]',
                    drive_web_url TEXT,
                    thumbnail_b64 TEXT,
                    drive_trashed INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    uploaded_at TEXT,
                    updated_at TEXT NOT NULL
                )
                """,
                (),
            ),
            (
                """
                CREATE TABLE upload_runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    trigger_source TEXT NOT NULL,
                    profile_name TEXT NOT NULL DEFAULT '',
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'success',
                    scanned_count INTEGER NOT NULL DEFAULT 0,
                    eligible_count INTEGER NOT NULL DEFAULT 0,
                    uploaded_count INTEGER NOT NULL DEFAULT 0,
                    skipped_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    uploaded_video_ids_json TEXT NOT NULL DEFAULT '[]',
                    summary_message TEXT NOT NULL DEFAULT ''
                )
                """,
                (),
            ),
            (
                """
                INSERT INTO google_accounts (
                    account_id, email, display_name, youtube_channel_id,
                    youtube_channel_title, encrypted_refresh_token, scopes_json,
                    is_active, connected_at, updated_at
                ) VALUES ('acc_a', 'alpha@example.com', 'Alpha', 'ch_a', 'Kanal Alpha', 'enc_a', '[]', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
                """,
                (),
            ),
            (
                """
                INSERT INTO video_queue (
                    id, drive_file_id, filename, imported_at, status, updated_at
                ) VALUES ('vid_legacy', 'drv_legacy', 'legacy_alpha.mp4', '2026-01-02T00:00:00Z', 'queued', '2026-01-02T00:00:00Z')
                """,
                (),
            ),
            (
                """
                INSERT INTO upload_runs (
                    run_id, started_at, trigger_source, status
                ) VALUES ('run_legacy', '2026-01-02T00:00:00Z', 'cli', 'success')
                """,
                (),
            ),
        ]
    )
    legacy.close()

    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = SqlBotRepository(SqliteExecutor(str(db_path)))

    try:
        # Altes Video & alter Run gehören automatisch Konto A; Konto B startet komplett sauber
        acc_b = GoogleAccountRecord(
            account_id="acc_b",
            email="beta@example.com",
            display_name="Beta",
            youtube_channel_id="ch_b",
            youtube_channel_title="Kanal Beta",
            encrypted_refresh_token="enc_b",
        )
        repo.upsert_google_account(acc_b, set_active=False)

        assert [v.id for v in repo.list_queued_chronological(account_id="acc_a")] == ["vid_legacy"]
        assert repo.list_queued_chronological(account_id="acc_b") == []
        assert [r.run_id for r in repo.list_upload_runs(account_id="acc_a")] == ["run_legacy"]
        assert repo.list_upload_runs(account_id="acc_b") == []

        # Video in Konto B stagen und als uploaded markieren darf Konto A weder überspringen noch blocken
        b_item = repo.upsert_staged_video(
            DriveVideoFile("drv_b1", "beta.mp4", "video/mp4", 1024),
            account_id="acc_b",
            content_sha256="sha_shared",
        )
        assert [v.filename for v in repo.list_queued_chronological(account_id="acc_b")] == ["beta.mp4"]
        assert repo.mark_missing_drive_videos_skipped({"drv_b1"}, account_id="acc_b") == 0
        assert [v.id for v in repo.list_queued_chronological(account_id="acc_a")] == ["vid_legacy"]

        repo.mark_video_uploaded(
            b_item.id,
            profile_name="shorts",
            youtube_video_id="yt_b1",
            youtube_url="https://youtube.com/shorts/yt_b1",
            generated_title="Beta",
            generated_description="Desc #Shorts",
            generated_hashtags=["#Shorts"],
            drive_trashed=True,
        )
        assert repo.is_already_uploaded(content_sha256="sha_shared", account_id="acc_b") is True
        assert repo.is_already_uploaded(content_sha256="sha_shared", account_id="acc_a") is False

        # Kontospezifische Settings + strikte Isolation für folder_id & last_auto_upload_date
        repo.save_runtime_settings(
            {
                "daily_upload_time": "19:30",
                "drive_staging_folder_id": "folder_alpha",
                "last_auto_upload_date": "2026-12-01",
            },
            account_id="acc_a",
        )
        repo.save_runtime_settings(
            {"daily_upload_time": "09:15", "drive_staging_folder_id": "folder_beta"},
            account_id="acc_b",
        )
        cfg_a = repo.load_runtime_settings(base, account_id="acc_a")
        cfg_b = repo.load_runtime_settings(base, account_id="acc_b")
        assert cfg_a.daily_upload_time == "19:30"
        assert cfg_a.drive_staging_folder_id == "folder_alpha"
        assert cfg_a.last_auto_upload_date == "2026-12-01"
        assert cfg_b.daily_upload_time == "09:15"
        assert cfg_b.drive_staging_folder_id == "folder_beta"
        assert cfg_b.last_auto_upload_date == ""
    finally:
        repo.close()


def test_cross_account_picker_import_targets_selected_account_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "cross.db"))
    monkeypatch.delenv("TURSO_URL", raising=False)
    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)

    class _Picker:
        def download_video_to_path(self, item: PickedVideoItem, target_dir: Path) -> Path:
            p = target_dir / item.filename
            p.write_bytes(b"cross-video-bytes")
            return p

        def delete_session(self, session_id: str) -> None:
            return None

    class _Drive:
        def ensure_staging_folder(self) -> str:
            return "drv_folder_beta"

        def upload_video_file(self, local_path: Path, **kwargs: object) -> DriveVideoFile:
            return DriveVideoFile(
                drive_file_id="drv_cross_1",
                filename=str(kwargs["filename"]),
                mime_type="video/mp4",
                size_bytes=local_path.stat().st_size,
                width=1080,
                height=1920,
                duration_seconds=12.0,
                photos_media_id=str(kwargs.get("photos_media_id") or ""),
                original_created_at="2026-10-05T10:00:00Z",
            )

    try:
        acc_a, acc_b = _seed_two_accounts(repo)
        service = UploadPipelineService(
            settings,
            repo,
            account_id=acc_b.account_id,
            picker_account_id=acc_a.account_id,
            picker_client=_Picker(),  # type: ignore[arg-type]
            drive_client=_Drive(),  # type: ignore[arg-type]
            probe_fn=lambda p: MediaProbeResult(1080, 1920, 1080, 1920, 0, 12.0),
            thumbnail_fn=lambda p: None,
        )
        summary = service.import_picked_videos(
            "sess_cross",
            [
                PickedVideoItem(
                    "pho_cross",
                    "from_alpha.mp4",
                    "video/mp4",
                    "https://lh3.googleusercontent.com/cross",
                    "2026-10-05T10:00:00Z",
                )
            ],
        )
        assert summary.imported_count == 1
        assert repo.list_queued_chronological(account_id=acc_a.account_id) == []
        queue_b = repo.list_queued_chronological(account_id=acc_b.account_id)
        assert [v.filename for v in queue_b] == ["from_alpha.mp4"]
        assert queue_b[0].account_id == acc_b.account_id
    finally:
        repo.close()


def test_cli_worker_respects_per_account_schedule_and_check_due(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "cli_multi.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        _seed_two_accounts(repo)
        # Konto A ist heute fällig (00:00), Konto B ist deaktiviert
        repo.save_runtime_settings(
            {
                "auto_upload_enabled": "true",
                "daily_upload_time": "00:00",
                "schedule_timezone": "UTC",
                "last_auto_upload_date": "",
            },
            account_id="acc_a",
        )
        repo.save_runtime_settings(
            {
                "auto_upload_enabled": "false",
                "daily_upload_time": "00:00",
                "schedule_timezone": "UTC",
            },
            account_id="acc_b",
        )
    finally:
        repo.close()

    assert cli_main(["--check-due"]) == 0
    assert "due=true" in capsys.readouterr().out

    executed_accounts: list[str] = []

    class _FakePipeline:
        def __init__(self, cfg: object, repository: object, *, account_id: str | None = None) -> None:
            self.account_id = account_id or ""

        def run_scheduled_upload(self, **kwargs: object) -> UploadRunRecord:
            executed_accounts.append(self.account_id)
            return UploadRunRecord(
                run_id=f"run_{self.account_id}",
                started_at="2026-12-02T12:00:00+00:00",
                finished_at="2026-12-02T12:00:05+00:00",
                trigger_source=TriggerSource.GITHUB_ACTIONS,
                status=RunStatus.EMPTY,
                account_id=self.account_id,
            )

    monkeypatch.setattr("src.worker.cli_worker.UploadPipelineService", _FakePipeline)
    assert cli_main(["--respect-schedule", "--trigger-source", "github_actions"]) == 0
    assert executed_accounts == ["acc_a"]

    # Nach EMPTY wurde nur last_empty_notice_date gesetzt -> check-due bei leerer Queue false
    assert cli_main(["--check-due"]) == 0
    assert "due=false" in capsys.readouterr().out

    # Sobald später am selben Tag ein Video nachgelegt wird -> check-due sofort true und Upload läuft
    repo = create_repository(base)
    try:
        repo.upsert_staged_video(
            DriveVideoFile("drv_new", "late_clip.mp4", "video/mp4", 1024),
            account_id="acc_a",
        )
    finally:
        repo.close()

    assert cli_main(["--check-due"]) == 0
    assert "due=true" in capsys.readouterr().out

    class _FakeUploadPipeline:
        def __init__(self, cfg: object, repository: object, *, account_id: str | None = None) -> None:
            self.account_id = account_id or ""

        def run_scheduled_upload(self, **kwargs: object) -> UploadRunRecord:
            return UploadRunRecord(
                run_id=f"run_up_{self.account_id}",
                started_at="2026-12-02T14:00:00+00:00",
                finished_at="2026-12-02T14:00:10+00:00",
                trigger_source=TriggerSource.GITHUB_ACTIONS,
                status=RunStatus.SUCCESS,
                uploaded_count=1,
                uploaded_video_ids=("yt_late_1",),
                account_id=self.account_id,
            )

    monkeypatch.setattr("src.worker.cli_worker.UploadPipelineService", _FakeUploadPipeline)
    assert cli_main(["--respect-schedule", "--trigger-source", "github_actions"]) == 0
    assert cli_main(["--check-due"]) == 0
    assert "due=false" in capsys.readouterr().out


def test_per_account_encrypted_resend_key_and_automatic_account_email(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "resend_multi.db"))
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())
    monkeypatch.setenv("RESEND_API_KEY", "re_global_fallback")
    monkeypatch.delenv("TURSO_URL", raising=False)

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        acc_a, acc_b = _seed_two_accounts(repo)

        # Selbst bei leerer app_settings-Tabelle kommt email_to automatisch vom Google-Konto
        cfg_a_initial = repo.load_runtime_settings(base, account_id=acc_a.account_id)
        cfg_b_initial = repo.load_runtime_settings(base, account_id=acc_b.account_id)
        assert cfg_a_initial.email_to == "alpha@example.com"
        assert cfg_a_initial.resend_api_key == "re_global_fallback"
        assert cfg_b_initial.email_to == "beta@example.com"
        assert cfg_b_initial.resend_api_key == "re_global_fallback"
        assert repo.has_account_resend_api_key(acc_a.account_id) is False

        # Konto B speichert eigenen verschlüsselten Resend API-Key
        repo.save_account_resend_api_key(
            acc_b.account_id,
            "re_beta_specific_key",
            base.oauth_encryption_key,
        )
        assert repo.has_account_resend_api_key(acc_b.account_id) is True
        raw_stored = repo.get_setting(f"acct:{acc_b.account_id}:resend_api_key_enc")
        assert raw_stored.startswith("v1:")
        assert "re_beta_specific_key" not in raw_stored

        cfg_a_after = repo.load_runtime_settings(base, account_id=acc_a.account_id)
        cfg_b_after = repo.load_runtime_settings(base, account_id=acc_b.account_id)
        assert cfg_a_after.resend_api_key == "re_global_fallback"
        assert cfg_b_after.resend_api_key == "re_beta_specific_key"
        assert cfg_b_after.email_to == "beta@example.com"

        # Beide Konten gleichzeitig mit eigenen Keys und eigenem email_from isoliert
        repo.save_account_resend_api_key(
            acc_a.account_id,
            "re_alpha_specific_key",
            base.oauth_encryption_key,
        )
        repo.save_runtime_settings({"email_from": "Alpha <alpha@example.com>"}, account_id=acc_a.account_id)
        repo.save_runtime_settings({"email_from": "Beta <beta@example.com>"}, account_id=acc_b.account_id)
        cfg_a_both = repo.load_runtime_settings(base, account_id=acc_a.account_id)
        cfg_b_both = repo.load_runtime_settings(base, account_id=acc_b.account_id)
        assert cfg_a_both.resend_api_key == "re_alpha_specific_key"
        assert cfg_b_both.resend_api_key == "re_beta_specific_key"
        assert cfg_a_both.email_from == "Alpha <alpha@example.com>"
        assert cfg_b_both.email_from == "Beta <beta@example.com>"

        # Löschen stellt Fallback wieder her; Account-Löschung räumt Key ebenfalls auf
        repo.delete_account_resend_api_key(acc_b.account_id)
        assert repo.has_account_resend_api_key(acc_b.account_id) is False
        assert repo.has_account_resend_api_key(acc_a.account_id) is True
        assert repo.load_runtime_settings(base, account_id=acc_b.account_id).resend_api_key == "re_global_fallback"
        assert repo.load_runtime_settings(base, account_id=acc_a.account_id).resend_api_key == "re_alpha_specific_key"

        # Konto trennen & neu verbinden erhält den eigenen verschlüsselten Resend-Key
        repo.save_account_resend_api_key(
            acc_b.account_id,
            "re_temp_key",
            base.oauth_encryption_key,
        )
        repo.delete_google_account(acc_b.account_id)
        assert repo.has_account_resend_api_key(acc_b.account_id) is True
        repo.upsert_google_account(acc_b, set_active=False)
        assert repo.load_runtime_settings(base, account_id=acc_b.account_id).resend_api_key == "re_temp_key"
        assert repo.load_runtime_settings(base, account_id=acc_a.account_id).resend_api_key == "re_alpha_specific_key"

        # Explizites Löschen entfernt den Key gezielt
        repo.delete_google_account(acc_b.account_id, delete_resend_key=True)
        assert repo.has_account_resend_api_key(acc_b.account_id) is False

        # Leerer String löscht niemals einen gespeicherten Key
        with pytest.raises(StorageError):
            repo.save_account_resend_api_key(acc_a.account_id, "   ", base.oauth_encryption_key)
        assert repo.load_runtime_settings(base, account_id=acc_a.account_id).resend_api_key == "re_alpha_specific_key"
    finally:
        repo.close()


def test_resend_api_keys_env_mapping_priority_and_decryption_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert parse_resend_api_keys(
        json.dumps({"Alpha@Example.com": "re_json_a", "invalid": "re_skip", "beta@example.com": "  "})
    ) == (("alpha@example.com", "re_json_a"),)
    assert parse_resend_api_keys(
        "alpha@example.com=re_csv_a, beta@example.com=re_csv_b\nalpha@example.com=re_override_a"
    ) == (("alpha@example.com", "re_override_a"), ("beta@example.com", "re_csv_b"))
    assert parse_resend_api_keys({"Beta@Example.com": "re_dict_b"}) == (
        ("beta@example.com", "re_dict_b"),
    )

    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "resend_mapping.db"))
    enc_key_good = generate_encryption_key()
    enc_key_wrong = generate_encryption_key()
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", enc_key_good)
    monkeypatch.setenv("RESEND_API_KEY", "re_global_default")
    monkeypatch.setenv("RESEND_API_KEYS", "beta@example.com=re_secret_beta")
    monkeypatch.delenv("TURSO_URL", raising=False)

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    assert isinstance(hash(base), int)

    repo = create_repository(base)
    try:
        acc_a, acc_b = _seed_two_accounts(repo)

        # Priorität ohne DB-Key: RESEND_API_KEYS[email] > globaler RESEND_API_KEY
        assert repo.get_account_resend_key_status(acc_a.account_id, base) == "global_secret"
        assert repo.get_account_resend_key_status(acc_b.account_id, base) == "email_secret"
        assert repo.load_runtime_settings(base, account_id=acc_a.account_id).resend_api_key == "re_global_default"
        assert repo.load_runtime_settings(base, account_id=acc_b.account_id).resend_api_key == "re_secret_beta"

        # Eigener DB-Key überschreibt RESEND_API_KEYS[email]
        repo.save_account_resend_api_key(acc_b.account_id, "re_db_beta", enc_key_good)
        assert repo.get_account_resend_key_status(acc_b.account_id, base) == "own_db"
        assert repo.has_account_resend_api_key(acc_b.account_id, enc_key_good) is True
        assert repo.load_runtime_settings(base, account_id=acc_b.account_id).resend_api_key == "re_db_beta"

        # Bei falschem OAUTH_ENCRYPTION_KEY: Status own_db_unreadable + Fallback auf RESEND_API_KEYS[email]
        monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", enc_key_wrong)
        wrong_base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
        assert repo.has_account_resend_api_key(acc_b.account_id, enc_key_wrong) is False
        assert repo.get_account_resend_key_status(acc_b.account_id, wrong_base) == "own_db_unreadable"
        assert (
            repo.load_runtime_settings(wrong_base, account_id=acc_b.account_id).resend_api_key
            == "re_secret_beta"
        )
    finally:
        repo.close()
