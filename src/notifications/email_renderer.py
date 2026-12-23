"""XSS-sichere HTML-Renderer für moderne E-Mail-Benachrichtigungen pro Kanal."""

from __future__ import annotations

import html
import re
from urllib.parse import urlencode

from src.domain.models import UploadResult, UploadRunRecord
from src.notifications.inline_image import sanitize_content_id
from src.security.sanitization import sanitize_display_url

LOW_QUEUE_WARNING_THRESHOLD = 3
_FONT_STACK = "Segoe UI,Roboto,Helvetica Neue,Arial,sans-serif"
_YOUTUBE_RED = "#ff0033"
_ACCENT_GRADIENT = "linear-gradient(90deg,#ff0033 0%,#ff4d5a 100%)"


def _wrap_email_card(
    body_html: str,
    *,
    accent_color: str = _YOUTUBE_RED,
    accent_background: str = "",
    max_width: int = 520,
    preheader: str = "",
    footer_text: str = "YouTube Upload Bot",
) -> str:
    """Umschließt Mail-Inhalte mit einer zentrierten, client-sicheren Dark-Card."""
    safe_preheader = html.escape(preheader.strip())
    preheader_html = (
        "<div style='display:none;max-height:0;overflow:hidden;opacity:0;"
        f"color:transparent;font-size:1px;line-height:1px;'>{safe_preheader}</div>"
        if safe_preheader
        else ""
    )
    bar_style = (
        f"height:4px;background:{accent_color};background-image:{accent_background};"
        if accent_background
        else f"height:4px;background:{accent_color};"
    )
    footer_html = (
        "<div style='padding:12px 4px 0 4px;text-align:center;font-size:11px;"
        f"color:#5b6677;letter-spacing:0.2px;'>{html.escape(footer_text)}</div>"
        if footer_text
        else ""
    )
    return (
        "<!DOCTYPE html><html lang='de'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='color-scheme' content='dark'>"
        "</head>"
        f"<body style='margin:0;padding:0;background:#090d13;font-family:{_FONT_STACK};'>"
        f"{preheader_html}"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        "style='border-collapse:collapse;background:#090d13;width:100%;'>"
        "<tr><td align='center' style='padding:20px 12px;'>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        f"style='border-collapse:collapse;width:100%;max-width:{max_width}px;'>"
        "<tr><td style='padding:0;text-align:left;'>"
        "<div style='background:#0f141c;color:#f0f6fc;border:1px solid #232c3b;"
        "border-radius:16px;overflow:hidden;'>"
        f"<div style='{bar_style}'></div>"
        f"<div style='padding:22px 22px 22px 22px;font-family:{_FONT_STACK};'>{body_html}</div>"
        "</div>"
        "</td></tr>"
        f"<tr><td>{footer_html}</td></tr>"
        "</table></td></tr></table></body></html>"
    )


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


def _render_queue_status_box(remaining_in_queue: int, *, margin_bottom: int = 0) -> str:
    """Rendert den Queue-Zähler inkl. Warnung bei leerer oder fast leerer Queue."""
    remaining = max(0, int(remaining_in_queue))
    if remaining == 0:
        return (
            "<div style='background:#281418;border:1px solid #6e2630;"
            "border-left:3px solid #ff7b72;border-radius:10px;"
            f"padding:11px 13px;margin:0 0 {margin_bottom}px 0;font-size:13px;color:#f0f6fc;'>"
            "Noch in Queue: <strong style='color:#ff7b72;'>0</strong>"
            "<div style='margin-top:4px;font-size:12px;line-height:1.4;color:#ffb4a9;'>"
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
            "<div style='background:#251e12;border:1px solid #664d19;"
            "border-left:3px solid #f2cc60;border-radius:10px;"
            f"padding:11px 13px;margin:0 0 {margin_bottom}px 0;font-size:13px;color:#f0f6fc;'>"
            f"Noch in Queue: <strong style='color:#f2cc60;'>{remaining}</strong>"
            f"<div style='margin-top:4px;font-size:12px;line-height:1.4;color:#e3b341;'>{warning_text}</div>"
            "</div>"
        )
    return (
        "<div style='background:#151c27;border:1px solid #263142;"
        "border-left:3px solid #3fb950;border-radius:10px;"
        f"padding:10px 13px;margin:0 0 {margin_bottom}px 0;font-size:13px;color:#c9d1d9;'>"
        f"Noch in Queue: <strong style='color:#ffffff;'>{remaining}</strong>"
        "</div>"
    )


def _render_clickable_thumbnail(
    *,
    safe_cid: str,
    safe_yt_url: str,
    safe_title: str,
    width_px: int,
) -> str:
    return (
        f"<a href='{safe_yt_url}' style='display:block;text-decoration:none;'>"
        f"<img src='cid:{safe_cid}' alt='{safe_title}' width='{width_px}' "
        f"style='display:block;width:{width_px}px;max-width:100%;height:auto;"
        "border-radius:10px;border:1px solid #2b3547;background:#161d27;' />"
        "</a>"
    )


