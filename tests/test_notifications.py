"""Unit-Tests für E-Mail-Renderer und Benachrichtigungskanal."""

from __future__ import annotations

from unittest.mock import MagicMock

from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus
from src.domain.models import UploadResult
from src.notifications.email_channel import EmailNotificationChannel
from src.notifications.email_renderer import (
    build_dashboard_settings_url,
    render_token_expiry_reminder_email,
    render_upload_success_email,
)


def _sample_result(title: str = "Peaceful Morning from a Galveston Porch | Texas Coast") -> UploadResult:
    return UploadResult(
        video_id="yt123",
        youtube_url="https://youtu.be/yt123",
        title=title,
        description="Testbeschreibung",
        tags=("travel", "shorts"),
        privacy_status=PrivacyStatus.PUBLIC,
    )


def test_render_upload_success_email_modern_card_and_stripped_email() -> None:
    html_body = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=19,
        dashboard_url="https://example.streamlit.app/?view=history",
        channel_label="Drone - Travel - Beach - Music (user@example.com)",
    )

    assert "Neues YouTube-Video hochgeladen" not in html_body
    assert "🎬" not in html_body
    assert "<h2" not in html_body
    assert "Drone - Travel - Beach - Music" in html_body
    assert "user@example.com" not in html_body
    assert "Sichtbarkeit" not in html_body
    assert "public" not in html_body
    assert "Verbleibende Videos in der Warteschlange" not in html_body
    assert "Noch in Queue: <strong style='color:#ffffff;'>19</strong>" in html_body
    assert "⚠️" not in html_body
    assert "YouTube Short" in html_body
    assert "Peaceful Morning from a Galveston Porch | Texas Coast" in html_body
    assert "https://youtu.be/yt123" in html_body
    assert "https://example.streamlit.app/?view=history" in html_body

    yt_idx = html_body.index("Auf YouTube ansehen")
    dash_idx = html_body.index("Dashboard öffnen →")
    assert dash_idx > yt_idx
    assert "<div><a href='https://youtu.be/yt123'" in html_body
    assert "<div style='margin-top:12px;'><a href='https://example.streamlit.app/?view=history'" in html_body


def test_render_upload_success_email_omits_bare_email_channel_label() -> None:
    html_body = render_upload_success_email(
        _sample_result(),
        profile_name="standard",
        remaining_in_queue=0,
        channel_label="user@example.com",
    )

    assert "user@example.com" not in html_body
    assert "Standard-Video" in html_body
    assert "Noch in Queue: <strong style='color:#ff7b72;'>0</strong>" in html_body
    assert "Queue ist jetzt leer" in html_body
    assert "Dashboard öffnen →" not in html_body


def test_render_upload_success_email_low_queue_warnings() -> None:
    one_left = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=1,
    )
    assert "Noch in Queue: <strong style='color:#f2cc60;'>1</strong>" in one_left
    assert "⚠️ Nur noch 1 Video in der Queue – bald neue Videos nachlegen." in one_left

    three_left = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=3,
    )
    assert "Noch in Queue: <strong style='color:#f2cc60;'>3</strong>" in three_left
    assert "⚠️ Queue wird bald leer – rechtzeitig neue Videos nachlegen." in three_left

    four_left = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=4,
    )
    assert "Noch in Queue: <strong style='color:#ffffff;'>4</strong>" in four_left
    assert "⚠️" not in four_left


def test_render_upload_success_email_escapes_html() -> None:
    html_body = render_upload_success_email(
        _sample_result(title="<script>alert('xss')</script>"),
        profile_name="shorts",
        remaining_in_queue=1,
        channel_label="<b>Channel</b> (user@example.com)",
    )

    assert "<script>" not in html_body
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_body
    assert "&lt;b&gt;Channel&lt;/b&gt;" in html_body
    assert "user@example.com" not in html_body


