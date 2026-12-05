"""XSS-sichere HTML-Renderer für verständliche E-Mail-Benachrichtigungen pro Kanal."""

from __future__ import annotations

import html
from urllib.parse import urlencode

from src.domain.models import UploadResult, UploadRunRecord
from src.security.sanitization import sanitize_display_url


def build_dashboard_history_url(base_url: str) -> str:
    """Erzeugt einen sicheren Direktlink zur Upload-Historie."""
    safe_base = sanitize_display_url(base_url)
    if safe_base == "#":
        return ""
    sep = "&" if "?" in safe_base else "?"
    return f"{safe_base}{sep}{urlencode({'view': 'history'})}"


def build_dashboard_queue_url(base_url: str) -> str:
    """Erzeugt einen sicheren Direktlink zur Warteschlange (Startseite)."""
    safe_base = sanitize_display_url(base_url)
    return "" if safe_base == "#" else safe_base


def _format_video_type(profile_name: str) -> str:
    clean = (profile_name or "").strip().lower()
    if clean == "shorts":
        return "YouTube Short"
    if clean in {"", "auto", "standard"}:
        return "Standard-Video"
    return profile_name.strip()


def render_upload_success_email(
    result: UploadResult,
    *,
    profile_name: str,
    remaining_in_queue: int,
    dashboard_url: str = "",
    channel_label: str = "",
) -> str:
    """Erzeugt eine saubere HTML-Mail nach erfolgreichem YouTube-Upload."""
    safe_title = html.escape(result.title)
    safe_format = html.escape(_format_video_type(profile_name))
    safe_yt_url = html.escape(sanitize_display_url(result.youtube_url), quote=True)
    safe_privacy = html.escape(result.privacy_status.value)
    has_channel = bool(channel_label.strip())
    channel_line = (
        f"<p style='margin-top:0;'><b>Kanal:</b> {html.escape(channel_label.strip())}</p>"
        if has_channel
        else ""
    )
    title_line = (
        f"<p><b>Titel:</b> {safe_title}</p>"
        if has_channel
        else f"<p style='margin-top:0;'><b>Titel:</b> {safe_title}</p>"
    )

    dash_btn = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        dash_btn = (
            f"<a href='{safe_dash}' style='margin-left:10px;color:#58a6ff;"
            "text-decoration:none;font-size:14px;'>Dashboard öffnen →</a>"
        )

    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:600px;"
        "padding:20px;background:#0d1117;color:#f0f6fc;border-radius:10px;'>"
        f"{channel_line}"
        f"{title_line}"
        f"<p><b>Format:</b> {safe_format} &nbsp;|&nbsp; <b>Sichtbarkeit:</b> {safe_privacy}</p>"
        f"<p><b>Verbleibende Videos in der Warteschlange:</b> {int(remaining_in_queue)}</p>"
        "<p style='margin-top:20px;'>"
        f"<a href='{safe_yt_url}' style='background:#ff0033;color:#ffffff;"
        "padding:10px 16px;border-radius:6px;text-decoration:none;font-weight:bold;'>"
        "Auf YouTube ansehen</a>"
        f"{dash_btn}</p></div>"
    )


def render_empty_queue_email(
    profile_name: str,  # noqa: ARG001
    dashboard_url: str = "",
    *,
    channel_label: str = "",
) -> str:
    """Informiert klar verständlich, wenn für einen Kanal keine Videos in der Queue liegen."""
    safe_target = html.escape(channel_label.strip() or "deinen YouTube-Kanal")
    dash_hint = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        dash_hint = (
            f"<p style='margin-top:16px;'><a href='{safe_dash}' "
            "style='background:#ff0033;color:#ffffff;padding:9px 14px;"
            "border-radius:6px;text-decoration:none;font-weight:bold;'>"
            "🎬 Neue Videos im Dashboard hinzufügen →</a></p>"
        )
    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:600px;"
        "padding:20px;background:#0d1117;color:#f0f6fc;border-radius:10px;'>"
        "<h2 style='margin-top:0;color:#f2cc60;'>📭 Warteschlange ist leer</h2>"
        f"<p>Für <b>{safe_target}</b> liegen aktuell keine neuen Videos in der Warteschlange "
        "(Google Drive Staging-Ordner ist leer).</p>"
        "<p>Sobald du im Dashboard Videos aus Google Fotos oder vom Rechner hinzufügst, "
        "lädt der Bot zum eingestellten Zeitpunkt automatisch wieder das älteste Video hoch.</p>"
        f"{dash_hint}</div>"
    )


def render_run_error_email(
    run: UploadRunRecord,
    error_summary: str,
    *,
    channel_label: str = "",
    dashboard_url: str = "",
) -> str:
    """Informiert über fehlgeschlagene Upload-Läufe ohne Secrets preiszugeben."""
    safe_run = html.escape(run.run_id)
    target = channel_label.strip() or (
        "Automatischer Upload" if run.profile_name in {"", "auto"} else run.profile_name
    )
    safe_target = html.escape(target)
    safe_err = html.escape(error_summary[:600])
    dash_hint = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        dash_hint = (
            f"<p style='margin-top:12px;'><a href='{safe_dash}' style='color:#58a6ff;'>"
            "Historie im Dashboard öffnen →</a></p>"
        )
    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:600px;"
        "padding:20px;background:#0d1117;color:#f0f6fc;border-radius:10px;'>"
        "<h2 style='margin-top:0;color:#ff7b72;'>⚠️ YouTube-Upload-Bot Fehler</h2>"
        f"<p><b>Kanal:</b> {safe_target} &nbsp;|&nbsp; <b>Lauf-ID:</b> {safe_run}</p>"
        "<p><b>Fehlermeldung:</b></p>"
        f"<pre style='background:#161b22;padding:12px;border-radius:6px;white-space:pre-wrap;'>{safe_err}</pre>"
        f"{dash_hint}</div>"
    )
