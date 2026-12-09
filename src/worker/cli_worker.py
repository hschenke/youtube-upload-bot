"""Headless CLI-Worker für GitHub Actions Cron und lokale Ausführung (Multi-Account)."""

from __future__ import annotations

import argparse
import logging
import sys

from src.config.settings import AppSettings, load_app_settings
from src.domain.enums import PrivacyStatus, RunStatus, TriggerSource
from src.domain.models import GoogleAccountRecord
from src.notifications.email_channel import EmailNotificationChannel
from src.security.sanitization import mask_email_for_log
from src.security.token_expiry import (
    evaluate_token_expiry,
    format_expiry_timestamp_local,
    format_remaining_duration_de,
    should_send_expiry_reminder,
)
from src.storage.repository import SqlBotRepository, create_repository
from src.worker.pipeline import UploadPipelineService
from src.worker.schedule import is_daily_upload_due


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="youtube-upload-bot",
        description="Synchronisiert Google Drive Staging-Videos, analysiert per Gemini und lädt chronologisch auf YouTube hoch.",
    )
    parser.add_argument(
        "--account-id",
        default="",
        help="Optionales Google-Konto (leer = alle verbundenen Konten).",
    )
    parser.add_argument(
        "--profile",
        default="",
        help="Optionales Profil (leer = chronologische Queue mit automatischer Shorts-Erkennung).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simuliert Auswahl und KI-Metadaten ohne YouTube-Upload und Drive-Löschung.",
    )
    parser.add_argument(
        "--privacy",
        choices=[p.value for p in PrivacyStatus],
        default="",
        help="Überschreibt die Sichtbarkeit (public, unlisted, private).",
    )
    parser.add_argument(
        "--max-uploads",
        type=int,
        default=0,
        help="Überschreibt das maximale Upload-Limit in diesem Lauf.",
    )
    parser.add_argument(
        "--video-id",
        default="",
        help="Optional nur ein bestimmtes Video aus der Queue verarbeiten.",
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="Synchronisiert nur den Google Drive Staging-Ordner in die Datenbank.",
    )
    parser.add_argument(
        "--check-due",
        action="store_true",
        help="Prüft nur anhand der DB-Zeitplan-Settings, ob heute ein Auto-Upload fällig ist.",
    )
    parser.add_argument(
        "--respect-schedule",
        action="store_true",
        help="Führt den Upload nur aus, wenn der konfigurierte Tageszeitplan heute fällig ist.",
    )
    parser.add_argument(
        "--trigger-source",
        choices=[t.value for t in TriggerSource],
        default=TriggerSource.CLI.value,
        help="Herkunft des Laufs für das Audit-Protokoll.",
    )
    return parser


def _resolve_target_accounts(
    repository: SqlBotRepository,
    settings: AppSettings,
    explicit_account_id: str,
) -> list[GoogleAccountRecord | None]:
    clean_id = (explicit_account_id or "").strip()
    if clean_id:
        acc = repository.get_google_account(clean_id)
        if acc is None:
            logging.error("Angegebenes Google-Konto '%s' wurde nicht gefunden.", clean_id)
            return []
        return [acc]

    accounts = repository.list_google_accounts()
    if accounts:
        return list(accounts)
    if settings.google_refresh_token:
        return [None]
    return []


def _format_account_channel_label(account: GoogleAccountRecord) -> str:
    title = (account.youtube_channel_title or "").strip()
    if title:
        return f"{title} ({account.email})"
    return account.email