def test_send_upload_success_uses_bracketed_subject(monkeypatch) -> None:
    settings = AppSettings(
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        notify_on_upload=True,
    )
    channel = EmailNotificationChannel(settings)
    send_mock = MagicMock(return_value=True)
    monkeypatch.setattr(channel, "_send", send_mock)

    sent = channel.send_upload_success(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=5,
        channel_label="Drone - Travel - Beach - Music (user@example.com)",
    )

    assert sent is True
    subject, html_body = send_mock.call_args.args
    assert subject == "[Youtube Upload] Peaceful Morning from a Galveston Porch | Texas Coast"
    assert "🎬" not in subject
    assert "Hochgeladen" not in subject
    assert "Drone - Travel - Beach - Music" in html_body
    assert "user@example.com" not in html_body


def test_send_upload_success_truncates_title_to_70_chars(monkeypatch) -> None:
    settings = AppSettings(
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        notify_on_upload=True,
    )
    channel = EmailNotificationChannel(settings)
    send_mock = MagicMock(return_value=True)
    monkeypatch.setattr(channel, "_send", send_mock)
    long_title = "A" * 90

    channel.send_upload_success(
        _sample_result(title=long_title),
        profile_name="shorts",
        remaining_in_queue=2,
        channel_label="My Channel",
    )

    subject, _ = send_mock.call_args.args
    assert subject == f"[Youtube Upload] {'A' * 70}"


def test_send_test_email_uses_upload_notification_template(monkeypatch) -> None:
    settings = AppSettings(
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        streamlit_app_url="https://example.streamlit.app",
    )
    channel = EmailNotificationChannel(settings)
    deliver_mock = MagicMock(return_value=(True, ""))
    monkeypatch.setattr(channel, "_deliver_with_detail", deliver_mock)

    ok, detail = channel.send_test_email(
        channel_label="Drone - Travel (user@example.com)",
        remaining_in_queue=2,
    )

    assert ok is True
    assert "recipient@example.com" in detail
    recipient, subject, html_body = deliver_mock.call_args.args
    assert recipient == "recipient@example.com"
    assert subject.startswith("[Youtube Upload] ")
    assert "E-Mail-Test erfolgreich" not in html_body
    assert "Drone - Travel" in html_body
    assert "user@example.com" not in html_body
    assert "YouTube Short" in html_body
    assert "Noch in Queue: <strong style='color:#f2cc60;'>2</strong>" in html_body
    assert "Auf YouTube ansehen" in html_body
    assert "Dashboard öffnen →" in html_body


def test_render_and_send_token_expiry_reminder_email(monkeypatch) -> None:
    assert (
        build_dashboard_settings_url("https://example.streamlit.app")
        == "https://example.streamlit.app?view=settings"
    )

    warning_html = render_token_expiry_reminder_email(
        channel_label="Drone <Travel>",
        account_email="user@example.com",
        expires_at_display="Mi, 16.12.2026 - 12:00",
        remaining_label="ca. 1 Tag 12 Std.",
        is_expired=False,
        is_urgent=False,
        dashboard_url="https://example.streamlit.app?view=settings",
    )
    assert "&lt;Travel&gt;" in warning_html
    assert "ca. 1 Tag 12 Std." in warning_html
    assert "Jetzt im Dashboard neu anmelden" in warning_html
    assert "Testing" in warning_html

    expired_html = render_token_expiry_reminder_email(
        channel_label="My Channel",
        account_email="user@example.com",
        expires_at_display="Mi, 16.12.2026 - 12:00",
        remaining_label="abgelaufen",
        is_expired=True,
        is_urgent=False,
    )
    assert "Google-Anmeldung abgelaufen" in expired_html

    settings = AppSettings(
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        notify_on_error=True,
        streamlit_app_url="https://example.streamlit.app",
    )
    channel = EmailNotificationChannel(settings)
    send_mock = MagicMock(return_value=True)
    monkeypatch.setattr(channel, "_send", send_mock)

    ok = channel.send_token_expiry_reminder(
        channel_label="Drone (user@example.com)",
        account_email="user@example.com",
        expires_at_display="Mi, 16.12.2026 - 12:00",
        remaining_label="ca. 5 Std.",
        is_expired=False,
        is_urgent=True,
    )
    assert ok is True
    subject, body = send_mock.call_args.args
    assert "Dringend" in subject
    assert "ca. 5 Std." in body
    assert "https://example.streamlit.app?view=settings" in body
