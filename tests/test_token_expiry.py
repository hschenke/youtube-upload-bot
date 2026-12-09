"""Tests für Token-Ablauf-Tracking, Migration, OAuth-Callback und Worker-Erinnerungen."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from src.config.constants import (
    OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED,
    OAUTH_TOKEN_EXPIRY_STAGE_NONE,
    OAUTH_TOKEN_EXPIRY_STAGE_URGENT,
    OAUTH_TOKEN_EXPIRY_STAGE_WARNING,
)
from src.config.settings import load_app_settings
from src.domain.models import GoogleAccountRecord
from src.security.crypto import generate_encryption_key
from src.security.google_oauth import GoogleWebOAuthFlow
from src.security.token_expiry import (
    evaluate_token_expiry,
    format_expiry_timestamp_local,
    format_remaining_duration_de,
    parse_refresh_token_expires_at,
    should_send_expiry_reminder,
)
from src.storage.repository import create_repository
from src.worker import cli_worker


def test_parse_and_evaluate_token_expiry_stages() -> None:
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    expires_iso = parse_refresh_token_expires_at({"refresh_token_expires_in": 604799}, now_utc=now)
    assert expires_iso == "2026-12-16T11:59:59+00:00"
    assert parse_refresh_token_expires_at({}) is None
    assert parse_refresh_token_expires_at({"refresh_token_expires_in": True}) is None
    assert parse_refresh_token_expires_at({"refresh_token_expires_in": -10}) is None
    assert parse_refresh_token_expires_at({"refresh_token_expires_in": "invalid"}) is None

    no_expiry_acc = GoogleAccountRecord(account_id="a0", email="a0@example.com")
    no_status = evaluate_token_expiry(no_expiry_acc, now_utc=now)
    assert no_status.stage == OAUTH_TOKEN_EXPIRY_STAGE_NONE
    assert not should_send_expiry_reminder(no_expiry_acc, no_status)

    acc_ok = GoogleAccountRecord(
        account_id="a1",
        email="a1@example.com",
        refresh_token_expires_at=(now + timedelta(hours=72)).isoformat(),
    )
    status_ok = evaluate_token_expiry(acc_ok, now_utc=now)
    assert status_ok.stage == OAUTH_TOKEN_EXPIRY_STAGE_NONE
    assert not status_ok.is_expiring_soon
    assert not should_send_expiry_reminder(acc_ok, status_ok)

    acc_48h = GoogleAccountRecord(
        account_id="a2",
        email="a2@example.com",
        refresh_token_expires_at=(now + timedelta(hours=36)).isoformat(),
    )
    status_48h = evaluate_token_expiry(acc_48h, now_utc=now)
    assert status_48h.stage == OAUTH_TOKEN_EXPIRY_STAGE_WARNING
    assert status_48h.is_expiring_soon
    assert not status_48h.is_urgent
    assert should_send_expiry_reminder(acc_48h, status_48h)

    acc_48h_notified = GoogleAccountRecord(
        account_id="a2",
        email="a2@example.com",
        refresh_token_expires_at=acc_48h.refresh_token_expires_at,
        token_expiry_notified_stage=OAUTH_TOKEN_EXPIRY_STAGE_WARNING,
    )
    assert not should_send_expiry_reminder(acc_48h_notified, status_48h)

    acc_12h = GoogleAccountRecord(
        account_id="a3",
        email="a3@example.com",
        refresh_token_expires_at=(now + timedelta(hours=6)).isoformat(),
        token_expiry_notified_stage=OAUTH_TOKEN_EXPIRY_STAGE_WARNING,
    )
    status_12h = evaluate_token_expiry(acc_12h, now_utc=now)
    assert status_12h.stage == OAUTH_TOKEN_EXPIRY_STAGE_URGENT
    assert status_12h.is_expiring_soon
    assert status_12h.is_urgent
    assert should_send_expiry_reminder(acc_12h, status_12h)

    acc_expired = GoogleAccountRecord(
        account_id="a4",
        email="a4@example.com",
        refresh_token_expires_at=(now - timedelta(minutes=5)).isoformat(),
        token_expiry_notified_stage=OAUTH_TOKEN_EXPIRY_STAGE_URGENT,
    )
    status_exp = evaluate_token_expiry(acc_expired, now_utc=now)
    assert status_exp.stage == OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED
    assert status_exp.is_expired
    assert should_send_expiry_reminder(acc_expired, status_exp)


def test_token_expiry_german_formatters() -> None:
    assert format_remaining_duration_de(0) == "abgelaufen"
    assert format_remaining_duration_de(1800) == "weniger als 1 Std."
    assert format_remaining_duration_de(5 * 3600) == "ca. 5 Std."
    assert format_remaining_duration_de(24 * 3600) == "ca. 1 Tag"
    assert format_remaining_duration_de(36 * 3600) == "ca. 1 Tag 12 Std."
    assert format_remaining_duration_de(48 * 3600) == "ca. 2 Tage"

    dt = datetime(2026, 12, 9, 15, 30, tzinfo=UTC)
    assert format_expiry_timestamp_local(dt, "Europe/Berlin") == "Mi, 09.12.2026 - 16:30"


def test_legacy_google_accounts_migration_and_notification_stage_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "legacy_accounts.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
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
            """
        )
        conn.execute(
            """
            INSERT INTO google_accounts (
                account_id, email, display_name, encrypted_refresh_token,
                is_active, connected_at, updated_at
            ) VALUES ('acc_old', 'old@example.com', 'Old', 'enc', 1, '2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00')
            """
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        migrated = repo.get_google_account("acc_old")
        assert migrated is not None
        assert migrated.refresh_token_expires_at is None
        assert migrated.token_expiry_notified_stage == ""

        expires_at = "2026-12-16T12:00:00+00:00"
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id="acc_old",
                email="old@example.com",
                display_name="Old",
                encrypted_refresh_token="enc2",
                refresh_token_expires_at=expires_at,
                token_expiry_notified_stage="",
                token_expiry_notified_at=None,
            ),
            set_active=True,
        )
        repo.mark_token_expiry_notified(
            "acc_old",
            OAUTH_TOKEN_EXPIRY_STAGE_WARNING,
            notified_at="2026-12-14T13:00:00+00:00",
        )
        updated = repo.get_google_account("acc_old")
        assert updated is not None
        assert updated.refresh_token_expires_at == expires_at
        assert updated.token_expiry_notified_stage == OAUTH_TOKEN_EXPIRY_STAGE_WARNING
        assert updated.token_expiry_notified_at == "2026-12-14T13:00:00+00:00"
    finally:
        repo.close()


