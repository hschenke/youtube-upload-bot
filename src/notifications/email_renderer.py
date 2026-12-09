"""XSS-sichere HTML-Renderer für verständliche E-Mail-Benachrichtigungen pro Kanal."""

from __future__ import annotations

import html
import re
from urllib.parse import urlencode

from src.domain.models import UploadResult, UploadRunRecord
from src.security.sanitization import sanitize_display_url

LOW_QUEUE_WARNING_THRESHOLD = 3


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


def build_dashboard_settings_url(base_url: str) -> str:
    """Erzeugt einen sicheren Direktlink zu den Dashboard-Einstellungen."""
    safe_base = sanitize_display_url(base_url)
    if safe_base == "#":
        return ""
    sep = "&" if "?" in safe_base else "?"
    return f"{safe_base}{sep}{urlencode({'view': 'settings'})}"


def _format_video_type(profile_name: str) -> str:
    clean = (profile_name or "").strip().lower()
    if clean == "shorts":
        return "YouTube Short"
    if clean in {"", "auto", "standard"}:
        return "Standard-Video"
    return profile_name.strip()


def _format_channel_name(channel_label: str) -> str:
    """Extrahiert den reinen Kanalnamen ohne angehängte E-Mail-Adresse."""
    raw = (channel_label or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(r"\s*\([^()]*@[^()]*\)\s*$", "", raw).strip()
    if "@" in cleaned and " " not in cleaned:
        return ""
    return cleaned


def _render_queue_status_box(remaining_in_queue: int) -> str:
    """Rendert den Queue-Zähler inkl. Warnung bei leerer oder fast leerer Queue."""
    remaining = max(0, int(remaining_in_queue))
    if remaining == 0:
        return (
            "<div style='background:#2b1519;border:1px solid #6e2630;border-radius:10px;"
            "padding:12px 14px;margin:0 0 20px 0;font-size:14px;color:#f0f6fc;'>"
            "Noch in Queue: <strong style='color:#ff7b72;'>0</strong>"
            "<div style='margin-top:4px;font-size:13px;color:#ffb4a9;'>"
            "⚠️ Queue ist jetzt leer – bitte neue Videos im Dashboard hinzufügen.</div>"
            "</div>"
        )
    if remaining <= LOW_QUEUE_WARNING_THRESHOLD:
        warning_text = (
            "⚠️ Nur noch 1 Video in der Queue – bald neue Videos nachlegen."
            if remaining == 1
            else "⚠️ Queue wird bald leer – rechtzeitig neue Videos nachlegen."
        )
        return (
            "<div style='background:#261f12;border:1px solid #664d19;border-radius:10px;"
            "padding:12px 14px;margin:0 0 20px 0;font-size:14px;color:#f0f6fc;'>"
            f"Noch in Queue: <strong style='color:#f2cc60;'>{remaining}</strong>"
            f"<div style='margin-top:4px;font-size:13px;color:#e3b341;'>{warning_text}</div>"
            "</div>"
        )
    return (
        "<div style='background:#161d27;border:1px solid #242d3d;border-radius:10px;"
        "padding:11px 14px;margin:0 0 20px 0;font-size:14px;color:#c9d1d9;'>"
        f"Noch in Queue: <strong style='color:#ffffff;'>{remaining}</strong>"
        "</div>"
    )


def render_upload_success_email(
    result: UploadResult,
    *,
    profile_name: str,
    remaining_in_queue: int,
    dashboard_url: str = "",
    channel_label: str = "",
) -> str:
    """Erzeugt eine saubere, moderne HTML-Mail nach erfolgreichem YouTube-Upload."""
    safe_title = html.escape(result.title)
    safe_format = html.escape(_format_video_type(profile_name))
    safe_yt_url = html.escape(sanitize_display_url(result.youtube_url), quote=True)
    channel_name = _format_channel_name(channel_label)
    safe_channel = html.escape(channel_name)

    badge_html = (
        "<span style='display:inline-block;background:#1e2633;color:#c9d1d9;"
        "border:1px solid #303a4b;border-radius:999px;padding:3px 10px;"
        f"font-size:12px;font-weight:600;'>{safe_format}</span>"
    )
    if safe_channel:
        header_row = (
            "<tr>"
            f"<td style='font-size:13px;font-weight:600;color:#9aa4b2;vertical-align:middle;'>{safe_channel}</td>"
            f"<td style='text-align:right;vertical-align:middle;white-space:nowrap;'>{badge_html}</td>"
            "</tr>"
        )
    else:
        header_row = f"<tr><td style='vertical-align:middle;'>{badge_html}</td></tr>"

    dash_block = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        dash_block = (
            "<div style='margin-top:12px;'>"
            f"<a href='{safe_dash}' style='color:#79c0ff;text-decoration:none;"
            "font-size:13px;font-weight:500;'>Dashboard öffnen →</a>"
            "</div>"
        )

    queue_box = _render_queue_status_box(remaining_in_queue)

    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:520px;"
        "background:#0f141c;color:#f0f6fc;border:1px solid #212836;"
        "border-radius:14px;overflow:hidden;'>"
        "<div style='height:3px;background:#ff0033;'></div>"
        "<div style='padding:24px 24px 22px 24px;'>"
        "<table role='presentation' style='width:100%;border-collapse:collapse;margin-bottom:14px;'>"
        f"{header_row}"
        "</table>"
        f"<div style='font-size:19px;line-height:1.35;font-weight:700;color:#ffffff;margin:0 0 16px 0;'>{safe_title}</div>"
        f"{queue_box}"
        "<div>"
        f"<a href='{safe_yt_url}' style='display:inline-block;background:#ff0033;color:#ffffff;"
        "padding:11px 20px;border-radius:8px;text-decoration:none;font-weight:600;font-size:14px;'>"
        "Auf YouTube ansehen</a>"
        "</div>"
        f"{dash_block}"
        "</div></div>"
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


def render_token_expiry_reminder_email(
    *,
    channel_label: str,
    account_email: str,
    expires_at_display: str,
    remaining_label: str,
    is_expired: bool,
    is_urgent: bool,
    dashboard_url: str = "",
) -> str:
    """Erzeugt eine proaktive Erinnerungs-E-Mail vor bzw. bei Ablauf eines Google Refresh Tokens."""
    safe_channel = html.escape(channel_label.strip() or account_email.strip() or "Google-Konto")
    safe_email = html.escape(account_email.strip())
    safe_expires = html.escape(expires_at_display.strip() or "bald")
    safe_remaining = html.escape(remaining_label.strip() or "bald")

    if is_expired:
        accent_color = "#ff7b72"
        title_text = "🚨 Google-Anmeldung abgelaufen – jetzt neu verbinden"
        status_line = (
            "Der OAuth Refresh Token für diesen Kanal ist abgelaufen. "
            "Automatische YouTube-Uploads schlagen fehl, bis du das Konto neu anmeldest."
        )
    elif is_urgent:
        accent_color = "#ff7b72"
        title_text = "⏰ Dringend: Google-Anmeldung läuft sehr bald ab"
        status_line = (
            f"Der OAuth Refresh Token läuft in <b>{safe_remaining}</b> "
            f"(am <b>{safe_expires}</b>) ab. Bitte melde dich jetzt im Dashboard neu an, "
            "damit geplante Uploads ohne Unterbrechung weiterlaufen."
        )
    else:
        accent_color = "#f2cc60"
        title_text = "⏰ Erinnerung: Google-Anmeldung läuft bald ab"
        status_line = (
            f"Der OAuth Refresh Token läuft in <b>{safe_remaining}</b> "
            f"(am <b>{safe_expires}</b>) ab. Verbinde dein Google-Konto rechtzeitig neu, "
            "damit der Bot weiterhin Videos hochladen kann."
        )

    account_row = (
        f"<p style='margin:0 0 8px 0;color:#c9d1d9;'><b>Konto:</b> {safe_channel}"
        + (f" ({safe_email})" if safe_email and safe_email not in safe_channel else "")
        + "</p>"
    )

    cta_html = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        cta_html = (
            "<div style='margin:18px 0;'>"
            f"<a href='{safe_dash}' style='display:inline-block;background:#ff0033;color:#ffffff;"
            "padding:11px 20px;border-radius:8px;text-decoration:none;font-weight:600;font-size:14px;'>"
            "🔗 Jetzt im Dashboard neu anmelden</a>"
            "</div>"
        )

    tip_box = (
        "<div style='background:#161d27;border:1px solid #242d3d;border-radius:8px;"
        "padding:12px 14px;margin-top:16px;font-size:13px;color:#9aa4b2;'>"
        "<b>Hinweis (Google Cloud Testing-Modus):</b> Solange die OAuth-App in Google Cloud im "
        "Status <i>Testing</i> steht, laufen Refresh Tokens automatisch nach 7 Tagen ab. "
        "Wenn du den Status in der Google Cloud Console auf <i>Production</i> (In Produktion) umstellst, "
        "bleibt die Anmeldung dauerhaft gültig."
        "</div>"
    )

    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:560px;"
        "background:#0f141c;color:#f0f6fc;border:1px solid #212836;"
        "border-radius:14px;overflow:hidden;'>"
        f"<div style='height:3px;background:{accent_color};'></div>"
        "<div style='padding:24px;'>"
        f"<h2 style='margin:0 0 14px 0;font-size:18px;color:{accent_color};'>{title_text}</h2>"
        f"{account_row}"
        f"<p style='margin:0 0 14px 0;font-size:14px;line-height:1.5;color:#f0f6fc;'>{status_line}</p>"
        f"{cta_html}"
        f"{tip_box}"
        "</div></div>"
    )
