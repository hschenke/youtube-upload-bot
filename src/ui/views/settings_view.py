"""Settings-Seite: Multi-Account-Verwaltung, AI-Brain-Policy, Zeitplan & Resend-Key."""

from __future__ import annotations

import html
from dataclasses import replace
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


from src.ai.metadata_generator import (
    is_ai_brain_configured,
    register_app_profile_once,
    resolve_version_info_from_brain,
)
from src.config.constants import (
    AI_BRAIN_CALLER_NAME,
    FULL_HOUR_UPLOAD_OPTIONS,
    SUPPORTED_SCHEDULE_TIMEZONES,
)
from src.config.settings import AppSettings, validate_allowed_google_emails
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
from src.ui.nav_transition import render_page_skeleton_html
from src.ui.state import (
    get_cached_resend_key_status,
    invalidate_ai_brain_policy_cache,
    invalidate_app_cache,
    peek_cached_ai_brain_policy,
    peek_cached_ai_brain_version_status,
    store_cached_ai_brain_policy,
    store_cached_ai_brain_version_status,
)
from src.worker.schedule import normalize_full_hour_time

_DEFAULT_LOCAL_REDIRECT = "http://localhost:8501"
_SETTINGS_FLASH_KEY = "ytbot_settings_flash"
_LOGGED_IN_ACCOUNT_KEY = "ytbot_logged_in_account_id"
_WEB_SESSION_ID_KEY = "ytbot_web_session_id"

_TIER_LABELS: dict[str, str] = {
    "free": "Free",
    "paid": "Paid",
}


def _validate_allowlist_for_save(
    raw_input: str,
    current_email: str,
) -> tuple[tuple[str, ...], str | None]:
    """Prüft die Allowlist-Eingabe und verhindert ein versehentliches Aussperren."""
    valid, invalid = validate_allowed_google_emails(raw_input)
    if invalid:
        return (), f"Ungültige E-Mail-Adresse(n) in der Allowlist: {', '.join(invalid)}"
    clean_current = current_email.strip().lower()
    if valid and clean_current and clean_current not in valid:
        return (), (
            f"Deine aktuelle E-Mail ({current_email}) muss in der Allowlist enthalten sein, "
            "damit du dich nicht selbst aussperrst."
        )
    return valid, None


def _render_google_accounts_section(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
) -> None:
    with st.container(border=True):
        st.subheader("Google-Konten")
        if settings.allowed_google_emails:
            count = len(settings.allowed_google_emails)
            unit = "erlaubtes Konto" if count == 1 else "erlaubte Konten"
            st.caption(
                f"🔒 Zugriff beschränkt auf {count} {unit} (Einstellungen → Erweitert)."
            )
        else:
            st.caption(
                "⚠️ Keine E-Mail-Allowlist aktiv – Zugriff unter Einstellungen → Erweitert einschränken."
            )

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


def _fetch_ai_brain_policy(*, cache_key: str | None = None) -> tuple[Any, str, str]:
    """Liest die AI-Brain-Policy mit sauberem Fehler-Fallback."""
    try:
        with ai_brain.connect(caller=AI_BRAIN_CALLER_NAME) as brain:
            register_app_profile_once(brain, caller=AI_BRAIN_CALLER_NAME, brain_module=ai_brain)
            if not peek_cached_ai_brain_version_status(cache_key=cache_key)[1]:
                store_cached_ai_brain_version_status(
                    resolve_version_info_from_brain(brain, brain_module=ai_brain),
                    cache_key=cache_key,
                )
            policy = brain.get_app_policy()
            backend_name = str(getattr(brain, "backend_name", "") or "Cloud")
            return policy, backend_name, ""
    except (BrainError, Exception) as exc:
        return None, "", type(exc).__name__


def _clean_version_field(value: Any) -> str:
    return str(value or "").replace("`", "").replace("\n", " ").strip()


def _format_ai_brain_heading(version_info: Any) -> str:
    """Formatiert den AI-Brain-Titel platzsparend inkl. Version und Up-to-date-Status."""
    base = "**🧠 AI-Brain**"
    installed = _clean_version_field(getattr(version_info, "installed_version", ""))
    if version_info is None or not installed:
        return base
    ver_tag = installed if installed.startswith(("v", "V")) else f"v{installed}"
    status = _clean_version_field(getattr(version_info, "status", ""))
    latest = _clean_version_field(getattr(version_info, "latest_version", ""))
    if status == "Up to date":
        detail = f"`{ver_tag}` · Up to date"
    elif status == "Update available" and latest:
        latest_tag = latest if latest.startswith(("v", "V")) else f"v{latest}"
        detail = f"`{ver_tag}` · Update available: `{latest_tag}`"
    elif status == "Update available":
        detail = f"`{ver_tag}` · Update available"
    else:
        detail = f"`{ver_tag}`"
    return f"{base} ({detail})"