def test_oauth_callback_captures_refresh_token_expires_in_and_resets_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "oauth_expiry.db"))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)

    class FakeOAuthSession(requests.Session):
        def post(self, url: str, **kwargs: object) -> object:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "access_token": "acc_tok",
                    "refresh_token": "1//new_refresh",
                    "refresh_token_expires_in": 604799,
                    "scope": "openid email https://www.googleapis.com/auth/youtube.upload",
                },
            )

        def get(self, url: str, **kwargs: object) -> object:
            if "userinfo" in url:
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "id": "uid_exp",
                        "email": "exp@example.com",
                        "name": "Exp User",
                    },
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"items": [{"id": "ch_exp", "snippet": {"title": "Testkanal"}}]},
            )

    flow = GoogleWebOAuthFlow(settings, session=FakeOAuthSession())
    try:
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id="uid_exp",
                email="exp@example.com",
                encrypted_refresh_token="old_enc",
                refresh_token_expires_at="2026-12-01T00:00:00+00:00",
                token_expiry_notified_stage=OAUTH_TOKEN_EXPIRY_STAGE_EXPIRED,
                token_expiry_notified_at="2026-12-01T01:00:00+00:00",
            )
        )
        auth_url = flow.build_stateless_authorization_url(redirect_uri="https://bot.example.com")
        state = parse_qs(urlparse(auth_url).query)["state"][0]
        saved, _ = flow.handle_callback(code="code-ok", state=state, repository=repo)
        assert saved.refresh_token_expires_at is not None
        assert saved.token_expiry_notified_stage == ""
        assert saved.token_expiry_notified_at is None
    finally:
        repo.close()


