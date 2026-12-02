"""Verschlüsselte, serverseitig widerrufbare Browser-Session-Cookies (AES-256-GCM)."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

from src.config.constants import WEB_SESSION_COOKIE_PURPOSE, WEB_SESSION_TTL_SECONDS
from src.config.settings import AppSettings
from src.domain.exceptions import GoogleAuthError
from src.domain.models import GoogleAccountRecord, WebSessionRecord
from src.security.crypto import decrypt_secret, encrypt_secret
from src.storage.repository import SqlBotRepository


def issue_web_session_cookie(
    settings: AppSettings,
    repository: SqlBotRepository,
    account_id: str,
    *,
    ttl_seconds: int = WEB_SESSION_TTL_SECONDS,
) -> tuple[str, str]:
    """Erstellt eine persistierte Web-Session und liefert `(session_id, encrypted_cookie)`."""
    clean_account_id = (account_id or "").strip()
    if not clean_account_id:
        raise GoogleAuthError("Konto-ID darf für Web-Session nicht leer sein.")

    ttl = max(60, int(ttl_seconds))
    session_id = secrets.token_urlsafe(24)
    repository.create_web_session(
        session_id=session_id,
        account_id=clean_account_id,
        ttl_seconds=ttl,
    )
    exp_ts = int((datetime.now(UTC) + timedelta(seconds=ttl)).timestamp())
    payload = json.dumps({"sid": session_id, "exp": exp_ts}, separators=(",", ":"))
    encrypted_token = encrypt_secret(
        payload,
        settings.oauth_encryption_key,
        purpose=WEB_SESSION_COOKIE_PURPOSE,
    )
    return session_id, encrypted_token


def decrypt_web_session_id(
    raw_cookie: str,
    settings: AppSettings,
) -> tuple[str, int] | None:
    """Entschlüsselt ein Session-Cookie sicher ohne DB-Zugriff; liefert `(sid, exp_ts)` oder `None`."""
    cleaned = unquote(raw_cookie or "").strip()
    if not cleaned or not settings.has_oauth_encryption_configured:
        return None
    try:
        raw_json = decrypt_secret(
            cleaned,
            settings.oauth_encryption_key,
            purpose=WEB_SESSION_COOKIE_PURPOSE,
        )
        data = json.loads(raw_json)
    except (GoogleAuthError, ValueError, TypeError):
        return None

    if not isinstance(data, dict):
        return None
    session_id = str(data.get("sid") or "").strip()
    try:
        exp_ts = int(data.get("exp") or 0)
    except (ValueError, TypeError):
        return None

    now_ts = int(datetime.now(UTC).timestamp())
    if not session_id or exp_ts <= now_ts:
        return None
    return session_id, exp_ts


def resolve_web_session_cookie(
    raw_cookie: str,
    settings: AppSettings,
    repository: SqlBotRepository,
) -> tuple[WebSessionRecord, GoogleAccountRecord] | None:
    """Validiert ein Browser-Cookie inkl. DB-Widerruf, Ablaufdatum und E-Mail-Allowlist."""
    decoded = decrypt_web_session_id(raw_cookie, settings)
    if decoded is None:
        return None
    session_id, _ = decoded

    session = repository.get_valid_web_session(session_id)
    if session is None:
        return None

    account = repository.get_google_account(session.account_id)
    if account is None:
        return None

    if (
        settings.allowed_google_emails
        and account.email.lower() not in settings.allowed_google_emails
    ):
        return None

    return session, account
