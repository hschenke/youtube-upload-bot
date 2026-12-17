"""Tests für AES-256-GCM Token-Verschlüsselung, Google Web-OAuth PKCE & DB Runtime-Settings."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from src.config.settings import load_app_settings, validate_allowed_google_emails
from src.domain.exceptions import GoogleAuthError
from src.security.crypto import decrypt_secret, encrypt_secret, generate_encryption_key
from src.security.google_oauth import (
    GoogleOAuthCredentialProvider,
    GoogleWebOAuthFlow,
    clear_credentials_cache,
)
from src.storage.repository import create_repository


def test_aes_gcm_encryption_roundtrip_and_tamper_detection() -> None:
    key = generate_encryption_key()
    blob = encrypt_secret("1//0gFakeRefreshToken", key)
    assert blob.startswith("v1:")
    assert "FakeRefreshToken" not in blob
    assert decrypt_secret(blob, key) == "1//0gFakeRefreshToken"

    with pytest.raises(GoogleAuthError):
        decrypt_secret(blob, generate_encryption_key())

    tampered = blob[:-4] + ("AAAA" if not blob.endswith("AAAA") else "BBBB")
    with pytest.raises(GoogleAuthError):
        decrypt_secret(tampered, key)

    # Passphrase-Fallback via HKDF funktioniert ebenfalls stabil
    pass_blob = encrypt_secret("1//token-via-passphrase", "my-passphrase-secret")
    assert decrypt_secret(pass_blob, "my-passphrase-secret") == "1//token-via-passphrase"


def test_google_web_oauth_flow_pkce_state_multi_account_and_disconnect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "oauth.db"))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(settings)

    class FakeSession(requests.Session):
        def __init__(self) -> None:
            super().__init__()
            self.revoked_tokens: list[str] = []
            self.user_idx = 0

        def post(self, url: str, **kwargs: object) -> object:
            if "revoke" in url:
                data = kwargs.get("data") or {}
                self.revoked_tokens.append(str(data.get("token") or ""))
                return SimpleNamespace(status_code=200)
            self.user_idx += 1
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "access_token": f"access_{self.user_idx}",
                    "refresh_token": f"1//refresh_{self.user_idx}",
                    "scope": "openid email https://www.googleapis.com/auth/youtube.upload",
                },
            )

        def get(self, url: str, **kwargs: object) -> object:
            if "userinfo" in url:
                idx = self.user_idx
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "id": f"uid_{idx}",
                        "email": f"user{idx}@example.com",
                        "name": f"User {idx}",
                    },
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "items": [{"id": f"ch_{self.user_idx}", "snippet": {"title": f"Kanal {self.user_idx}"}}]
                },
            )

    fake_http = FakeSession()
    flow = GoogleWebOAuthFlow(settings, session=fake_http)

    try:
        auth_url_1, _ = flow.build_authorization_url(
            redirect_uri="https://my-bot.streamlit.app",
            repository=repo,
            next_view="history",
        )
        assert "code_challenge=" in auth_url_1
        assert "code_challenge_method=S256" in auth_url_1
        state_1 = parse_qs(urlparse(auth_url_1).query)["state"][0]
        assert state_1.startswith("v1:")

        acc1, next_view = flow.handle_callback(code="code-1", state=state_1, repository=repo)
        assert next_view == "history"
        assert acc1.email == "user1@example.com"
        assert acc1.youtube_channel_title == "Kanal 1"
        assert acc1.is_active is True

        # Replay derselben stateless Nonce muss fehlschlagen
        with pytest.raises(GoogleAuthError):
            flow.handle_callback(code="code-1", state=state_1, repository=repo)

        # Zweites Konto verbinden -> wird aktiv
        auth_url_2 = flow.build_stateless_authorization_url(
            redirect_uri="http://localhost:8501",
        )
        state_2 = parse_qs(urlparse(auth_url_2).query)["state"][0]
        acc2, _ = flow.handle_callback(code="code-2", state=state_2, repository=repo)
        assert acc2.email == "user2@example.com"
        assert len(repo.list_google_accounts()) == 2

        provider = GoogleOAuthCredentialProvider(settings, repository=repo)
        assert provider.has_connected_account() is True
        assert provider.active_account_email() == "user2@example.com"
        assert provider._resolve_refresh_token() == "1//refresh_2"

        # Umschalten auf erstes Konto
        assert repo.set_active_google_account(acc1.account_id)
        assert provider.active_account_email() == "user1@example.com"
        assert provider._resolve_refresh_token() == "1//refresh_1"

        # Trennen widerruft Token & löscht Konto
        flow.disconnect_account(acc1, repo)
        assert fake_http.revoked_tokens == ["1//refresh_1"]
        remaining = repo.list_google_accounts()
        assert [a.account_id for a in remaining] == [acc2.account_id]
    finally:
        repo.close()


def test_runtime_settings_stored_and_loaded_from_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "settings.db"))
    monkeypatch.delenv("TURSO_URL", raising=False)
    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)

    try:
        repo.save_runtime_settings(
            {
                "use_ai_brain": "false",
                "gemini_model": "gemini-4-argon",
                "drive_staging_folder_name": "my-custom-staging",
                "email_provider": "smtp",
                "email_to": "alerts@example.com",
                "email_from": "Bot <bot@example.com>",
                "notify_on_upload": "false",
                "streamlit_app_url": "https://ytbot.streamlit.app",
                "allowed_google_emails": "One@Example.com, two@example.com",
            }
        )
        loaded = repo.load_runtime_settings(base)
        assert loaded.use_ai_brain is False
        assert loaded.gemini_model == "gemini-4-argon"
        assert loaded.drive_staging_folder_name == "my-custom-staging"
        assert loaded.email_provider == "smtp"
        assert loaded.email_to == "alerts@example.com"
        assert loaded.email_from == "Bot <bot@example.com>"
        assert loaded.notify_on_upload is False
        assert loaded.streamlit_app_url == "https://ytbot.streamlit.app"
        assert loaded.allowed_google_emails == ("one@example.com", "two@example.com")

        rendered_repr = repr(
            load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
        )
        assert "secret" not in rendered_repr
        from dataclasses import replace

        secret_settings = replace(
            loaded,
            gemini_api_key="my-gemini-secret-xyz",
            turso_key="my-turso-secret-abc",
            google_client_secret="my-client-secret-123",
        )
        assert "my-gemini-secret-xyz" not in repr(secret_settings)
        assert "my-turso-secret-abc" not in repr(secret_settings)
        assert "my-client-secret-123" not in repr(secret_settings)
    finally:
        repo.close()


def test_google_oauth_allowlist_blocks_unauthorized_email(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "allowlist.db"))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-xyz")
    monkeypatch.setenv("OAUTH_ENCRYPTION_KEY", generate_encryption_key())

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    repo = create_repository(base)
    repo.save_runtime_settings({"allowed_google_emails": "only-me@example.com"})
    settings = repo.load_runtime_settings(base)

    class FakeSession(requests.Session):
        def __init__(self) -> None:
            super().__init__()
            self.revoked_tokens: list[str] = []

        def post(self, url: str, **kwargs: object) -> object:
            if "revoke" in url:
                data = kwargs.get("data") or {}
                self.revoked_tokens.append(str(data.get("token") or ""))
                return SimpleNamespace(status_code=200)
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"access_token": "tok", "refresh_token": "1//ref"},
            )

        def get(self, url: str, **kwargs: object) -> object:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"id": "intruder", "email": "other@example.com", "name": "Other"},
            )

    fake_http = FakeSession()
    try:
        flow = GoogleWebOAuthFlow(settings, session=fake_http)
        auth_url = flow.build_stateless_authorization_url(redirect_uri="https://ytbot.streamlit.app")
        state = parse_qs(urlparse(auth_url).query)["state"][0]
        with pytest.raises(GoogleAuthError, match="nicht freigeschaltet"):
            flow.handle_callback(code="c", state=state, repository=repo)
        assert repo.list_google_accounts() == []
        assert fake_http.revoked_tokens == ["1//ref"]
    finally:
        repo.close()


def test_allowed_google_emails_env_parsing_validation_and_db_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "allow_env.db"))
    monkeypatch.delenv("TURSO_URL", raising=False)
    monkeypatch.setenv(
        "ALLOWED_GOOGLE_EMAILS",
        " A@Example.com ; b@example.com,\na@example.com ",
    )

    base = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    assert base.allowed_google_emails == ("a@example.com", "b@example.com")

    valid, invalid = validate_allowed_google_emails(
        "Ok@Example.com, bad-entry, @missing.de, user@.bad, user@bad..com, ok@example.com"
    )
    assert valid == ("ok@example.com",)
    assert invalid == ("bad-entry", "@missing.de", "user@.bad", "user@bad..com")

    repo = create_repository(base)
    try:
        assert repo.load_runtime_settings(base).allowed_google_emails == (
            "a@example.com",
            "b@example.com",
        )
        repo.save_runtime_settings({"allowed_google_emails": "db@example.com"})
        assert repo.load_runtime_settings(base).allowed_google_emails == ("db@example.com",)

        repo.save_runtime_settings({"allowed_google_emails": ""})
        assert repo.load_runtime_settings(base).allowed_google_emails == (
            "a@example.com",
            "b@example.com",
        )
    finally:
        repo.close()


def test_google_credentials_in_memory_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_credentials_cache()
    settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=None)
    from dataclasses import replace

    cfg = replace(
        settings,
        google_client_id="cid",
        google_client_secret="csec",
        google_refresh_token="1//ref_tok",
    )

    refresh_calls = 0

    def fake_refresh(self_cred: object, req: object) -> None:
        nonlocal refresh_calls
        refresh_calls += 1
        self_cred.token = f"access_{refresh_calls}"  # type: ignore[attr-defined]

    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", fake_refresh)
    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.valid",
        property(lambda self_cred: bool(self_cred.token)),
    )
    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.expired",
        property(lambda self_cred: False),
    )

    provider = GoogleOAuthCredentialProvider(cfg)
    c1 = provider.get_credentials()
    c2 = provider.get_credentials()
    assert c1.token == "access_1"
    assert c2.token == "access_1"
    assert refresh_calls == 1

    c3 = provider.get_credentials(force_refresh=True)
    assert c3.token == "access_2"
    assert refresh_calls == 2
