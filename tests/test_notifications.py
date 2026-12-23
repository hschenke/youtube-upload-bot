"""Unit-Tests für E-Mail-Renderer und Benachrichtigungskanal."""

from __future__ import annotations

import base64
from email import message_from_string
from types import SimpleNamespace
from unittest.mock import MagicMock

from src.config.constants import MAX_THUMBNAIL_BYTES
from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus
from src.domain.models import UploadResult
from src.notifications.email_channel import EmailNotificationChannel
from src.notifications.email_renderer import (
    build_dashboard_settings_url,
    render_empty_queue_email,
    render_run_error_email,
    render_token_expiry_reminder_email,
    render_upload_success_email,
)
from src.notifications.inline_image import UPLOAD_THUMBNAIL_CID, build_inline_thumbnail

_SAMPLE_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\xff\xd9").decode("ascii")
_SAMPLE_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR").decode("ascii")
_SAMPLE_WEBP_B64 = base64.b64encode(b"RIFF\x18\x00\x00\x00WEBPVP8 ").decode("ascii")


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


def test_build_inline_thumbnail_validates_formats_and_limits() -> None:
    jpeg = build_inline_thumbnail(_SAMPLE_JPEG_B64)
    assert jpeg is not None
    assert jpeg.content_type == "image/jpeg"
    assert jpeg.filename == "thumbnail.jpg"
    assert jpeg.content_id == UPLOAD_THUMBNAIL_CID
    assert jpeg.to_resend_attachment() == {
        "filename": "thumbnail.jpg",
        "content": _SAMPLE_JPEG_B64,
        "content_type": "image/jpeg",
        "content_id": UPLOAD_THUMBNAIL_CID,
    }

    png = build_inline_thumbnail(f"  {_SAMPLE_PNG_B64}\n", content_id="custom_cid.1")
    assert png is not None
    assert png.content_type == "image/png"
    assert png.filename == "thumbnail.png"
    assert png.content_id == "custom_cid.1"

    webp = build_inline_thumbnail(_SAMPLE_WEBP_B64)
    assert webp is not None
    assert webp.content_type == "image/webp"
    assert webp.filename == "thumbnail.webp"

    assert build_inline_thumbnail("") is None
    assert build_inline_thumbnail(None) is None
    assert build_inline_thumbnail("not-valid-base64!!!") is None
    assert build_inline_thumbnail(base64.b64encode(b"<svg></svg>").decode("ascii")) is None
    assert build_inline_thumbnail(_SAMPLE_JPEG_B64, content_id="bad<cid>") is None
    oversized = base64.b64encode(b"\xff\xd8\xff" + b"x" * MAX_THUMBNAIL_BYTES).decode("ascii")
    assert build_inline_thumbnail(oversized) is None


def test_render_upload_success_email_with_short_and_standard_thumbnails() -> None:
    short_html = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=12,
        dashboard_url="https://example.streamlit.app/?view=history",
        channel_label="Drone - Travel (user@example.com)",
        thumbnail_cid=UPLOAD_THUMBNAIL_CID,
    )
    assert f"<img src='cid:{UPLOAD_THUMBNAIL_CID}'" in short_html
    assert "width='116'" in short_html
    assert "<a href='https://youtu.be/yt123' style='display:block;text-decoration:none;'><img" in short_html
    assert "YouTube Short · Noch 12 in Queue · Drone - Travel" in short_html
    assert "data:image" not in short_html

    std_html = render_upload_success_email(
        _sample_result(),
        profile_name="standard",
        remaining_in_queue=5,
        thumbnail_cid=UPLOAD_THUMBNAIL_CID,
    )
    assert f"<img src='cid:{UPLOAD_THUMBNAIL_CID}'" in std_html
    assert "width='240'" in std_html

    no_thumb_html = render_upload_success_email(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=5,
        thumbnail_cid="invalid<id>",
    )
    assert "<img" not in no_thumb_html
    assert "cid:" not in no_thumb_html


