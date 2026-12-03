"""Settings-Seite: Multi-Account-Verwaltung, Zeitplan & kontospezifischer Resend-Key."""

from __future__ import annotations

from dataclasses import replace

import streamlit as st

from src.config.constants import FULL_HOUR_UPLOAD_OPTIONS, SUPPORTED_SCHEDULE_TIMEZONES
from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord
from src.notifications.email_channel import EmailNotificationChannel
from src.security.google_oauth import GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository
from src.ui.auth_view import clear_google_login_session
from src.ui.state import invalidate_app_cache
from src.worker.schedule import normalize_full_hour_time

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_SETTINGS_FLASH_KEY = "ytbot_settings_flash"
_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"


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
        st.subheader(f"Einstellungen ({channel_title})")

        tz_options = list(SUPPORTED_SCHEDULE_TIMEZONES)
        if settings.schedule_timezone and settings.schedule_timezone not in tz_options:
            tz_options.insert(0, settings.schedule_timezone)
        tz_idx = (
            tz_options.index(settings.schedule_timezone)
            if settings.schedule_timezone in tz_options
            else 0
        )

        hour_options = list(FULL_HOUR_UPLOAD_OPTIONS)
        norm_hour = normalize_full_hour_time(settings.daily_upload_time)
        hour_idx = hour_options.index(norm_hour) if norm_hour in hour_options else 0

        models = list(settings.allowed_models)
        model_idx = models.index(settings.gemini_model) if settings.gemini_model in models else 0

        with st.form(f"runtime_settings_form_{current_account.account_id}"):
            auto_upload_enabled = st.checkbox(
                "Automatischer täglicher Upload",
                value=settings.auto_upload_enabled,
            )
            s1, s2 = st.columns(2)
            daily_time_str = s1.selectbox(
                "Upload-Uhrzeit",
                options=hour_options,
                index=hour_idx,
            )
            schedule_timezone = s2.selectbox("Zeitzone", options=tz_options, index=tz_idx)

            c1, c2 = st.columns(2)
            gemini_model = c1.selectbox("Gemini Modell", options=models, index=model_idx)
            staging_name = c2.text_input(
                "Drive Staging-Ordner",
                value=settings.drive_staging_folder_name,
            )

            st.divider()
            st.markdown("**📧 E-Mail (Resend)**")
            c_key, c_test = st.columns([3.0, 1.2], vertical_alignment="bottom")
            resend_key_input = c_key.text_input(
                "Resend API-Key",
                value="",
                type="password",
                placeholder=(
                    "Gespeichert — neu eingeben zum Ändern" if has_own_resend_key else "re_..."
                ),
            )
            test_mail_clicked = c_test.form_submit_button("📧 Test-E-Mail", width="stretch")

            cb1, cb2, cb3 = st.columns(3)
            notify_upload = cb1.checkbox("Mail bei Upload", value=settings.notify_on_upload)
            notify_error = cb2.checkbox("Mail bei Fehler", value=settings.notify_on_error)
            notify_empty = cb3.checkbox("Mail bei leerer Queue", value=settings.notify_on_empty_queue)

            with st.expander("Erweitert"):
                e1, e2 = st.columns(2)
                email_from = e1.text_input("Absender", value=settings.email_from)
                streamlit_url = e2.text_input("App-URL", value=settings.streamlit_app_url)

            submitted = st.form_submit_button(
                "💾 Speichern",
                type="primary",
                width="stretch",
            )

        mail_status = st.container()
        if test_mail_clicked:
            clean_new_key = resend_key_input.strip()
            test_settings = (
                replace(settings, resend_api_key=clean_new_key) if clean_new_key else settings
            )
            if not test_settings.has_email_configured:
                mail_status.error("Kein Resend API-Key hinterlegt.")
            else:
                with mail_status, st.spinner("Sende Test-E-Mail..."):
                    ok, msg = EmailNotificationChannel(test_settings).send_test_email()
                if ok:
                    mail_status.success(msg)
                else:
                    mail_status.error(msg)
            return

        if submitted:
            repository.save_runtime_settings(
                {
                    "auto_upload_enabled": "true" if auto_upload_enabled else "false",
                    "daily_upload_time": str(daily_time_str),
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

            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", "Einstellungen gespeichert.")
            st.rerun()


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
