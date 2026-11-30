"""View 5: Google Web-OAuth-Login (Same-Tab), Datenbank-Einstellungen & Secrets-Check."""

from __future__ import annotations

import html

import streamlit as st

from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.notifications.email_channel import EmailNotificationChannel
from src.security.google_oauth import GoogleOAuthCredentialProvider, GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_OAUTH_LINK_KEY = "ytbot_pending_google_auth_url"


def _render_google_accounts_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("1. Google-Konten (Web-OAuth-Login)")
        st.caption(
            "Melde beliebige Google-Konten direkt im selben Browser-Tab an. Das aktive Konto wird "
            "für Google Fotos Picker, Google Drive Staging und YouTube verwendet."
        )

        accounts = repository.list_google_accounts()
        if not accounts:
            st.info("Noch kein Google-Konto in der Datenbank verbunden.")
        else:
            for acc in accounts:
                badge = "🟢 Aktiv" if acc.is_active else "⚪ Bereit"
                channel = acc.youtube_channel_title or "YouTube-Kanal nicht erkannt"
                col_info, col_activate, col_remove = st.columns(
                    [3.2, 1.2, 1.0],
                    vertical_alignment="center",
                )
                col_info.markdown(f"**{badge}** • **{acc.email}**  \n📺 {channel}")
                if not acc.is_active and col_activate.button(
                    "Als aktiv setzen",
                    key=f"activate_{acc.account_id}",
                    use_container_width=True,
                ):
                    repository.set_active_google_account(acc.account_id)
                    st.rerun()
                if col_remove.button(
                    "Trennen",
                    key=f"disconnect_{acc.account_id}",
                    use_container_width=True,
                ):
                    GoogleWebOAuthFlow(settings).disconnect_account(acc, repository)
                    st.success(f"Konto '{acc.email}' getrennt.")
                    st.rerun()

        st.divider()
        redirect_default = settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
        col_redir, col_btn = st.columns([2.5, 1.5], vertical_alignment="bottom")
        redirect_uri = col_redir.text_input(
            "OAuth Redirect-URI (muss in Google Cloud Console eingetragen sein)",
            value=redirect_default,
        )
        with col_btn:
            if st.button(
                "🔗 Neues Google-Konto verbinden",
                type="primary",
                use_container_width=True,
            ):
                try:
                    auth_url, _ = GoogleWebOAuthFlow(settings).build_authorization_url(
                        redirect_uri=redirect_uri,
                        repository=repository,
                        initiated_by_admin=True,
                    )
                    st.session_state[_OAUTH_LINK_KEY] = auth_url
                except BotError as exc:
                    st.error(str(exc))

        pending_url = str(st.session_state.get(_OAUTH_LINK_KEY) or "")
        col_login, col_test = st.columns([2.0, 2.0], vertical_alignment="center")
        with col_login:
            if pending_url.startswith("https://accounts.google.com/"):
                escaped_url = html.escape(pending_url, quote=True)
                st.markdown(
                    f'<a href="{escaped_url}" target="_top" class="ytbot-link-primary">'
                    "👉 Jetzt bei Google anmelden</a>",
                    unsafe_allow_html=True,
                )
        with col_test:
            if st.button("🔌 Aktives Google-Konto (Drive & YouTube) testen", use_container_width=True):
                _run_google_live_test(settings, repository)


def _run_google_live_test(settings: AppSettings, repository: SqlBotRepository) -> None:
    creds = GoogleOAuthCredentialProvider(settings, repository=repository)
    if not creds.has_connected_account():
        st.error("Kein aktives Google-Konto verbunden oder OAUTH_ENCRYPTION_KEY fehlt.")
        return
    try:
        folder_id = GoogleDriveStagingClient(
            creds,
            folder_id=settings.drive_staging_folder_id,
            folder_name=settings.drive_staging_folder_name,
        ).ensure_staging_folder()
        channel = YouTubeUploaderClient(creds).get_channel_info()
        st.success(f"Drive Staging-Ordner bereit (`{folder_id}`).")
        if channel:
            st.success(
                f"YouTube-Kanal verbunden: **{channel['title']}** "
                f"({channel['video_count']} Videos)"
            )
        else:
            st.warning("Kein YouTube-Kanal für das aktive Google-Konto gefunden.")
    except BotError as exc:
        st.error(f"Verbindungstest fehlgeschlagen: {exc}")