def test_cli_worker_check_due_sends_staged_expiry_reminders_without_stdout_noise(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "worker_expiry.db"
    monkeypatch.setenv("LOCAL_DB_PATH", str(db_path))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)
    try:
        repo.save_runtime_settings(
            {
                "auto_upload_enabled": "false",
                "notify_on_error": "true",
                "streamlit_app_url": "https://bot.streamlit.app",
            },
            account_id="acc_warn",
        )
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id="acc_warn",
                email="warn@example.com",
                display_name="Warn User",
                youtube_channel_title="Warn Channel",
                encrypted_refresh_token="enc_warn",
                refresh_token_expires_at=(datetime.now(UTC) + timedelta(hours=30)).isoformat(),
            ),
            set_active=True,
        )
    finally:
        repo.close()

    sent_calls: list[dict[str, object]] = []

    def _fake_send(self: object, **kwargs: object) -> bool:
        sent_calls.append(dict(kwargs))
        return True

    monkeypatch.setattr(
        "src.notifications.email_channel.EmailNotificationChannel.send_token_expiry_reminder",
        _fake_send,
    )

    # 1. Lauf -> sendet 48h-Warnung und gibt ausschließlich due=false auf stdout aus
    assert cli_worker.main(["--check-due"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "due=false"
    assert len(sent_calls) == 1
    assert sent_calls[0]["is_expired"] is False
    assert sent_calls[0]["is_urgent"] is False

    # 2. Lauf in derselben Stufe -> kein Duplikat
    assert cli_worker.main(["--check-due"]) == 0
    capsys.readouterr()
    assert len(sent_calls) == 1

    # Restlaufzeit fällt unter 12h -> dringende Erinnerung
    repo = create_repository(settings)
    try:
        acc = repo.get_google_account("acc_warn")
        assert acc is not None
        assert acc.token_expiry_notified_stage == OAUTH_TOKEN_EXPIRY_STAGE_WARNING
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id=acc.account_id,
                email=acc.email,
                display_name=acc.display_name,
                youtube_channel_title=acc.youtube_channel_title,
                encrypted_refresh_token=acc.encrypted_refresh_token,
                refresh_token_expires_at=(datetime.now(UTC) + timedelta(hours=4)).isoformat(),
                token_expiry_notified_stage=acc.token_expiry_notified_stage,
                token_expiry_notified_at=acc.token_expiry_notified_at,
            ),
            set_active=True,
        )
    finally:
        repo.close()

    assert cli_worker.main(["--check-due"]) == 0
    capsys.readouterr()
    assert len(sent_calls) == 2
    assert sent_calls[1]["is_urgent"] is True
    assert sent_calls[1]["is_expired"] is False

    # Token abgelaufen -> finale Erinnerung
    repo = create_repository(settings)
    try:
        acc = repo.get_google_account("acc_warn")
        assert acc is not None
        assert acc.token_expiry_notified_stage == OAUTH_TOKEN_EXPIRY_STAGE_URGENT
        repo.upsert_google_account(
            GoogleAccountRecord(
                account_id=acc.account_id,
                email=acc.email,
                display_name=acc.display_name,
                youtube_channel_title=acc.youtube_channel_title,
                encrypted_refresh_token=acc.encrypted_refresh_token,
                refresh_token_expires_at=(datetime.now(UTC) - timedelta(minutes=10)).isoformat(),
                token_expiry_notified_stage=acc.token_expiry_notified_stage,
                token_expiry_notified_at=acc.token_expiry_notified_at,
            ),
            set_active=True,
        )
    finally:
        repo.close()

    assert cli_worker.main(["--check-due"]) == 0
    capsys.readouterr()
    assert len(sent_calls) == 3
    assert sent_calls[2]["is_expired"] is True
