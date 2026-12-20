"""E-Mail-Zustellung via Resend HTTPS API oder SMTP-Fallback ohne PII-Leaks."""

from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

from src.config.constants import EMAIL_HTTP_TIMEOUT_SECONDS
from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus
from src.domain.exceptions import InputValidationError
from src.domain.models import UploadResult, UploadRunRecord
from src.notifications.email_renderer import (
    build_dashboard_history_url,
    build_dashboard_queue_url,
    build_dashboard_settings_url,
    render_empty_queue_email,
    render_run_error_email,
    render_token_expiry_reminder_email,
    render_upload_success_email,
)
from src.security.sanitization import mask_email_for_log, validate_email_address

logger = logging.getLogger(__name__)
_RESEND_ENDPOINT = "https://api.resend.com/emails"


class EmailNotificationChannel:
    """Sendet Status-, Erfolgs- und Fehler-E-Mails via Resend oder SMTP."""

    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    def is_configured(self) -> bool:
        return self._settings.has_email_configured

    def send_upload_success(
        self,
        result: UploadResult,
        *,
        profile_name: str,
        remaining_in_queue: int,
        channel_label: str = "",
    ) -> bool:
        if not self._settings.notify_on_upload:
            return False
        dash_url = build_dashboard_history_url(self._settings.streamlit_app_url)
        html_body = render_upload_success_email(
            result,
            profile_name=profile_name,
            remaining_in_queue=remaining_in_queue,
            dashboard_url=dash_url,
            channel_label=channel_label,
        )
        return self._send(f"[Youtube Upload] {result.title[:70]}", html_body)

    def send_empty_queue_notice(
        self,
        profile_name: str,
        *,
        channel_label: str = "",
    ) -> bool:
        if not self._settings.notify_on_empty_queue:
            return False
        queue_url = build_dashboard_queue_url(self._settings.streamlit_app_url)
        html_body = render_empty_queue_email(
            profile_name,
            dashboard_url=queue_url,
            channel_label=channel_label,
        )
        prefix = f"[{channel_label}] " if channel_label.strip() else ""
        return self._send(f"📭 {prefix}Video-Queue ist leer", html_body)

    def send_error_notice(
        self,
        run: UploadRunRecord,
        error_summary: str,
        *,
        channel_label: str = "",
    ) -> bool:
        if not self._settings.notify_on_error:
            return False
        hist_url = build_dashboard_history_url(self._settings.streamlit_app_url)
        html_body = render_run_error_email(
            run,
            error_summary,
            channel_label=channel_label,
            dashboard_url=hist_url,
        )
        prefix = f"[{channel_label}] " if channel_label.strip() else ""
        return self._send(f"⚠️ {prefix}YouTube-Upload-Bot Fehler", html_body)

    def send_token_expiry_reminder(
        self,
        *,
        channel_label: str,
        account_email: str,
        expires_at_display: str,
        remaining_label: str,
        is_expired: bool,
        is_urgent: bool,
    ) -> bool:
        """Sendet eine rechtzeitige Erinnerung, wenn ein Google Refresh Token bald abläuft."""
        if not self._settings.notify_on_error:
            return False
        settings_url = build_dashboard_settings_url(self._settings.streamlit_app_url)
        html_body = render_token_expiry_reminder_email(
            channel_label=channel_label,
            account_email=account_email,
            expires_at_display=expires_at_display,
            remaining_label=remaining_label,
            is_expired=is_expired,
            is_urgent=is_urgent,
            dashboard_url=settings_url,
        )
        prefix = f"[{channel_label}] " if channel_label.strip() else ""
        if is_expired:
            subject = f"🚨 {prefix}Google-Anmeldung abgelaufen – bitte neu verbinden"
        elif is_urgent:
            subject = f"⏰ {prefix}Dringend: Google-Anmeldung läuft in {remaining_label} ab"
        else:
            subject = f"⏰ {prefix}Erinnerung: Google-Anmeldung läuft bald ab"
        return self._send(subject, html_body)

    def send_test_email(
        self,
        override_recipient: str = "",
        *,
        channel_label: str = "",
        remaining_in_queue: int = 3,
    ) -> tuple[bool, str]:
        raw_to = override_recipient.strip() or self._settings.email_to.strip()
        if not raw_to:
            return False, "Keine Ziel-E-Mail-Adresse konfiguriert."
        try:
            recipient = validate_email_address(raw_to)
        except InputValidationError as exc:
            return False, str(exc)

        if not self.is_configured():
            return False, "E-Mail-Provider ist nicht vollständig konfiguriert."

        sample_result = UploadResult(
            video_id="test_preview",
            youtube_url="https://www.youtube.com",
            title="Test-Benachrichtigung – Beispiel-Video",
            description="",
            tags=(),
            privacy_status=PrivacyStatus.PUBLIC,
        )
        dash_url = build_dashboard_history_url(self._settings.streamlit_app_url)
        html_body = render_upload_success_email(
            sample_result,
            profile_name="shorts",
            remaining_in_queue=remaining_in_queue,
            dashboard_url=dash_url,
            channel_label=channel_label,
        )
        ok, detail = self._deliver_with_detail(
            recipient, f"[Youtube Upload] {sample_result.title[:70]}", html_body
        )
        if ok:
            return True, f"Test-E-Mail erfolgreich an {recipient} gesendet."
        return False, detail or "E-Mail-Versand fehlgeschlagen – Zugangsdaten prüfen."

    def _send(self, subject: str, html_body: str) -> bool:
        raw_to = self._settings.email_to.strip()
        if not raw_to:
            logger.warning("E-Mail-Versand übersprungen: Keine Ziel-E-Mail-Adresse konfiguriert.")
            return False
        if not self.is_configured():
            logger.warning(
                "E-Mail-Versand an %s übersprungen: Kein %s-Zugang/API-Key konfiguriert.",
                mask_email_for_log(raw_to),
                self._settings.email_provider.upper(),
            )
            return False
        try:
            recipient = validate_email_address(raw_to)
        except InputValidationError as exc:
            logger.warning("Ungültige EMAIL_TO Konfiguration: %s", exc)
            return False
        return self._deliver(recipient, subject, html_body)

    def _deliver(self, recipient: str, subject: str, html_body: str) -> bool:
        ok, _ = self._deliver_with_detail(recipient, subject, html_body)
        return ok

    def _deliver_with_detail(self, recipient: str, subject: str, html_body: str) -> tuple[bool, str]:
        if self._settings.email_provider == "smtp":
            ok = self._send_via_smtp(recipient, subject, html_body)
            return ok, "" if ok else "SMTP-Versand fehlgeschlagen."
        return self._send_via_resend_with_detail(recipient, subject, html_body)

    @staticmethod
    def _extract_resend_error_detail(resp: requests.Response) -> str:
        try:
            payload = resp.json()
        except (ValueError, TypeError) as exc:
            logger.debug("Resend-Fehlerantwort war kein JSON (%s).", type(exc).__name__)
            return f"HTTP {resp.status_code}"
        if isinstance(payload, dict) and payload.get("message"):
            return str(payload["message"])[:200]
        return f"HTTP {resp.status_code}"

    def _send_via_resend(self, recipient: str, subject: str, html_body: str) -> bool:
        ok, _ = self._send_via_resend_with_detail(recipient, subject, html_body)
        return ok

    def _send_via_resend_with_detail(
        self, recipient: str, subject: str, html_body: str
    ) -> tuple[bool, str]:
        masked = mask_email_for_log(recipient)
        try:
            resp = requests.post(
                _RESEND_ENDPOINT,
                headers={
                    "Authorization": f"Bearer {self._settings.resend_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": self._settings.email_from,
                    "to": [recipient],
                    "subject": subject,
                    "html": html_body,
                },
                timeout=EMAIL_HTTP_TIMEOUT_SECONDS,
            )
            if resp.status_code in {200, 201}:
                logger.info("E-Mail via Resend erfolgreich an %s gesendet.", masked)
                return True, ""
            detail = self._extract_resend_error_detail(resp)
            err_msg = f"Resend HTTP {resp.status_code}: {detail}"
            logger.error("Resend API antwortete mit %s (Empfänger: %s).", err_msg, masked)
            return False, err_msg
        except requests.RequestException as exc:
            logger.error("Netzwerkfehler beim Resend-Versand an %s: %s", masked, exc)
            return False, f"Netzwerkfehler bei Resend: {exc}"

    def _send_via_smtp(self, recipient: str, subject: str, html_body: str) -> bool:
        masked = mask_email_for_log(recipient)
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self._settings.email_from
        msg["To"] = recipient
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(
                self._settings.smtp_host,
                self._settings.smtp_port,
                timeout=EMAIL_HTTP_TIMEOUT_SECONDS,
            ) as smtp:
                smtp.starttls()
                smtp.login(self._settings.smtp_user, self._settings.smtp_pass)
                smtp.sendmail(self._settings.email_from, [recipient], msg.as_string())
            logger.info("E-Mail via SMTP erfolgreich an %s gesendet.", masked)
            return True
        except Exception as exc:
            logger.error("SMTP-Versand an %s fehlgeschlagen: %s", masked, type(exc).__name__)
            return False
