"""Tests für Auth, Input-Sanitization, SSRF-Guard und Konfiguration."""

from __future__ import annotations

from pathlib import Path

import pytest
from src.config.settings import load_app_settings
from src.domain.exceptions import GoogleAuthError, InputValidationError
from src.security.crypto import decrypt_secret, encrypt_secret, generate_encryption_key
from src.security.sanitization import (
    get_safe_filepath,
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


def test_load_app_settings_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "deprecated-legacy-model")
    settings = load_app_settings(
        yaml_path=Path("config/settings.yaml"),
        dotenv_path=tmp_path / "missing.env",
    )
    assert settings.gemini_model == "gemini-3.8-flash"
    assert any(p.name == "shorts" and p.enabled for p in settings.default_profiles)
    assert any(p.name == "landscape" and not p.enabled for p in settings.default_profiles)
