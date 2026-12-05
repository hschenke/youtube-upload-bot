"""Unit-Tests für E-Mail-Renderer und Benachrichtigungskanal."""

from __future__ import annotations

from unittest.mock import MagicMock

from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus
from src.domain.models import UploadResult
from src.notifications.email_channel import EmailNotificationChannel
from src.notifications.email_renderer import render_upload_success_email


def _sample_result(title: str = "Peaceful Morning from a Galveston Porch | Texas Coast") -> UploadResult:
    return UploadResult(
        video_id="yt123",
        youtube_url="https://youtu.be/yt123",
        title=title,
        description="Testbeschreibung",
        tags=("travel", "shorts"),
        privacy_status=PrivacyStatus.PUBLIC,
    )


def test_render_upload_success_email_without_redundant_heading() -> None:
    html_body = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=5,
        dashboard_url="https://example.streamlit.app/?view=history",
        channel_label="Drone - Travel - Beach - Music (user@example.com)",
    )

    assert "Neues YouTube-Video hochgeladen" not in html_body
    assert "🎬" not in html_body
    assert "<h2" not in html_body
    assert "<p style='margin-top:0;'><b>Kanal:</b> Drone - Travel - Beach - Music (user@example.com)</p>" in html_body
    assert "<p><b>Titel:</b> Peaceful Morning from a Galveston Porch | Texas Coast</p>" in html_body
    assert "<b>Format:</b> YouTube Short" in html_body
    assert "<b>Sichtbarkeit:</b> public" in html_body
    assert "<b>Verbleibende Videos in der Warteschlange:</b> 5" in html_body
    assert "https://youtu.be/yt123" in html_body
    assert "https://example.streamlit.app/?view=history" in html_body


def test_render_upload_success_email_without_channel_sets_margin_on_title() -> None:
    html_body = render_upload_success_email(
        _sample_result(),
        profile_name="standard",
        remaining_in_queue=0,
    )

    assert "<b>Kanal:</b>" not in html_body
    assert "<p style='margin-top:0;'><b>Titel:</b> Peaceful Morning from a Galveston Porch | Texas Coast</p>" in html_body
    assert "<b>Format:</b> Standard-Video" in html_body


def test_render_upload_success_email_escapes_html() -> None:
    html_body = render_upload_success_email(
        _sample_result(title="<script>alert('xss')</script>"),
        profile_name="shorts",
        remaining_in_queue=1,
        channel_label="<b>Channel</b>",
    )

    assert "<script>" not in html_body
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_body
    assert "&lt;b&gt;Channel&lt;/b&gt;" in html_body


def test_send_upload_success_uses_simplified_subject(monkeypatch) -> None:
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
    assert subject == "New Youtube Upload: Peaceful Morning from a Galveston Porch | Texas Coast"
    assert "🎬" not in subject
    assert "Hochgeladen" not in subject
    assert "[Drone" not in subject
    assert "<b>Kanal:</b> Drone - Travel - Beach - Music (user@example.com)" in html_body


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
    assert subject == f"New Youtube Upload: {'A' * 70}"
