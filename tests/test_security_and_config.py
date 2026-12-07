"""Tests für Auth, Input-Sanitization, SSRF-Guard und Konfiguration."""

from __future__ import annotations

from pathlib import Path

import pytest
from src.config.settings import load_app_settings
from src.domain.exceptions import GoogleAuthError, InputValidationError
from src.security.crypto import (
    decrypt_secret,
    encrypt_secret,
    generate_encryption_key,
    has_valid_encrypted_token_format,
)
from src.security.sanitization import (
    get_safe_filepath,
    is_reserved_test_email,
    mask_email_for_log,
    sanitize_display_url,
    sanitize_filename,
    sanitize_youtube_description,
    sanitize_youtube_title,
    validate_email_address,
    validate_google_media_url,
    validate_picker_open_url,
)


def test_crypto_domain_separation_prevents_cross_purpose_replay() -> None:
    key = generate_encryption_key()
    state_blob = encrypt_secret('{"n":"abc"}', key, purpose=b"google_oauth_state_v1")
    assert decrypt_secret(state_blob, key, purpose=b"google_oauth_state_v1") == '{"n":"abc"}'
    with pytest.raises(GoogleAuthError):
        decrypt_secret(state_blob, key, purpose=b"google_refresh_token_v1")


def test_has_valid_encrypted_token_format() -> None:
    key = generate_encryption_key()
    valid_blob = encrypt_secret("1//real-refresh-token", key)
    assert has_valid_encrypted_token_format(valid_blob) is True

    for invalid in (
        "",
        "enc_1",
        "v1:bad:bad",
        "v2:AAAAAAAAAAAAAAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "v1:AAAA:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",  # zu kurze Nonce
        "v1:AAAAAAAAAAAAAAAA:AAAA",  # zu kurzer Ciphertext (< 17 Bytes)
    ):
        assert has_valid_encrypted_token_format(invalid) is False


def test_path_traversal_and_filename_sanitization(tmp_path: Path) -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    safe = get_safe_filepath(tmp_path, "folder/../clip 01.mp4")
    assert safe.parent == tmp_path.resolve()
    assert safe.name == "clip_01.mp4"


def test_google_media_url_ssrf_whitelist() -> None:
    valid = "https://lh3.googleusercontent.com/lr/abc123"
    assert validate_google_media_url(valid) == valid

    for bad in (
        "http://lh3.googleusercontent.com/lr/abc123",
        "https://127.0.0.1/video.mp4",
        "https://169.254.169.254/latest/meta-data",
        "https://evil.example.com/steal-token",
    ):
        with pytest.raises(InputValidationError):
            validate_google_media_url(bad)


def test_youtube_and_email_sanitization() -> None:
    assert sanitize_youtube_title("Hello <script>World</script>   test") == "Hello scriptWorld/script test"
    assert len(sanitize_youtube_title("A" * 150)) == 100
    assert "<" not in sanitize_youtube_description("Desc <tag>")
    assert sanitize_display_url("javascript:alert(1)") == "#"
    assert sanitize_display_url("https://youtube.com/shorts/abc") == "https://youtube.com/shorts/abc"
    assert validate_picker_open_url("https://photos.google.com/picker/abc/autoclose").startswith("https://")
    assert validate_picker_open_url("https://evil.example.com/picker") == "#"
    assert validate_email_address("holger@example.com") == "holger@example.com"
    assert mask_email_for_log("holger@example.com") == "ho***@example.com"
    with pytest.raises(InputValidationError):
        validate_email_address("bad\nheader@example.com")


def test_is_reserved_test_email() -> None:
    for test_addr in (
        "ui1@example.com",
        "a@sub.example.org",
        "user@example.net",
        "x@foo.test",
        "dev@localhost",
        "nobody@domain.invalid",
    ):
        assert is_reserved_test_email(test_addr) is True

    for real_addr in (
        "",
        "no-at-sign",
        "holli.the.great.1@gmail.com",
        "user@web.de",
        "example@company.de",
    ):
        assert is_reserved_test_email(real_addr) is False


def test_load_app_settings_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "deprecated-legacy-model")
    settings = load_app_settings(
        yaml_path=Path("config/settings.yaml"),
        dotenv_path=tmp_path / "missing.env",
    )
    assert settings.gemini_model == "gemini-3.8-flash"
    assert any(p.name == "shorts" and p.enabled for p in settings.default_profiles)
    assert any(p.name == "landscape" and not p.enabled for p in settings.default_profiles)


def test_load_app_settings_prevents_accidental_turso_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "src.config.settings._read_streamlit_secrets",
        lambda: {"TURSO_URL": "libsql://prod.turso.io", "TURSO_KEY": "prod-key"},
    )
    missing_env = tmp_path / "missing.env"

    # 1. Unter Pytest wird Turso selbst bei vorhandenen Secrets abgeschaltet
    pytest_settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=missing_env)
    assert pytest_settings.has_turso_configured is False

    # 2. Außerhalb Pytest erzwingen LOCAL_DB_PATH, leeres TURSO_URL="" und YTBOT_FORCE_LOCAL_DB=1 lokales SQLite
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "local.db"))
    local_override = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=missing_env)
    assert local_override.has_turso_configured is False
    monkeypatch.delenv("LOCAL_DB_PATH", raising=False)

    monkeypatch.setenv("TURSO_URL", "")
    cleared_override = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=missing_env)
    assert cleared_override.has_turso_configured is False
    monkeypatch.delenv("TURSO_URL", raising=False)

    monkeypatch.setenv("YTBOT_FORCE_LOCAL_DB", "1")
    force_override = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=missing_env)
    assert force_override.has_turso_configured is False
    monkeypatch.delenv("YTBOT_FORCE_LOCAL_DB", raising=False)

    # 3. In normaler Produktionsumgebung (ohne Pytest und ohne lokale Overrides) greift Turso weiterhin
    prod_settings = load_app_settings(yaml_path=Path("config/settings.yaml"), dotenv_path=missing_env)
    assert prod_settings.has_turso_configured is True
    assert prod_settings.turso_url == "libsql://prod.turso.io"
