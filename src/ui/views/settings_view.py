"""Settings-Seite: Multi-Account-Verwaltung, Zeitplan & kontospezifischer Resend-Key."""

from __future__ import annotations

from datetime import time, timedelta

import streamlit as st

from src.config.constants import SUPPORTED_SCHEDULE_TIMEZONES
from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord
from src.notifications.email_channel import EmailNotificationChannel
from src.security.google_oauth import GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository
from src.ui.auth_view import clear_google_login_session
from src.ui.state import invalidate_app_cache
from src.worker.schedule import normalize_daily_time

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_SETTINGS_FLASH_KEY = "ytbot_settings_flash"
_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"


def _parse_time_value(raw_hhmm: str) -> time:
    norm = normalize_daily_time(raw_hhmm)
    hour, minute = (int(part) for part in norm.split(":"))
    return time(hour=hour, minute=minute)


def _render_google_accounts_section(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    with st.container(border=True):
        st.subheader("Google-Konten")

        switch_id: str | None = None
        disconnect_id: str | None = None

        if not accounts:
            st.info("Noch kein Google-Konto verbunden.")
        else:
            for acc in accounts:
                is_current = acc.account_id == current_account.account_id
                badge = "🟢 Aktiv" if is_current else "⚪ Bereit"
                channel = acc.youtube_channel_title or "YouTube-Kanal nicht erkannt"
                col_info, col_activate, col_remove = st.columns(
                    [3.2, 1.2, 1.0],
                    vertical_alignment="center",
                )
                col_info.markdown(f"**{badge}** • **{acc.email}**  \n📺 {channel}")
                if not is_current and col_activate.button(
                    "Umschalten",
                    key=f"activate_{acc.account_id}",
                    width="stretch",
                ):
                    switch_id = acc.account_id
                if col_remove.button(
                    "Trennen",
                    key=f"disconnect_{acc.account_id}",
                    width="stretch",
                ):
                    disconnect_id = acc.account_id

        if switch_id is not None:
            st.session_state[_LOGGED_IN_ACCOUNT_KEY] = switch_id
            session_id = str(st.session_state.get(_WEB_SESSION_ID_KEY) or "").strip()
            if session_id:
                repository.update_web_session_account(session_id, switch_id)
            repository.set_active_google_account(switch_id)
            st.session_state.pop("ytbot_queue_picker_session", None)
            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", "Aktives Google-Konto gewechselt.")
            st.rerun()

        if disconnect_id is not None:
            target_acc = next((a for a in accounts if a.account_id == disconnect_id), None)
            if target_acc is not None:
                GoogleWebOAuthFlow(settings).disconnect_account(target_acc, repository)
                invalidate_app_cache()
                if target_acc.account_id == current_account.account_id:
                    next_active = repository.get_active_google_account()
                    if next_active is not None:
                        st.session_state[_LOGGED_IN_ACCOUNT_KEY] = next_active.account_id
                        session_id = str(st.session_state.get(_WEB_SESSION_ID_KEY) or "").strip()
                        if session_id:
                            repository.update_web_session_account(session_id, next_active.account_id)
                    else:
                        clear_google_login_session(repository, settings=settings)
                st.session_state[_SETTINGS_FLASH_KEY] = (
                    "success",
                    f"Konto '{target_acc.email}' getrennt.",
                )
                st.rerun()

        redirect_uri = settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
        try:
            auth_url = GoogleWebOAuthFlow(settings).build_stateless_authorization_url(
                redirect_uri=redirect_uri,
                next_view="settings",
            )
            st.link_button(
                "🔗 Weiteres Google-Konto verbinden",
                auth_url,
                type="primary",
                width="stretch",
            )
        except BotError as exc:
            st.error(str(exc))


def _render_runtime_settings_section(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    channel_title = current_account.youtube_channel_title or current_account.email
    has_own_resend_key = repository.has_account_resend_api_key(current_account.account_id)

    with st.container(border=True):
        st.subheader(f"Zeitplan & Einstellungen ({channel_title})")
        st.caption(
            f"Alle Einstellungen unten gelten gezielt für **{current_account.email}**."
        )

        tz_options = list(SUPPORTED_SCHEDULE_TIMEZONES)
        if settings.schedule_timezone and settings.schedule_timezone not in tz_options:
            tz_options.insert(0, settings.schedule_timezone)
        tz_idx = (
            tz_options.index(settings.schedule_timezone)
            if settings.schedule_timezone in tz_options
            else 0
        )

        models = list(settings.allowed_models)
        model_idx = models.index(settings.gemini_model) if settings.gemini_model in models else 0

        with st.form(f"runtime_settings_form_{current_account.account_id}"):
            st.markdown("**⏰ Täglicher Auto-Upload**")
            auto_upload_enabled = st.checkbox(
                "Automatischer täglicher Upload aktiv (lädt 1 Video/Tag, ältestes zuerst)",
                value=settings.auto_upload_enabled,
            )
            s1, s2 = st.columns(2)
            daily_time_val = s1.time_input(
                "Tägliche Upload-Uhrzeit",
                value=_parse_time_value(settings.daily_upload_time),
                step=timedelta(minutes=15),
            )
            schedule_timezone = s2.selectbox("Zeitzone", options=tz_options, index=tz_idx)

            st.divider()
            c1, c2 = st.columns(2)
            gemini_model = c1.selectbox("Gemini Modell", options=models, index=model_idx)
            staging_name = c2.text_input(
                "Drive Staging-Ordnername",
                value=settings.drive_staging_folder_name,
            )

            st.divider()
            st.markdown("**📧 E-Mail-Benachrichtigungen (Resend)**")
            st.caption(
                f"Empfänger: **{current_account.email}** (automatisch aktives Google-Konto) • "
                "Provider: **Resend**"
            )
            if has_own_resend_key:
                st.caption("🔐 Eigener Resend API-Key für dieses Konto ist verschlüsselt gespeichert.")
            elif settings.resend_api_key:
                st.caption("🔑 Nutzt aktuell den globalen Resend API-Key aus den Secrets.")
            else:
                st.caption("⚠️ Kein Resend API-Key hinterlegt – bitte unten eintragen.")

            resend_key_input = st.text_input(
                "Resend API-Key für dieses Konto",
                value="",
                type="password",
                placeholder="re_... (leer lassen = aktuellen Key behalten)",
            )
            clear_own_key = (
                st.checkbox(
                    "Eigenen Resend API-Key entfernen (globalen Secret-Key nutzen)",
                    value=False,
                )
                if has_own_resend_key
                else False
            )

            cb1, cb2, cb3 = st.columns(3)
            notify_upload = cb1.checkbox("Mail bei Upload", value=settings.notify_on_upload)
            notify_error = cb2.checkbox("Mail bei Fehler", value=settings.notify_on_error)
            notify_empty = cb3.checkbox("Mail bei leerer Queue", value=settings.notify_on_empty_queue)

            with st.expander("Erweitert"):
                e1, e2 = st.columns(2)
                email_from = e1.text_input("Absender (EMAIL_FROM)", value=settings.email_from)
                streamlit_url = e2.text_input(
                    "Streamlit App-URL (Redirect & Mail-Link)",
                    value=settings.streamlit_app_url,
                )

            submitted = st.form_submit_button(
                "💾 Einstellungen speichern",
                type="primary",
                width="stretch",
            )

        if submitted:
            formatted_time = daily_time_val.strftime("%H:%M")
            repository.save_runtime_settings(
                {
                    "auto_upload_enabled": "true" if auto_upload_enabled else "false",
                    "daily_upload_time": formatted_time,
                    "schedule_timezone": schedule_timezone,
                    "gemini_model": gemini_model,
                    "drive_staging_folder_name": staging_name.strip() or "youtube-upload-bot-staging",
                    "email_provider": "resend",
                    "email_from": email_from.strip() or "YouTube Upload Bot <onboarding@resend.dev>",
                    "notify_on_upload": "true" if notify_upload else "false",
                    "notify_on_error": "true" if notify_error else "false",
                    "notify_on_empty_queue": "true" if notify_empty else "false",
                    "streamlit_app_url": streamlit_url.strip().rstrip("/"),
                },
                account_id=current_account.account_id,
            )

            clean_new_key = resend_key_input.strip()
            if clean_new_key:
                if not settings.has_oauth_encryption_configured:
                    st.error("OAUTH_ENCRYPTION_KEY fehlt – API-Key konnte nicht verschlüsselt werden.")
                    return
                repository.save_account_resend_api_key(
                    current_account.account_id,
                    clean_new_key,
                    settings.oauth_encryption_key,
                )
            elif clear_own_key:
                repository.delete_account_resend_api_key(current_account.account_id)

            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", "Einstellungen gespeichert.")
            st.rerun()

        test_mail_clicked = st.button(
            f"📧 Test-E-Mail an {current_account.email} senden",
            width="stretch",
            disabled=not settings.has_email_configured,
        )
        mail_status = st.container()
        if test_mail_clicked:
            with mail_status, st.spinner(f"Sende Test-E-Mail an {current_account.email}..."):
                ok, msg = EmailNotificationChannel(settings).send_test_email()
            if ok:
                mail_status.success(msg)
            else:
                mail_status.error(msg)


def render_settings_view(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    flash = st.session_state.pop(_SETTINGS_FLASH_KEY, None)
    if isinstance(flash, tuple) and len(flash) == 2:
        level, msg = flash
        if level == "success":
            st.success(msg)
        else:
            st.error(msg)
    _render_google_accounts_section(settings, repository, current_account, accounts)
    _render_runtime_settings_section(settings, repository, current_account)