def _render_runtime_settings_section(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    *,
    ai_brain_available: bool = False,
    policy: Any = None,
    backend_name: str = "",
    connect_error: str = "",
    version_info: Any = None,
) -> None:
    resend_key_status = get_cached_resend_key_status(
        repository,
        current_account.account_id,
        settings,
        account_email=current_account.email,
    )
    resend_input_key = f"ytbot_resend_key_input_{current_account.account_id}"

    with st.container(border=True):
        st.subheader("Einstellungen")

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

        selected_tier: Any = None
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
            staging_name = st.text_input(
                "Drive Staging-Ordner",
                value=settings.drive_staging_folder_name,
            )

            if ai_brain_available:
                st.divider()
                st.markdown(_format_ai_brain_heading(version_info))
                if policy is not None:
                    safe_backend = html.escape(backend_name)
                    st.caption(f"Status: `Connected` ({safe_backend})")
                    tier_options = [BrainTier.FREE, BrainTier.PAID]
                    tier_idx = (
                        tier_options.index(policy.llm_tier) if policy.llm_tier in tier_options else 0
                    )
                    selected_tier = st.selectbox(
                        "LLM-Tier",
                        options=tier_options,
                        index=tier_idx,
                        format_func=lambda t: _TIER_LABELS.get(str(t.value), str(t.value)),
                        help=(
                            "Free ($0 · Free-Grundsequenz): strikt kostenlose Modelle mit automatischem Failover. "
                            "Paid (Task-Profil `video_metadata`): standardmäßig `Single` für günstige Video-Analyse "
                            "(im Bot-Dashboard auf `Dual-Merge` umschaltbar) inkl. Free-Fallback. "
                            "Budgetlimit wird zentral im Bot-Dashboard unter '💰 Verbrauch' gesteuert."
                        ),
                    )
                else:
                    st.warning(
                        "AI-Brain derzeit nicht erreichbar – bitte AI_BRAIN_KEY & Verbindung prüfen"
                        + (f" ({connect_error})." if connect_error else ".")
                    )

            st.divider()
            st.markdown("**📧 E-Mail (Resend)**")
            if resend_key_status == "own_db":
                resend_placeholder = "Gespeichert — neu eingeben zum Ändern"
            elif resend_key_status == "email_secret":
                resend_placeholder = "Konto-Secret aktiv — eigenen Key eingeben zum Überschreiben"
            elif resend_key_status == "global_secret":
                resend_placeholder = "Standard-Key aktiv — eigenen Key eingeben zum Überschreiben"
            else:
                resend_placeholder = "re_..."

            if resend_key_status == "own_db_unreadable":
                st.warning(
                    "Gespeicherter Resend API-Key konnte nicht entschlüsselt werden "
                    "(OAUTH_ENCRYPTION_KEY prüfen oder Key neu speichern)."
                )
            elif not settings.has_email_configured:
                st.warning(
                    f"Kein Resend API-Key für {current_account.email} hinterlegt – "
                    "E-Mail-Benachrichtigungen sind derzeit inaktiv."
                )

            c_key, c_test = st.columns([3.0, 1.2], vertical_alignment="bottom")
            resend_key_input = c_key.text_input(
                "Resend API-Key",
                value="",
                type="password",
                key=resend_input_key,
                autocomplete="new-password",
                placeholder=resend_placeholder,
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
                allowed_emails_input = st.text_input(
                    "Erlaubte Google-Konten (Allowlist)",
                    value=", ".join(settings.allowed_google_emails),
                    placeholder="konto1@gmail.com, konto2@gmail.com",
                    help=(
                        "Kommagetrennte Liste erlaubter Google-E-Mails (global für alle Konten). "
                        "Leer = Fallback auf ALLOWED_GOOGLE_EMAILS-Secret oder offen."
                    ),
                )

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
                    queued_videos = repository.list_videos(
                        status=VideoQueueStatus.QUEUED,
                        limit=1000,
                        account_id=current_account.account_id,
                    )
                    remaining_in_queue = len(queued_videos)
                    preview_thumb = next(
                        (v.thumbnail_b64 for v in queued_videos if v.thumbnail_b64),
                        None,
                    )
                    if not preview_thumb:
                        uploaded_videos = repository.list_videos(
                            status=VideoQueueStatus.UPLOADED,
                            limit=5,
                            account_id=current_account.account_id,
                        )
                        preview_thumb = next(
                            (v.thumbnail_b64 for v in uploaded_videos if v.thumbnail_b64),
                            None,
                        )
                    ok, msg = EmailNotificationChannel(test_settings).send_test_email(
                        channel_label=current_account.youtube_channel_title or "",
                        remaining_in_queue=remaining_in_queue,
                        thumbnail_b64=preview_thumb,
                    )
                if ok:
                    if clean_new_key:
                        if settings.has_oauth_encryption_configured:
                            repository.save_account_resend_api_key(
                                current_account.account_id,
                                clean_new_key,
                                settings.oauth_encryption_key,
                            )
                            st.session_state.pop(resend_input_key, None)
                            invalidate_app_cache()
                            st.session_state[_SETTINGS_FLASH_KEY] = (
                                "success",
                                f"{msg} Resend API-Key wurde automatisch für {current_account.email} gespeichert.",
                            )
                            st.rerun()
                        else:
                            mail_status.warning(
                                f"{msg} Hinweis: OAUTH_ENCRYPTION_KEY fehlt – Key konnte nicht dauerhaft gespeichert werden."
                            )
                    else:
                        mail_status.success(msg)
                else:
                    mail_status.error(msg)
            return

        if submitted:
            valid_allowlist, allowlist_error = _validate_allowlist_for_save(
                allowed_emails_input,
                current_account.email,
            )
            if allowlist_error:
                mail_status.error(allowlist_error)
                return

            repository.save_runtime_settings(
                {
                    "auto_upload_enabled": "true" if auto_upload_enabled else "false",
                    "daily_upload_time": str(daily_time_str),
                    "schedule_timezone": schedule_timezone,
                    "drive_staging_folder_name": staging_name.strip() or "youtube-upload-bot-staging",
                    "email_provider": "resend",
                    "email_from": email_from.strip() or "YouTube Upload Bot <onboarding@resend.dev>",
                    "notify_on_upload": "true" if notify_upload else "false",
                    "notify_on_error": "true" if notify_error else "false",
                    "notify_on_empty_queue": "true" if notify_empty else "false",
                    "streamlit_app_url": streamlit_url.strip().rstrip("/"),
                    "allowed_google_emails": ",".join(valid_allowlist),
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

            if (
                ai_brain_available
                and policy is not None
                and selected_tier is not None
                and selected_tier != policy.llm_tier
            ):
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
                    mail_status.error(
                        f"AI-Brain-Policy konnte nicht gespeichert werden ({type(exc).__name__})."
                    )
                    return
                invalidate_ai_brain_policy_cache()

            invalidate_app_cache()
            st.session_state[_SETTINGS_FLASH_KEY] = ("success", "Einstellungen gespeichert.")
            st.rerun()


def render_settings_view(
    settings: AppSettings,
    repository: SqlBotRepository,
    current_account: GoogleAccountRecord,
    accounts: list[GoogleAccountRecord],
    *,
    base_settings: AppSettings | None = None,
) -> None:
    _ = base_settings
    flash = st.session_state.pop(_SETTINGS_FLASH_KEY, None)
    if isinstance(flash, tuple) and len(flash) == 2:
        level, msg = flash
        if level == "success":
            st.success(msg)
        else:
            st.error(msg)
    _render_google_accounts_section(settings, repository, current_account, accounts)

    cache_key = repository.cache_identity
    ai_brain_available = (
        is_ai_brain_configured()
        and ai_brain is not None
        and BrainTier is not None
        and AppBrainPolicy is not None
    )
    policy: Any = None
    backend_name = ""
    connect_error = ""
    if ai_brain_available:
        policy, backend_name, connect_error, policy_hit = peek_cached_ai_brain_policy(
            cache_key=cache_key,
        )
        if not policy_hit:
            cold_slot = st.empty()
            cold_slot.markdown(render_page_skeleton_html("settings"), unsafe_allow_html=True)
            try:
                policy, backend_name, connect_error = _fetch_ai_brain_policy(
                    cache_key=cache_key,
                )
                store_cached_ai_brain_policy(
                    policy,
                    backend_name,
                    connect_error,
                    cache_key=cache_key,
                )
            finally:
                cold_slot.empty()

    version_info = (
        peek_cached_ai_brain_version_status(cache_key=cache_key)[0]
        if ai_brain_available
        else None
    )

    _render_runtime_settings_section(
        settings,
        repository,
        current_account,
        ai_brain_available=ai_brain_available,
        policy=policy,
        backend_name=backend_name,
        connect_error=connect_error,
        version_info=version_info,
    )