def _render_runtime_settings_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("2. Einstellungen in der Datenbank (keine Secrets)")
        st.caption(
            "Diese Werte sind keine Passwörter und werden zentral in SQLite/Turso gespeichert – "
            "Web-App und GitHub Actions lesen automatisch denselben Stand."
        )

        models = list(settings.allowed_models)
        model_idx = models.index(settings.gemini_model) if settings.gemini_model in models else 0
        providers = ["resend", "smtp"]
        prov_idx = (
            providers.index(settings.email_provider)
            if settings.email_provider in providers
            else 0
        )

        with st.form("runtime_settings_form"):
            c1, c2 = st.columns(2)
            gemini_model = c1.selectbox("Gemini Modell", options=models, index=model_idx)
            staging_name = c2.text_input(
                "Drive Staging-Ordnername", value=settings.drive_staging_folder_name
            )

            c3, c4 = st.columns(2)
            staging_id = c3.text_input(
                "Drive Staging-Ordner-ID (optional)", value=settings.drive_staging_folder_id
            )
            email_provider = c4.selectbox("E-Mail-Provider", options=providers, index=prov_idx)

            c5, c6 = st.columns(2)
            email_to = c5.text_input("Empfänger-E-Mail (EMAIL_TO)", value=settings.email_to)
            email_from = c6.text_input("Absender (EMAIL_FROM)", value=settings.email_from)

            c7, c8 = st.columns(2)
            streamlit_url = c7.text_input(
                "Streamlit App-URL (Redirect & Mail-Link)", value=settings.streamlit_app_url
            )
            github_repo = c8.text_input("GitHub Repo (optional)", value=settings.github_repo)

            c9, c10 = st.columns(2)
            github_branch = c9.text_input("GitHub Branch", value=settings.github_branch)
            github_workflow = c10.text_input(
                "GitHub Workflow-Datei", value=settings.github_workflow_file
            )

            cb1, cb2, cb3 = st.columns(3)
            notify_upload = cb1.checkbox("Mail bei Upload", value=settings.notify_on_upload)
            notify_error = cb2.checkbox("Mail bei Fehler", value=settings.notify_on_error)
            notify_empty = cb3.checkbox("Mail bei leerer Queue", value=settings.notify_on_empty_queue)

            if st.form_submit_button("💾 Einstellungen in Datenbank speichern", type="primary"):
                repository.save_runtime_settings(
                    {
                        "gemini_model": gemini_model,
                        "drive_staging_folder_name": staging_name.strip() or "youtube-upload-bot-staging",
                        "drive_staging_folder_id": staging_id.strip(),
                        "email_provider": email_provider,
                        "email_to": email_to.strip(),
                        "email_from": email_from.strip() or "YouTube Upload Bot <onboarding@resend.dev>",
                        "notify_on_upload": "true" if notify_upload else "false",
                        "notify_on_error": "true" if notify_error else "false",
                        "notify_on_empty_queue": "true" if notify_empty else "false",
                        "streamlit_app_url": streamlit_url.strip().rstrip("/"),
                        "github_repo": github_repo.strip(),
                        "github_branch": github_branch.strip() or "main",
                        "github_workflow_file": github_workflow.strip() or "upload_videos.yaml",
                    }
                )
                st.success("Einstellungen gespeichert.")
                st.rerun()


def _render_secrets_and_mail_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("3. Secrets-Status & Test-E-Mail")

        checks = [
            ("GOOGLE_CLIENT_ID / SECRET", settings.has_google_client_configured),
            ("OAUTH_ENCRYPTION_KEY", settings.has_oauth_encryption_configured),
            ("GEMINI_API_KEY", settings.has_gemini_configured),
            ("TURSO_URL / TURSO_KEY", settings.has_turso_configured),
            ("RESEND_API_KEY", bool(settings.resend_api_key)),
            ("APP_PASSWORD", bool(settings.app_password)),
        ]
        cols = st.columns(3)
        for idx, (label, ok) in enumerate(checks):
            cols[idx % 3].metric(label, "✅ gesetzt" if ok else "❌ fehlt")

        notifier = EmailNotificationChannel(settings)
        with st.form("test_email_form"):
            col_rec, col_send = st.columns([2.5, 1.2], vertical_alignment="bottom")
            recipient = col_rec.text_input("Test-Empfänger (leer = gespeicherte EMAIL_TO)")
            send_clicked = col_send.form_submit_button("✉️ Test-E-Mail senden", use_container_width=True)
            if send_clicked:
                ok, msg = notifier.send_test_email(recipient)
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

        st.caption(f"Aktives DB-Backend: `{repository.backend_name}`")


def render_settings_view(settings: AppSettings, repository: SqlBotRepository) -> None:
    st.header("⚙️ System & Setup")
    _render_google_accounts_section(settings, repository)
    _render_runtime_settings_section(settings, repository)
    _render_secrets_and_mail_section(settings, repository)
