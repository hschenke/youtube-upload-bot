"""View 5: Schlanke Settings-Seite (Google-Konten & Datenbank-Einstellungen)."""

from __future__ import annotations

import streamlit as st

from src.config.settings import AppSettings
from src.domain.exceptions import BotError
from src.security.google_oauth import GoogleWebOAuthFlow
from src.storage.repository import SqlBotRepository
from src.ui.state import invalidate_app_cache

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"


def _render_google_accounts_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("Google-Konten")

        accounts = repository.list_google_accounts()
        if not accounts:
            st.info("Noch kein Google-Konto verbunden.")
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
                    invalidate_app_cache()
                    st.rerun()
                if col_remove.button(
                    "Trennen",
                    key=f"disconnect_{acc.account_id}",
                    use_container_width=True,
                ):
                    GoogleWebOAuthFlow(settings).disconnect_account(acc, repository)
                    invalidate_app_cache()
                    st.success(f"Konto '{acc.email}' getrennt.")
                    st.rerun()

        redirect_uri = settings.streamlit_app_url.strip() or _DEFAULT_LOCAL_REDIRECT
        try:
            auth_url = GoogleWebOAuthFlow(settings).build_stateless_authorization_url(
                redirect_uri=redirect_uri,
            )
            st.link_button(
                "🔗 Weiteres Google-Konto verbinden",
                auth_url,
                type="primary",
                use_container_width=True,
            )
        except BotError as exc:
            st.error(str(exc))


def _render_runtime_settings_section(settings: AppSettings, repository: SqlBotRepository) -> None:
    with st.container(border=True):
        st.subheader("Einstellungen")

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

            email_to = st.text_input("Empfänger-E-Mail (EMAIL_TO)", value=settings.email_to)

            cb1, cb2, cb3 = st.columns(3)
            notify_upload = cb1.checkbox("Mail bei Upload", value=settings.notify_on_upload)
            notify_error = cb2.checkbox("Mail bei Fehler", value=settings.notify_on_error)
            notify_empty = cb3.checkbox("Mail bei leerer Queue", value=settings.notify_on_empty_queue)

            with st.expander("Erweitert"):
                e1, e2 = st.columns(2)
                staging_id = e1.text_input(
                    "Drive Staging-Ordner-ID (optional)", value=settings.drive_staging_folder_id
                )
                email_provider = e2.selectbox("E-Mail-Provider", options=providers, index=prov_idx)

                e3, e4 = st.columns(2)
                email_from = e3.text_input("Absender (EMAIL_FROM)", value=settings.email_from)
                streamlit_url = e4.text_input(
                    "Streamlit App-URL (Redirect & Mail-Link)", value=settings.streamlit_app_url
                )

                e5, e6 = st.columns(2)
                allowed_emails = e5.text_input(
                    "Erlaubte Login-E-Mails (optional, kommagetrennt)",
                    value=", ".join(settings.allowed_google_emails),
                )
                github_repo = e6.text_input("GitHub Repo (optional)", value=settings.github_repo)

                e7, e8 = st.columns(2)
                github_branch = e7.text_input("GitHub Branch", value=settings.github_branch)
                github_workflow = e8.text_input(
                    "GitHub Workflow-Datei", value=settings.github_workflow_file
                )

            if st.form_submit_button("💾 Einstellungen speichern", type="primary"):
                cleaned_emails = ", ".join(
                    e.strip().lower() for e in allowed_emails.split(",") if e.strip()
                )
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
                        "allowed_google_emails": cleaned_emails,
                        "github_repo": github_repo.strip(),
                        "github_branch": github_branch.strip() or "main",
                        "github_workflow_file": github_workflow.strip() or "upload_videos.yaml",
                    }
                )
                invalidate_app_cache()
                st.success("Einstellungen gespeichert.")
                st.rerun()


def render_settings_view(settings: AppSettings, repository: SqlBotRepository) -> None:
    st.header("⚙️ Settings")
    _render_google_accounts_section(settings, repository)
    _render_runtime_settings_section(settings, repository)