def test_send_upload_success_attaches_inline_thumbnail_via_resend(monkeypatch) -> None:
    captured: list[dict] = []

    def _fake_post(url: str, headers: dict, json: dict, timeout: float):
        captured.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {"id": "mail_1"})

    monkeypatch.setattr("src.notifications.email_channel.requests.post", _fake_post)
    settings = AppSettings(
        email_provider="resend",
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        notify_on_upload=True,
    )
    channel = EmailNotificationChannel(settings)

    assert channel.send_upload_success(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=7,
        channel_label="My Channel (owner@example.com)",
        thumbnail_b64=_SAMPLE_JPEG_B64,
    )
    assert len(captured) == 1
    payload = captured[0]
    assert f"cid:{UPLOAD_THUMBNAIL_CID}" in payload["html"]
    assert payload["attachments"] == [
        {
            "filename": "thumbnail.jpg",
            "content": _SAMPLE_JPEG_B64,
            "content_type": "image/jpeg",
            "content_id": UPLOAD_THUMBNAIL_CID,
        }
    ]

    # Without valid thumbnail: no attachments key and no broken cid image
    assert channel.send_upload_success(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=7,
        thumbnail_b64="invalid",
    )
    assert "attachments" not in captured[1]
    assert "cid:" not in captured[1]["html"]


def test_send_upload_success_attaches_inline_thumbnail_via_smtp(monkeypatch) -> None:
    raw_messages: list[str] = []

    class _FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            pass

        def __enter__(self) -> _FakeSMTP:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def starttls(self) -> None:
            return None

        def login(self, user: str, password: str) -> None:
            return None

        def sendmail(self, sender: str, recipients: list[str], msg: str) -> None:
            raw_messages.append(msg)

    monkeypatch.setattr("src.notifications.email_channel.smtplib.SMTP", _FakeSMTP)
    settings = AppSettings(
        email_provider="smtp",
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="bot",
        smtp_pass="secret",
        email_from="bot@example.com",
        email_to="recipient@example.com",
        notify_on_upload=True,
    )
    channel = EmailNotificationChannel(settings)
    assert channel.send_upload_success(
        _sample_result(),
        profile_name="shorts",
        remaining_in_queue=4,
        thumbnail_b64=_SAMPLE_JPEG_B64,
    )
    assert len(raw_messages) == 1
    parsed = message_from_string(raw_messages[0])
    assert parsed.get_content_type() == "multipart/related"
    parts = list(parsed.walk())
    img_parts = [p for p in parts if p.get_content_type() == "image/jpeg"]
    assert len(img_parts) == 1
    assert img_parts[0]["Content-ID"] == f"<{UPLOAD_THUMBNAIL_CID}>"
    assert "inline" in str(img_parts[0]["Content-Disposition"])


def test_send_test_email_forwards_inline_thumbnail(monkeypatch) -> None:
    captured: list[dict] = []

    def _fake_post(url: str, headers: dict, json: dict, timeout: float):
        captured.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {"id": "mail_test"})

    monkeypatch.setattr("src.notifications.email_channel.requests.post", _fake_post)
    settings = AppSettings(
        email_provider="resend",
        resend_api_key="re_test_123",
        email_to="recipient@example.com",
        streamlit_app_url="https://example.streamlit.app",
    )
    ok, _ = EmailNotificationChannel(settings).send_test_email(
        channel_label="Drone - Travel",
        remaining_in_queue=2,
        thumbnail_b64=_SAMPLE_JPEG_B64,
    )
    assert ok is True
    assert captured[0]["attachments"][0]["content_id"] == UPLOAD_THUMBNAIL_CID
    assert f"cid:{UPLOAD_THUMBNAIL_CID}" in captured[0]["html"]


def test_harmonized_empty_and_error_emails_use_shared_card_shell() -> None:
    empty_html = render_empty_queue_email(
        "auto",
        dashboard_url="https://example.streamlit.app",
        channel_label="My Channel",
    )
    assert "<!DOCTYPE html>" in empty_html
    assert "Warteschlange ist leer" in empty_html
    assert "YouTube Upload Bot" in empty_html

    from src.domain.models import UploadRunRecord

    err_html = render_run_error_email(
        UploadRunRecord(run_id="run_42", started_at="2026-12-23T10:00:00Z", profile_name="auto"),
        "Quota exceeded",
        channel_label="My Channel",
        dashboard_url="https://example.streamlit.app?view=history",
    )
    assert "<!DOCTYPE html>" in err_html
    assert "Quota exceeded" in err_html
    assert "run_42" in err_html
