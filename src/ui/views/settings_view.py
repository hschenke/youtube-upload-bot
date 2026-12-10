"""Settings-Seite: Multi-Account-Verwaltung, AI-Brain-Policy, Zeitplan & Resend-Key."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

try:
    import ai_brain
    from ai_brain import AppBrainPolicy, BrainError, BrainTier
except ImportError:  # pragma: no cover
    ai_brain = None  # type: ignore[assignment]
    AppBrainPolicy = None  # type: ignore[assignment, misc]
    BrainTier = None  # type: ignore[assignment, misc]

    class BrainError(Exception):  # type: ignore[no-redef]
        """Fallback-Exception, falls ai_brain nicht installiert ist."""


from src.ai.metadata_generator import is_ai_brain_configured
from src.config.constants import (
    AI_BRAIN_CALLER_NAME,
    FULL_HOUR_UPLOAD_OPTIONS,
    SUPPORTED_SCHEDULE_TIMEZONES,
)
from src.config.settings import AppSettings
from src.domain.enums import VideoQueueStatus
from src.domain.exceptions import BotError
from src.domain.models import GoogleAccountRecord
from src.notifications.email_channel import EmailNotificationChannel
from src.security.google_oauth import GoogleWebOAuthFlow
from src.security.token_expiry import (
    evaluate_token_expiry,
    format_expiry_timestamp_local,
    format_remaining_duration_de,
)
from src.storage.repository import SqlBotRepository
from src.ui.auth_view import clear_google_login_session
from src.ui.state import (
    get_cached_has_resend_key,
    invalidate_ai_brain_policy_cache,
    invalidate_app_cache,
    peek_cached_ai_brain_policy,
    store_cached_ai_brain_policy,
)
from src.worker.schedule import normalize_full_hour_time

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_SETTINGS_FLASH_KEY = "ytbot_settings_flash"
_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"

_TIER_LABELS: dict[str, str] = {
    "fast": "Fast",
    "standard": "Standard",
    "deep": "Deep",
}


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
                expiry_line = ""
                expiry_status = evaluate_token_expiry(acc)
                if expiry_status.expires_at_utc is not None:
                    expires_str = format_expiry_timestamp_local(
                        expiry_status.expires_at_utc,
                        settings.schedule_timezone,
                    )
                    remaining_str = format_remaining_duration_de(
                        expiry_status.remaining_seconds or 0
                    )
                    if expiry_status.is_expired:
                        expiry_line = f"  \n🔴 Token abgelaufen (am {expires_str})"
                    elif expiry_status.is_expiring_soon:
                        expiry_line = (
                            f"  \n🟡 Token läuft bald ab (bis {expires_str} • {remaining_str})"
                        )
                    else:
                        expiry_line = (
                            f"  \n🟢 Token gültig bis {expires_str} ({remaining_str})"
                        )
                col_info, col_activate, col_remove = st.columns(
                    [3.2, 1.2, 1.0],
                    vertical_alignment="center",
                )
                col_info.markdown(
                    f"**{badge}** • **{acc.email}**  \n📺 {channel}{expiry_line}"
                )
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
            st.session_state.pop("ytbot_test_mode_state", None)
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
                "🔗 Google-Konto verbinden / erneuern",
                auth_url,
                type="primary",
                width="stretch",
            )
        except BotError as exc:
            st.error(str(exc))


def _fetch_ai_brain_policy() -> tuple[Any, str, str]:
    """Liest die AI-Brain-Policy mit sauberem Fehler-Fallback."""
    try:
        with ai_brain.connect(caller=AI_BRAIN_CALLER_NAME) as brain:
            policy = brain.get_app_policy()
            backend_name = str(getattr(brain, "backend_name", "") or "Cloud")
            return policy, backend_name, ""
    except (BrainError, Exception) as exc:
        return None, "", type(exc).__name__


def _render_ai_brain_section_body(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    policy: Any,
    backend_name: str,
    connect_error: str,
) -> None:
    with st.container(border=True):
        st.subheader("🧠 AI-Brain")

        if policy is not None:
            tier_badge = _TIER_LABELS.get(str(policy.llm_tier.value).lower(), str(policy.llm_tier.value))
            active_badge = "Active" if settings.use_ai_brain else "Paused"
            safe_backend = html.escape(backend_name)
            st.caption(
                f"Status: `Connected` ({safe_backend}) • Mode: `{active_badge}` • "
                f"Tier: `{tier_badge}`"
            )
        else:
            st.warning(
                "AI-Brain derzeit nicht erreichbar – automatischer Fallback auf Gemini Direkt aktiv"
                + (f" ({connect_error})." if connect_error else ".")
            )

        tier_options = [BrainTier.FAST, BrainTier.STANDARD, BrainTier.DEEP]
        with st.form(f"ai_brain_policy_form_{current_account.account_id}"):
            use_ai_brain = st.checkbox(
                "AI-Brain verwenden",
                value=settings.use_ai_brain,
                help="Wenn deaktiviert, nutzt der Bot direkt die klassische Gemini-Anbindung.",
            )
            selected_tier = policy.llm_tier if policy is not None else BrainTier.STANDARD
            if policy is not None:
                tier_idx = tier_options.index(policy.llm_tier) if policy.llm_tier in tier_options else 1
                selected_tier = st.selectbox(
                    "LLM-Tier",
                    options=tier_options,
                    index=tier_idx,
                    format_func=lambda t: _TIER_LABELS.get(str(t.value), str(t.value)),
                    help=(
                        "Fast: schneller Single-Call (Free → automatischer Paid-Fallback). "
                        "Standard & Deep: parallele hybride Dual-Analyse. "
                        "Paid-Nutzung & Budgetlimit werden zentral im Bot-Dashboard unter '💰 Verbrauch' gesteuert."
                    ),
                )

            brain_submitted = st.form_submit_button(
                "💾 AI-Brain speichern",
                type="primary",
                width="stretch",
            )

        brain_status = st.container()
        if brain_submitted:
            repository.save_runtime_settings(
                {"use_ai_brain": "true" if use_ai_brain else "false"},
                account_id=current_account.account_id,
            )
            if policy is not None:
                try:
                    with ai_brain.connect(caller=AI_BRAIN_CALLER_NAME) as brain:
                        brain.set_app_policy(
                            AppBrainPolicy(
                                llm_tier=selected_tier,
                                search_tier=policy.search_tier,
                                maps_mode=policy.maps_mode,
                            )
                        )
                except (BrainError, Exception) as exc:
                    invalidate_ai_brain_policy_cache()
                    invalidate_app_cache()
                    brain_status.error(
                        f"Toggle gespeichert, aber AI-Brain-Policy fehlgeschlagen ({type(exc).__name__})."
                    )
                    return

            invalidate_ai_brain_policy_cache()
            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", "AI-Brain-Einstellungen gespeichert.")
            st.rerun()


def _render_runtime_settings_section(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
) -> None:
    channel_title = current_account.youtube_channel_title or current_account.email
    has_own_resend_key = get_cached_has_resend_key(repository, current_account.account_id)
    has_global_resend_key = bool(settings.resend_api_key) and not has_own_resend_key
    ai_brain_active = is_ai_brain_configured() and settings.use_ai_brain
    resend_input_key = f"ytbot_resend_key_input_{current_account.account_id}"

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

            if ai_brain_active:
                staging_name = st.text_input(
                    "Drive Staging-Ordner",
                    value=settings.drive_staging_folder_name,
                )
            else:
                c1, c2 = st.columns(2)
                gemini_model = c1.selectbox("Gemini Modell", options=models, index=model_idx)
                staging_name = c2.text_input(
                    "Drive Staging-Ordner",
                    value=settings.drive_staging_folder_name,
                )

            st.divider()
            st.markdown("**📧 E-Mail (Resend)**")
            if has_own_resend_key:
                resend_status_caption = (
                    f"Empfänger: `{current_account.email}` • "
                    "✅ Eigener Resend API-Key für dieses Konto gespeichert"
                )
                resend_placeholder = "Eigener Konto-Key gespeichert — neu eingeben zum Ändern"
            elif has_global_resend_key:
                resend_status_caption = (
                    f"Empfänger: `{current_account.email}` • "
                    "ℹ️ Globaler Standard-Key (Secrets/Env) aktiv – eigenen Key eintragen zum Überschreiben"
                )
                resend_placeholder = (
                    "Globaler Standard-Key aktiv — eigenen Key eingeben zum Überschreiben"
                )
            else:
                resend_status_caption = (
                    f"Empfänger: `{current_account.email}` • "
                    "⚠️ Kein Resend API-Key hinterlegt"
                )
                resend_placeholder = "re_..."

            st.caption(resend_status_caption)
            resend_key_input = st.text_input(
                f"Resend API-Key ({current_account.email})",
                value="",
                type="password",
                key=resend_input_key,
                autocomplete="new-password",
                placeholder=resend_placeholder,
            )

            cb1, cb2, cb3 = st.columns(3)
            notify_upload = cb1.checkbox("Mail bei Upload", value=settings.notify_on_upload)
            notify_error = cb2.checkbox("Mail bei Fehler", value=settings.notify_on_error)
            notify_empty = cb3.checkbox("Mail bei leerer Queue", value=settings.notify_on_empty_queue)

            with st.expander("Erweitert"):
                if ai_brain_active:
                    gemini_model = st.selectbox(
                        "Gemini Modell (Fallback)",
                        options=models,
                        index=model_idx,
                    )
                e1, e2 = st.columns(2)
                email_from = e1.text_input("Absender", value=settings.email_from)
                streamlit_url = e2.text_input("App-URL", value=settings.streamlit_app_url)

            submitted = st.form_submit_button(
                "💾 Speichern",
                type="primary",
                width="stretch",
            )

        if has_own_resend_key:
            col_test, col_clear_key = st.columns(2)
            test_mail_clicked = col_test.button(
                "📧 Test-E-Mail senden",
                key=f"ytbot_test_mail_btn_{current_account.account_id}",
                width="stretch",
            )
            clear_key_clicked = col_clear_key.button(
                "🗑️ Eigenen Resend-Key entfernen",
                key=f"ytbot_clear_resend_key_btn_{current_account.account_id}",
                width="stretch",
            )
        else:
            test_mail_clicked = st.button(
                "📧 Test-E-Mail senden",
                key=f"ytbot_test_mail_btn_{current_account.account_id}",
                width="stretch",
            )
            clear_key_clicked = False

        mail_status = st.container()
        if clear_key_clicked:
            repository.delete_account_resend_api_key(current_account.account_id)
            st.session_state.pop(resend_input_key, None)
            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = (
                "success",
                f"Eigener Resend API-Key für {current_account.email} entfernt.",
            )
            st.rerun()

        if test_mail_clicked:
            if not settings.has_email_configured:
                mail_status.error(
                    f"Kein gespeicherter Resend API-Key für {current_account.email} hinterlegt. "
                    "Bitte oben eintragen und zuerst auf '💾 Speichern' klicken."
                )
            else:
                with mail_status, st.spinner("Sende Test-E-Mail..."):
                    remaining_in_queue = len(
                        repository.list_videos(
                            status=VideoQueueStatus.QUEUED,
                            limit=1000,
                            account_id=current_account.account_id,
                        )
                    )
                    ok, msg = EmailNotificationChannel(settings).send_test_email(
                        channel_label=current_account.youtube_channel_title or "",
                        remaining_in_queue=remaining_in_queue,
                    )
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
                    mail_status.error(
                        "OAUTH_ENCRYPTION_KEY fehlt – API-Key konnte nicht verschlüsselt werden."
                    )
                    return
                repository.save_account_resend_api_key(
                    current_account.account_id,
                    clean_new_key,
                    settings.oauth_encryption_key,
                )
                st.session_state.pop(resend_input_key, None)
                flash_msg = (
                    f"Einstellungen & eigener Resend API-Key für {current_account.email} gespeichert."
                )
            else:
                flash_msg = "Einstellungen gespeichert."

            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", flash_msg)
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

    ai_brain_available = (
        is_ai_brain_configured()
        and ai_brain is not None
        and BrainTier is not None
        and AppBrainPolicy is not None
    )
    ai_brain_slot: Any = None
    if ai_brain_available:
        policy, backend_name, connect_error, policy_hit = peek_cached_ai_brain_policy()
        if policy_hit:
            _render_ai_brain_section_body(
                settings,
                repository,
                current_account,
                policy=policy,
                backend_name=backend_name,
                connect_error=connect_error,
            )
        else:
            ai_brain_slot = st.empty()
            with ai_brain_slot.container(border=True):
                st.subheader("🧠 AI-Brain")
                st.caption("Lade AI-Brain-Status...")

    _render_runtime_settings_section(settings, repository, current_account)

    if ai_brain_slot is not None:
        policy, backend_name, connect_error = _fetch_ai_brain_policy()
        store_cached_ai_brain_policy(policy, backend_name, connect_error)
        with ai_brain_slot.container():
            _render_ai_brain_section_body(
                settings,
                repository,
                current_account,
                policy=policy,
                backend_name=backend_name,
                connect_error=connect_error,
            )