def render_upload_success_email(
    result: UploadResult,
    *,
    profile_name: str,
    remaining_in_queue: int,
    dashboard_url: str = "",
    channel_label: str = "",
    thumbnail_cid: str = "",
) -> str:
    """Erzeugt eine saubere, moderne HTML-Mail nach erfolgreichem YouTube-Upload."""
    safe_title = html.escape(result.title)
    format_label = _format_video_type(profile_name)
    is_short = (profile_name or "").strip().lower() == "shorts"
    safe_format = html.escape(format_label)
    safe_yt_url = html.escape(sanitize_display_url(result.youtube_url), quote=True)
    channel_name = _format_channel_name(channel_label)
    safe_channel = html.escape(channel_name)
    safe_cid = sanitize_content_id(thumbnail_cid)

    if is_short:
        badge_style = (
            "display:inline-block;background:#2a151b;color:#ff8f99;"
            "border:1px solid #5e2430;border-radius:999px;padding:3px 10px;"
            "font-size:11px;font-weight:600;letter-spacing:0.2px;"
        )
    else:
        badge_style = (
            "display:inline-block;background:#1b2433;color:#c9d1d9;"
            "border:1px solid #303d52;border-radius:999px;padding:3px 10px;"
            "font-size:11px;font-weight:600;letter-spacing:0.2px;"
        )
    badge_html = f"<span style='{badge_style}'>{safe_format}</span>"

    if safe_channel:
        dot = (
            "<span style='display:inline-block;width:7px;height:7px;border-radius:50%;"
            "background:#ff0033;margin-right:7px;vertical-align:middle;'></span>"
        )
        header_row = (
            "<tr>"
            f"<td style='font-size:13px;font-weight:600;color:#cbd5e1;vertical-align:middle;'>{dot}{safe_channel}</td>"
            f"<td style='text-align:right;vertical-align:middle;white-space:nowrap;padding-left:10px;'>{badge_html}</td>"
            "</tr>"
        )
    else:
        header_row = f"<tr><td style='vertical-align:middle;'>{badge_html}</td></tr>"

    if safe_cid and is_short:
        thumb_html = _render_clickable_thumbnail(
            safe_cid=safe_cid,
            safe_yt_url=safe_yt_url,
            safe_title=safe_title,
            width_px=116,
        )
        queue_box = _render_queue_status_box(remaining_in_queue, margin_bottom=0)
        hero_html = (
            "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
            "style='width:100%;border-collapse:collapse;table-layout:fixed;margin:0 0 18px 0;'>"
            "<tr>"
            f"<td style='width:116px;vertical-align:top;'>{thumb_html}</td>"
            "<td style='padding-left:16px;vertical-align:top;overflow-wrap:break-word;word-break:break-word;'>"
            f"<div style='font-size:17px;line-height:1.34;font-weight:700;color:#ffffff;margin:0 0 12px 0;'>{safe_title}</div>"
            f"{queue_box}"
            "</td></tr></table>"
        )
    elif safe_cid:
        thumb_html = _render_clickable_thumbnail(
            safe_cid=safe_cid,
            safe_yt_url=safe_yt_url,
            safe_title=safe_title,
            width_px=240,
        )
        queue_box = _render_queue_status_box(remaining_in_queue, margin_bottom=18)
        hero_html = (
            f"<div style='margin:0 0 14px 0;'>{thumb_html}</div>"
            f"<div style='font-size:19px;line-height:1.35;font-weight:700;color:#ffffff;margin:0 0 14px 0;'>{safe_title}</div>"
            f"{queue_box}"
        )
    else:
        queue_box = _render_queue_status_box(remaining_in_queue, margin_bottom=18)
        hero_html = (
            f"<div style='font-size:19px;line-height:1.35;font-weight:700;color:#ffffff;margin:0 0 14px 0;'>{safe_title}</div>"
            f"{queue_box}"
        )

    dash_block = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        dash_block = (
            f"<div style='margin-top:12px;'><a href='{safe_dash}' "
            "style='color:#79c0ff;text-decoration:none;font-size:13px;font-weight:500;'>"
            "Dashboard öffnen →</a></div>"
        )

    body_html = (
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
        "style='width:100%;border-collapse:collapse;margin-bottom:14px;'>"
        f"{header_row}"
        "</table>"
        "<div style='height:1px;background:#1e2736;margin:0 0 18px 0;'></div>"
        f"{hero_html}"
        "<div style='height:1px;background:#1e2736;margin:0 0 16px 0;'></div>"
        f"<div><a href='{safe_yt_url}' style='display:inline-block;background:{_YOUTUBE_RED};"
        "color:#ffffff;padding:11px 22px;border-radius:9px;text-decoration:none;"
        "font-weight:600;font-size:14px;letter-spacing:0.1px;'>Auf YouTube ansehen</a></div>"
        f"{dash_block}"
    )

    preheader_parts = [format_label, f"Noch {max(0, int(remaining_in_queue))} in Queue"]
    if channel_name:
        preheader_parts.append(channel_name)
    return _wrap_email_card(
        body_html,
        accent_color=_YOUTUBE_RED,
        accent_background=_ACCENT_GRADIENT,
        max_width=520,
        preheader=" · ".join(preheader_parts),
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
            "<div style='margin-top:18px;'>"
            f"<a href='{safe_dash}' style='display:inline-block;background:{_YOUTUBE_RED};"
            "color:#ffffff;padding:11px 20px;border-radius:9px;text-decoration:none;"
            "font-weight:600;font-size:14px;'>Neue Videos im Dashboard hinzufügen →</a></div>"
        )
    body_html = (
        "<h2 style='margin:0 0 12px 0;font-size:19px;color:#f2cc60;'>📭 Warteschlange ist leer</h2>"
        f"<p style='margin:0 0 10px 0;font-size:14px;line-height:1.5;color:#e6edf3;'>"
        f"Für <b>{safe_target}</b> liegen aktuell keine neuen Videos in der Warteschlange "
        "(Google Drive Staging-Ordner ist leer).</p>"
        "<p style='margin:0;font-size:14px;line-height:1.5;color:#9aa4b2;'>"
        "Sobald du im Dashboard Videos aus Google Fotos oder vom Rechner hinzufügst, "
        "lädt der Bot zum eingestellten Zeitpunkt automatisch wieder das älteste Video hoch.</p>"
        f"{dash_hint}"
    )
    return _wrap_email_card(
        body_html,
        accent_color="#f2cc60",
        max_width=560,
        preheader="Warteschlange ist leer – bitte neue Videos hinzufügen.",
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
            f"<div style='margin-top:14px;'><a href='{safe_dash}' "
            "style='color:#79c0ff;text-decoration:none;font-size:13px;font-weight:500;'>"
            "Historie im Dashboard öffnen →</a></div>"
        )
    body_html = (
        "<h2 style='margin:0 0 12px 0;font-size:19px;color:#ff7b72;'>⚠️ YouTube-Upload-Bot Fehler</h2>"
        "<div style='background:#151c27;border:1px solid #263142;border-radius:10px;"
        "padding:10px 13px;margin:0 0 14px 0;font-size:13px;color:#c9d1d9;'>"
        f"<b>Kanal:</b> {safe_target} &nbsp;·&nbsp; <b>Lauf-ID:</b> {safe_run}</div>"
        "<div style='font-size:13px;font-weight:600;color:#cbd5e1;margin:0 0 6px 0;'>Fehlermeldung</div>"
        "<pre style='margin:0;background:#1a1316;border:1px solid #4c232a;padding:12px;"
        f"border-radius:9px;white-space:pre-wrap;font-size:12px;line-height:1.45;color:#ffdcd7;'>{safe_err}</pre>"
        f"{dash_hint}"
    )
    return _wrap_email_card(
        body_html,
        accent_color="#ff7b72",
        max_width=560,
        preheader=f"Upload-Fehler bei {target}",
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
        "<div style='background:#151c27;border:1px solid #263142;border-radius:10px;"
        "padding:10px 13px;margin:0 0 14px 0;font-size:13px;color:#c9d1d9;'>"
        f"<b>Konto:</b> {safe_channel}"
        + (f" ({safe_email})" if safe_email and safe_email not in safe_channel else "")
        + "</div>"
    )

    cta_html = ""
    if dashboard_url:
        safe_dash = html.escape(sanitize_display_url(dashboard_url), quote=True)
        cta_html = (
            "<div style='margin:18px 0;'>"
            f"<a href='{safe_dash}' style='display:inline-block;background:{_YOUTUBE_RED};"
            "color:#ffffff;padding:11px 20px;border-radius:9px;text-decoration:none;"
            "font-weight:600;font-size:14px;'>🔗 Jetzt im Dashboard neu anmelden</a></div>"
        )

    tip_box = (
        "<div style='background:#151c27;border:1px solid #263142;border-radius:10px;"
        "padding:12px 14px;margin-top:16px;font-size:12px;line-height:1.5;color:#9aa4b2;'>"
        "<b>Hinweis (Google Cloud Testing-Modus):</b> Solange die OAuth-App in Google Cloud im "
        "Status <i>Testing</i> steht, laufen Refresh Tokens automatisch nach 7 Tagen ab. "
        "Wenn du den Status in der Google Cloud Console auf <i>Production</i> (In Produktion) umstellst, "
        "bleibt die Anmeldung dauerhaft gültig.</div>"
    )

    body_html = (
        f"<h2 style='margin:0 0 14px 0;font-size:18px;color:{accent_color};'>{title_text}</h2>"
        f"{account_row}"
        f"<p style='margin:0 0 14px 0;font-size:14px;line-height:1.5;color:#f0f6fc;'>{status_line}</p>"
        f"{cta_html}"
        f"{tip_box}"
    )
    return _wrap_email_card(
        body_html,
        accent_color=accent_color,
        max_width=560,
        preheader=f"Google-Anmeldung ({remaining_label.strip() or 'bald'})",
    )
