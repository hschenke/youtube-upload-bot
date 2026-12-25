"""Tests für SQLite/Turso-Persistenz, Profile-Seeding und Dreifach-Duplikatschutz."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from src.config.settings import load_app_settings
from src.domain.enums import RunStatus, TriggerSource, VideoQueueStatus
from src.domain.models import DriveVideoFile, UploadRunRecord
from src.storage.repository import SqlBotRepository, create_repository
from src.storage.sqlite_executor import SqliteExecutor
from src.storage.turso_executor import TursoExecutor, normalize_turso_pipeline_url


def test_sqlite_repository_crud_and_triple_duplicate_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "test_bot.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        profiles = repo.list_profiles()
        assert {p.name for p in profiles} >= {"shorts", "landscape"}

        drive_file = DriveVideoFile(
            drive_file_id="drv_1",
            filename="clip_1.mp4",
            mime_type="video/mp4",
            size_bytes=123456,
            width=1080,
            height=1920,
            duration_seconds=18.5,
            photos_media_id="pho_1",
            original_created_at="2026-10-01T12:00:00Z",
            web_view_link="https://drive.google.com/file/d/drv_1/view",
        )
        sample_thumb = base64.b64encode(b"\xff\xd8fake-jpeg").decode("ascii")
        queued = repo.upsert_staged_video(
            drive_file, content_sha256="sha_abc", thumbnail_b64=sample_thumb
        )
        assert queued.orientation == "portrait"
        assert queued.drive_web_url == "https://drive.google.com/file/d/drv_1/view"
        assert queued.thumbnail_b64 == sample_thumb
        assert not repo.is_already_uploaded(drive_file_id="drv_1")

        assert repo.claim_video_for_upload(queued.id, "shorts")
        assert not repo.claim_video_for_upload(queued.id, "shorts")

        repo.mark_video_uploaded(
            queued.id,
            profile_name="shorts",
            youtube_video_id="yt_999",
            youtube_url="https://youtube.com/shorts/yt_999",
            generated_title="Awesome Clip",
            generated_description="Desc #Shorts",
            generated_hashtags=["#Shorts"],
            drive_trashed=True,
        )

        assert repo.is_already_uploaded(drive_file_id="drv_1")
        assert repo.is_already_uploaded(photos_media_id="pho_1")
        assert repo.is_already_uploaded(content_sha256="sha_abc")

        uploaded = repo.list_videos(status=VideoQueueStatus.UPLOADED)
        assert len(uploaded) == 1
        assert uploaded[0].drive_trashed is True

        run = UploadRunRecord(
            run_id="run_1",
            started_at="2026-11-26T16:25:00+00:00",
            finished_at="2026-11-26T16:26:00+00:00",
            trigger_source=TriggerSource.GITHUB_ACTIONS,
            profile_name="shorts",
            status=RunStatus.SUCCESS,
            scanned_count=1,
            eligible_count=1,
            uploaded_count=1,
            uploaded_video_ids=("yt_999",),
            summary_message="OK",
        )
        repo.record_upload_run(run)
        runs = repo.list_upload_runs()
        assert len(runs) == 1
        assert runs[0].uploaded_video_ids == ("yt_999",)
    finally:
        repo.close()


def test_turso_executor_http_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    assert normalize_turso_pipeline_url("libsql://my-db.turso.io") == "https://my-db.turso.io/v2/pipeline"

    class FakeResp:
        status_code = 200

        @staticmethod
        def json() -> dict:
            return {
                "results": [
                    {
                        "type": "ok",
                        "response": {
                            "type": "execute",
                            "result": {
                                "cols": [{"name": "cnt"}],
                                "rows": [[{"type": "integer", "value": "3"}]],
                                "affected_row_count": 0,
                            },
                        },
                    }
                ]
            }

    executor = TursoExecutor("libsql://my-db.turso.io", "secret-token")
    monkeypatch.setattr(executor._session, "post", lambda *args, **kwargs: FakeResp())
    res = executor.execute("SELECT COUNT(*) AS cnt FROM video_queue")
    assert res.rows == [{"cnt": 3}]
    executor.close()


def test_chronological_queue_ordering_and_legacy_column_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "legacy_bot.db"
    # Simuliert eine bestehende v0.4.0 DB ohne `drive_web_url` und `thumbnail_b64`
    legacy_exec = SqliteExecutor(str(db_path))
    legacy_exec.execute(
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
            drive_trashed INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            uploaded_at TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    legacy_exec.close()

    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    repo = SqlBotRepository(SqliteExecutor(str(db_path)))
    try:
        cols_res = repo._executor.execute("PRAGMA table_info(video_queue)")
        col_names = {str(r["name"]) for r in cols_res.rows}
        assert {"drive_web_url", "thumbnail_b64", "queue_order", "location_name"} <= col_names

        # Neueres Video zuerst importieren, älteres danach -> Queue muss ältestes zuerst liefern
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_newer",
                filename="newer.mp4",
                mime_type="video/mp4",
                size_bytes=2000,
                original_created_at="2026-09-10T10:00:00Z",
            ),
            location_name="Hamburg, Germany",
        )
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_older",
                filename="older.mp4",
                mime_type="video/mp4",
                size_bytes=2000,
                original_created_at="2026-05-01T08:30:00Z",
            )
        )

        ordered = repo.list_queued_chronological()
        assert [v.filename for v in ordered] == ["older.mp4", "newer.mp4"]
        assert ordered[0].drive_web_url == "https://drive.google.com/file/d/drv_older/view"
        assert ordered[1].location_name == "Hamburg, Germany"

        # Verschieben (`down` / `up`) persistiert in queue_order
        assert repo.move_queued_video(ordered[0].id, "down") is True
        reordered = repo.list_queued_chronological()
        assert [v.filename for v in reordered] == ["newer.mp4", "older.mp4"]
        assert repo.move_queued_video(reordered[0].id, "up") is False

        assert repo.delete_video(reordered[0].id) is True
        assert [v.filename for v in repo.list_queued_chronological()] == ["older.mp4"]
    finally:
        repo.close()


def test_reorder_queued_videos_batch_and_account_isolation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "reorder_bot.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        a1 = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_r_1",
                filename="one.mp4",
                mime_type="video/mp4",
                size_bytes=100,
                original_created_at="2026-01-01T10:00:00Z",
            ),
            account_id="acc_r1",
        )
        a2 = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_r_2",
                filename="two.mp4",
                mime_type="video/mp4",
                size_bytes=100,
                original_created_at="2026-01-02T10:00:00Z",
            ),
            account_id="acc_r1",
        )
        a3 = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_r_3",
                filename="three.mp4",
                mime_type="video/mp4",
                size_bytes=100,
                original_created_at="2026-01-03T10:00:00Z",
            ),
            account_id="acc_r1",
        )
        other = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_r_other",
                filename="other.mp4",
                mime_type="video/mp4",
                size_bytes=100,
                original_created_at="2026-01-01T09:00:00Z",
            ),
            account_id="acc_r2",
        )

        # Unchanged order returns False
        assert repo.reorder_queued_videos([a1.id, a2.id, a3.id], account_id="acc_r1") is False

        # Unknown IDs and other account IDs are ignored; missing IDs stay appended in order
        assert (
            repo.reorder_queued_videos(
                [a3.id, other.id, "missing_id", a1.id],
                account_id="acc_r1",
            )
            is True
        )
        assert [v.id for v in repo.list_queued_chronological(account_id="acc_r1")] == [
            a3.id,
            a1.id,
            a2.id,
        ]
        # Other account remains untouched
        assert [v.id for v in repo.list_queued_chronological(account_id="acc_r2")] == [other.id]
    finally:
        repo.close()


def test_uploaded_history_sorted_by_upload_date_newest_first_and_total_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "history_order.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        # 12 Videos anlegen, Upload-Zeitstempel bewusst gegenläufig zum Import setzen
        for i in range(1, 13):
            item = repo.upsert_staged_video(
                DriveVideoFile(
                    drive_file_id=f"drv_h_{i}",
                    filename=f"hist_{i:02d}.mp4",
                    mime_type="video/mp4",
                    size_bytes=1024,
                ),
                account_id="acc_hist",
            )
            repo.mark_video_uploaded(
                item.id,
                profile_name="shorts",
                youtube_video_id=f"yt_{i}",
                youtube_url=f"https://youtube.com/shorts/yt_{i}",
                generated_title=f"Title {i}",
                generated_description="Desc #Shorts",
                generated_hashtags=["#Shorts"],
                drive_trashed=True,
            )
            # Video 12 hat das früheste Upload-Datum, Video 1 das späteste Upload-Datum
            upload_iso = f"2026-12-{13 - i:02d}T15:00:00+00:00"
            repo._executor.execute(
                "UPDATE video_queue SET imported_at = ?, uploaded_at = ? WHERE id = ?",
                (f"2026-11-{i:02d}T10:00:00+00:00", upload_iso, item.id),
            )

        assert (
            repo.count_videos(status=VideoQueueStatus.UPLOADED, account_id="acc_hist")
            == 12
        )
        top_10 = repo.list_videos(
            status=VideoQueueStatus.UPLOADED,
            limit=10,
            account_id="acc_hist",
        )
        assert len(top_10) == 10
        assert [v.filename for v in top_10] == [f"hist_{i:02d}.mp4" for i in range(1, 11)]
    finally:
        repo.close()


def test_per_account_skipped_upload_dates_persistence_and_pruning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "skipped_days.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        repo.add_skipped_upload_date("acct_a", "2026-12-01")
        updated = repo.add_skipped_upload_date("acct_a", "2026-12-05", min_keep_date="2026-12-03")
        assert updated == ("2026-12-05",)

        # Isoliert je Konto: acct_b bleibt leer
        loaded_a = repo.load_runtime_settings(base, account_id="acct_a")
        loaded_b = repo.load_runtime_settings(base, account_id="acct_b")
        assert loaded_a.skipped_upload_dates == ("2026-12-05",)
        assert loaded_b.skipped_upload_dates == ()

        removed = repo.remove_skipped_upload_date("acct_a", "2026-12-05")
        assert removed == ()
        assert repo.load_runtime_settings(base, account_id="acct_a").skipped_upload_dates == ()

        repo.add_skipped_upload_date("acct_a", "2026-12-06")
        repo.add_skipped_upload_date("acct_a", "2026-12-07")
        repo.add_skipped_upload_date("acct_b", "2026-12-08")
        repo.clear_skipped_upload_dates("acct_a")
        assert repo.load_runtime_settings(base, account_id="acct_a").skipped_upload_dates == ()
        assert repo.load_runtime_settings(base, account_id="acct_b").skipped_upload_dates == (
            "2026-12-08",
        )
    finally:
        repo.close()


def test_is_already_uploaded_include_queued_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "dup_queue.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_dup_q1",
                filename="dup_test.mov",
                mime_type="video/quicktime",
                size_bytes=4096,
            ),
            account_id="acct_a",
            content_sha256="sha_dup_123",
        )
        assert (
            repo.is_already_uploaded(
                content_sha256="sha_dup_123",
                account_id="acct_a",
                include_queued=False,
            )
            is False
        )
        assert (
            repo.is_already_uploaded(
                content_sha256="sha_dup_123",
                account_id="acct_a",
                include_queued=True,
            )
            is True
        )
        assert (
            repo.is_already_uploaded(
                content_sha256="sha_dup_123",
                account_id="acct_b",
                include_queued=True,
            )
            is False
        )
    finally:
        repo.close()


def test_batched_snapshots_and_upload_watch_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "snapshots.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.delenv("TURSO_KEY", raising=False)

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    try:
        q_item = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_snap_q",
                filename="queued.mp4",
                mime_type="video/mp4",
                size_bytes=1000,
            ),
            account_id="acc_snap",
        )
        f_item = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_snap_f",
                filename="failed.mp4",
                mime_type="video/mp4",
                size_bytes=1000,
            ),
            account_id="acc_snap",
        )
        repo.update_video_status(f_item.id, VideoQueueStatus.FAILED, error_message="err")

        s_item = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_snap_s",
                filename="skipped.mp4",
                mime_type="video/mp4",
                size_bytes=1000,
            ),
            account_id="acc_snap",
        )
        repo.update_video_status(s_item.id, VideoQueueStatus.SKIPPED, error_message="skip")

        u_item = repo.upsert_staged_video(
            DriveVideoFile(
                drive_file_id="drv_snap_u",
                filename="uploaded.mp4",
                mime_type="video/mp4",
                size_bytes=1000,
            ),
            account_id="acc_snap",
        )
        repo.mark_video_uploaded(
            u_item.id,
            profile_name="shorts",
            youtube_video_id="yt_snap_1",
            youtube_url="https://youtube.com/shorts/yt_snap_1",
            generated_title="Snap Upload",
            generated_description="Desc #Shorts",
            generated_hashtags=["#Shorts"],
            drive_trashed=True,
        )
        repo.record_upload_run(
            UploadRunRecord(
                run_id="run_snap_1",
                started_at="2026-12-07T10:00:00+00:00",
                finished_at="2026-12-07T10:00:05+00:00",
                trigger_source=TriggerSource.STREAMLIT,
                profile_name="auto",
                status=RunStatus.SUCCESS,
                scanned_count=1,
                eligible_count=1,
                uploaded_count=1,
                summary_message="Done",
                account_id="acc_snap",
            )
        )
        repo.set_account_setting("acc_snap", "last_auto_upload_date", "2026-12-07")

        queued, failed, skipped = repo.get_queue_snapshot(account_id="acc_snap")
        assert [v.id for v in queued] == [q_item.id]
        assert [v.id for v in failed] == [f_item.id]
        assert [v.id for v in skipped] == [s_item.id]

        total_up, uploaded_items, runs = repo.get_history_snapshot(account_id="acc_snap")
        assert total_up == 1
        assert [v.id for v in uploaded_items] == [u_item.id]
        assert [r.run_id for r in runs] == ["run_snap_1"]

        last_date, queued_cnt = repo.get_upload_watch_state(account_id="acc_snap")
        assert last_date == "2026-12-07"
        assert queued_cnt == 1
    finally:
        repo.close()