def _check_and_notify_expiring_tokens(
    targets: list[GoogleAccountRecord | None],
    base_settings: AppSettings,
    repository: SqlBotRepository,
) -> int:
    """Prüft alle verbundenen Konten auf ablaufende Refresh Tokens und versendet Erinnerungen."""
    sent_count = 0
    for account in targets:
        if account is None:
            continue
        try:
            status = evaluate_token_expiry(account)
            if not should_send_expiry_reminder(account, status) or status.expires_at_utc is None:
                continue

            acct_settings = repository.load_runtime_settings(
                base_settings,
                account_id=account.account_id,
            )
            expires_display = format_expiry_timestamp_local(
                status.expires_at_utc,
                acct_settings.schedule_timezone,
            )
            remaining_label = format_remaining_duration_de(status.remaining_seconds or 0)
            sent = EmailNotificationChannel(acct_settings).send_token_expiry_reminder(
                channel_label=_format_account_channel_label(account),
                account_email=account.email,
                expires_at_display=expires_display,
                remaining_label=remaining_label,
                is_expired=status.is_expired,
                is_urgent=status.is_urgent,
            )
            if sent:
                repository.mark_token_expiry_notified(account.account_id, status.stage)
                sent_count += 1
                logging.info(
                    "Token-Ablauf-Erinnerung (%s) für %s versendet.",
                    status.stage,
                    mask_email_for_log(account.email),
                )
        except Exception as exc:
            logging.warning(
                "Token-Ablaufprüfung für Konto '%s' fehlgeschlagen (%s).",
                account.account_id,
                type(exc).__name__,
            )
    return sent_count


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = build_arg_parser().parse_args(argv)
    base_settings = load_app_settings()
    repository = create_repository(base_settings)

    try:
        targets = _resolve_target_accounts(repository, base_settings, args.account_id)

        if args.check_due:
            _check_and_notify_expiring_tokens(targets, base_settings, repository)
            any_due = False
            for account in targets:
                acct_id = account.account_id if account is not None else ""
                acct_label = account.email if account is not None else "default"
                acct_settings = repository.load_runtime_settings(
                    base_settings,
                    account_id=acct_id or None,
                )
                has_queued = bool(
                    repository.list_queued_chronological(limit=1, account_id=acct_id or None)
                )
                due, _, reason = is_daily_upload_due(
                    acct_settings,
                    has_queued_videos=has_queued,
                )
                logging.info("Zeitplan-Prüfung (%s): %s", acct_label, reason)
                if due:
                    any_due = True
            print(f"due={'true' if any_due else 'false'}")
            return 0

        if not targets:
            logging.warning("Keine verbundenen Google-Konten gefunden.")
            return 0

        if not args.dry_run:
            _check_and_notify_expiring_tokens(targets, base_settings, repository)

        any_failed = False
        privacy_override = PrivacyStatus(args.privacy) if args.privacy else None

        for account in targets:
            acct_id = account.account_id if account is not None else ""
            acct_label = account.email if account is not None else "default"
            acct_settings = repository.load_runtime_settings(
                base_settings,
                account_id=acct_id or None,
            )

            has_queued = bool(
                repository.list_queued_chronological(limit=1, account_id=acct_id or None)
            )
            due, today_local, reason = is_daily_upload_due(
                acct_settings,
                has_queued_videos=has_queued,
            )
            if args.respect_schedule and not due:
                logging.info("Auto-Upload übersprungen für %s (%s).", acct_label, reason)
                continue

            pipeline = UploadPipelineService(
                acct_settings,
                repository,
                account_id=acct_id or None,
            )
            if args.sync_only:
                scanned, missing = pipeline.sync_drive_queue()
                logging.info(
                    "Drive-Sync (%s): %d Dateien gescannt, %d fehlende übersprungen.",
                    acct_label,
                    scanned,
                    missing,
                )
                continue

            run_record = pipeline.run_scheduled_upload(
                profile_name=args.profile,
                dry_run=args.dry_run,
                privacy_override=privacy_override,
                max_uploads_override=args.max_uploads if args.max_uploads > 0 else None,
                video_id=args.video_id,
                trigger_source=TriggerSource(args.trigger_source),
            )
            if args.respect_schedule and not args.dry_run:
                if run_record.uploaded_count > 0:
                    repository.set_account_setting(acct_id, "last_auto_upload_date", today_local)
                elif run_record.status == RunStatus.EMPTY:
                    repository.set_account_setting(acct_id, "last_empty_notice_date", today_local)

            logging.info(
                "Run %s [%s] (%s): %s",
                run_record.run_id,
                acct_label,
                run_record.status.value,
                run_record.summary_message,
            )
            if run_record.status == RunStatus.FAILED:
                any_failed = True

        return 1 if any_failed else 0
    finally:
        repository.close()


if __name__ == "__main__":
    sys.exit(main())
