"""Globale Test-Isolation: verhindert Zugriffe auf lokale `.streamlit/secrets.toml` oder Live-Turso."""

from __future__ import annotations

import pytest
from src.ai.brain_profile import reset_app_profile_registration_cache
from src.security.google_oauth import clear_credentials_cache


@pytest.fixture(autouse=True)
def _isolate_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_credentials_cache()
    reset_app_profile_registration_cache()
    monkeypatch.setattr("src.config.settings._read_streamlit_secrets", dict)
    monkeypatch.setattr("src.config.settings.load_dotenv", lambda *a, **kw: False)
    try:
        import ai_brain.connection  # noqa: F401

        monkeypatch.setattr("ai_brain.connection._read_streamlit_secret", lambda key: "")
    except ImportError:
        pass
    for var in (
        "TURSO_URL",
        "TURSO_KEY",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REFRESH_TOKEN",
        "OAUTH_ENCRYPTION_KEY",
        "AI_BRAIN_KEY",
        "USE_AI_BRAIN",
        "GEMINI_API_KEY",
        "RESEND_API_KEY",
        "RESEND_API_KEYS",
    ):
        monkeypatch.delenv(var, raising=False)
