"""Tests für Photos Picker, Drive Staging, YouTube Uploader, Gemini AI & Notifications."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from src.ai.metadata_generator import (
    AIBrainVideoMetadataGenerator,
    BrainError,
    GeminiVideoMetadataGenerator,
    TemplateVideoMetadataGenerator,
    compose_final_metadata,
)
from src.config.settings import AppSettings
from src.domain.enums import PrivacyStatus, VideoOrientation
from src.domain.exceptions import InputValidationError
from src.domain.models import PickedVideoItem, UploadProfile, UploadResult, VideoQueueItem
from src.domain.schemas import GeneratedVideoMetadata
from src.integrations.drive_staging import GoogleDriveStagingClient
from src.integrations.photos_picker import GooglePhotosPickerClient
from src.integrations.youtube_uploader import YouTubeUploaderClient
from src.notifications.email_channel import EmailNotificationChannel


class _FakeCreds:
    def get_access_token(self) -> str:
        return "fake-access-token"

    def get_credentials(self) -> object:
        return object()


def test_photos_picker_session_pagination_and_download(tmp_path: Path) -> None:
    calls: list[str] = []

    class FakeSession(requests.Session):
        def post(self, url: str, **kwargs: object) -> object:
            calls.append(f"POST {url}")
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "id": "sess_1",
                    "pickerUri": "https://photos.google.com/picker/sess_1",
                    "mediaItemsSet": False,
                    "pollingConfig": {"pollInterval": "5s"},
                },
            )

        def get(self, url: str, **kwargs: object) -> object:
            calls.append(f"GET {url}")
            if url.endswith("/sessions/sess_1"):
                # Realistische Google-Antwort: GET /v1/sessions/{id} liefert kein pickerUri
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "id": "sess_1",
                        "mediaItemsSet": True,
                        "pollingConfig": {"pollInterval": "3s"},
                    },
                )
            if url.endswith("/mediaItems"):
                params = kwargs.get("params") or {}
                if not params.get("pageToken"):
                    return SimpleNamespace(
                        status_code=200,
                        json=lambda: {
                            "mediaItems": [
                                {"id": "p1", "type": "PHOTO", "mediaFile": {"baseUrl": "https://lh3.googleusercontent.com/p1"}},
                                {
                                    "id": "v1",
                                    "type": "VIDEO",
                                    "createTime": "2026-09-01T10:00:00Z",
                                    "mediaFile": {
                                        "baseUrl": "https://lh3.googleusercontent.com/v1",
                                        "mimeType": "video/mp4",
                                        "filename": "clip.mp4",
                                        "mediaFileMetadata": {
                                            "width": 1080,
                                            "height": 1920,
                                            "videoMetadata": {"fps": 60},
                                        },
                                    },
                                },
                            ],
                            "nextPageToken": "page2",
                        },
                    )
                return SimpleNamespace(status_code=200, json=lambda: {"mediaItems": []})

            return SimpleNamespace(
                status_code=200,
                iter_content=lambda chunk_size=1024: [b"video-bytes"],
                __enter__=lambda self=None: self,
                __exit__=lambda *a: None,
            )

    picker = GooglePhotosPickerClient(_FakeCreds(), session=FakeSession())  # type: ignore[arg-type]
    sess = picker.create_session(max_item_count=10)
    assert sess.session_id == "sess_1"
    assert sess.poll_interval_seconds == 5.0
    assert sess.autoclose_picker_uri == "https://photos.google.com/picker/sess_1/autoclose"

    polled = picker.get_session("sess_1")
    assert polled.session_id == "sess_1"
    assert polled.media_items_set is True
    assert polled.picker_uri == ""

    selection = picker.list_selection("sess_1")
    assert selection.total_picked_count == 2
    assert selection.ignored_non_video_count == 1
    assert len(selection.videos) == 1
    assert selection.videos[0].media_id == "v1"
    assert selection.videos[0].fps == 60.0
    assert selection.videos[0].width == 1080
    assert selection.videos[0].height == 1920

    items = picker.list_video_items("sess_1")
    assert len(items) == 1

    bad_item = PickedVideoItem(
        media_id="bad",
        filename="evil.mp4",
        mime_type="video/mp4",
        base_url="https://evil.example.com/v1",
    )
    with pytest.raises(InputValidationError):
        picker.download_video_to_path(bad_item, tmp_path)


def test_drive_staging_list_and_trash() -> None:
    trashed_ids: list[str] = []

    class FakeFilesResource:
        def list(self, **kwargs: object) -> object:
            return SimpleNamespace(
                execute=lambda: {
                    "files": [
                        {
                            "id": "drv_9",
                            "name": "short.mp4",
                            "mimeType": "video/mp4",
                            "size": "42000",
                            "createdTime": "2026-10-10T10:00:00Z",
                            "webViewLink": "https://drive.google.com/file/d/drv_9/view",
                            "thumbnailLink": "https://lh3.googleusercontent.com/thumb9",
                            "videoMediaMetadata": {"width": 1080, "height": 1920, "durationMillis": "15000"},
                            "appProperties": {"photos_media_id": "pho_9"},
                        }
                    ]
                }
            )

        def update(self, fileId: str, body: dict, fields: str) -> object:  # noqa: N803
            trashed_ids.append(fileId)
            return SimpleNamespace(execute=lambda: {"id": fileId, "trashed": body["trashed"]})

    fake_service = SimpleNamespace(files=lambda: FakeFilesResource())
    drive = GoogleDriveStagingClient(_FakeCreds(), folder_id="folder_1", service=fake_service)  # type: ignore[arg-type]
    videos = drive.list_staged_videos()
    assert len(videos) == 1
    assert videos[0].duration_seconds == 15.0
    assert videos[0].photos_media_id == "pho_9"
    assert videos[0].web_view_link == "https://drive.google.com/file/d/drv_9/view"
    assert videos[0].thumbnail_link == "https://lh3.googleusercontent.com/thumb9"

    drive.trash_file("drv_9")
    assert trashed_ids == ["drv_9"]


def test_youtube_uploader_resumable_insert(tmp_path: Path) -> None:
    video_file = tmp_path / "short.mp4"
    video_file.write_bytes(b"0000")

    captured_body: dict = {}

    class FakeInsertReq:
        def next_chunk(self) -> tuple[object, dict]:
            return None, {"id": "yt_abc123"}

    class FakeVideosResource:
        def insert(self, part: str, body: dict, media_body: object) -> FakeInsertReq:
            captured_body.update(body)
            return FakeInsertReq()

    fake_service = SimpleNamespace(videos=lambda: FakeVideosResource())
    uploader = YouTubeUploaderClient(_FakeCreds(), service=fake_service)  # type: ignore[arg-type]
    meta = GeneratedVideoMetadata(
        title="Morning Coffee <wow>",
        description="Fresh espresso pour #Shorts",
        hashtags=["#Shorts", "#Coffee"],
        tags=["shorts", "coffee"],
    )
    res = uploader.upload_video(video_file, metadata=meta, privacy_status=PrivacyStatus.PUBLIC, is_short=True)
    assert res.video_id == "yt_abc123"
    assert res.youtube_url == "https://youtube.com/shorts/yt_abc123"
    assert "<" not in captured_body["snippet"]["title"]
    assert captured_body["status"]["selfDeclaredMadeForKids"] is False


def test_gemini_generator_uploads_calls_interactions_and_deletes_in_finally(tmp_path: Path) -> None:
    video_file = tmp_path / "clip.mp4"
    video_file.write_bytes(b"fake-mp4")
    deleted_names: list[str] = []
    used_models: list[str] = []

    class FakeFiles:
        def upload(self, file: str, config: dict) -> object:
            return SimpleNamespace(name="files/temp123", uri="https://generativelanguage.googleapis.com/v1beta/files/temp123", state="ACTIVE", mime_type="video/mp4")

        def get(self, name: str) -> object:
            return SimpleNamespace(name=name, uri="https://generativelanguage.googleapis.com/v1beta/files/temp123", state="ACTIVE", mime_type="video/mp4")

        def delete(self, name: str) -> None:
            deleted_names.append(name)

    captured_prompts: list[str] = []

    class FakeInteractions:
        def create(self, **kwargs: object) -> object:
            used_models.append(str(kwargs["model"]))
            for part in kwargs.get("input") or []:  # type: ignore[attr-defined]
                if isinstance(part, dict) and part.get("type") == "text":
                    captured_prompts.append(str(part.get("text") or ""))
            payload = {
                "title": "Sunset Walk in Berlin",
                "description": "Evening light over the river in Berlin.",
                "hashtags": ["#Berlin", "#Sunset"],
                "tags": ["berlin", "sunset"],
            }
            return SimpleNamespace(output_text=json.dumps(payload))

    fake_client = SimpleNamespace(files=FakeFiles(), interactions=FakeInteractions())
    settings = AppSettings(gemini_api_key="fake-key", gemini_model="gemini-3.8-flash")
    gen = GeminiVideoMetadataGenerator(settings, client=fake_client)  # type: ignore[arg-type]

    profile = UploadProfile(
        name="shorts",
        display_name="Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
        description_footer="Follow for daily clips!",
    )
    video = VideoQueueItem(
        id="v1",
        drive_file_id="d1",
        filename="IMG_1234.MP4",
        location_name="Berlin, Germany",
    )

    meta = gen.generate(video_file, video, profile)
    assert used_models == ["gemini-3.8-flash"]
    assert deleted_names == ["files/temp123"]
    assert "Filming location: Berlin, Germany" in captured_prompts[0]
    assert "#Shorts" in meta.hashtags
    assert "Follow for daily clips!" in meta.description

    fallback = TemplateVideoMetadataGenerator().generate(video_file, video, profile)
    assert "Berlin, Germany" in fallback.title
    assert "Filmed in Berlin, Germany." in fallback.description
    assert "#Shorts" in fallback.hashtags

    overridden = compose_final_metadata(
        meta,
        profile,
        VideoQueueItem(
            id="v2",
            drive_file_id="d2",
            filename="a.mp4",
            title_override="Manual Title",
            description_override="Manual Desc",
            hashtags_override=("#Custom",),
        ),
    )
    assert overridden.title == "Manual Title"
    assert "#Shorts" in overridden.hashtags
    assert "#Custom" in overridden.hashtags


def test_email_notifications_resend_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_payloads: list[dict] = []

    def fake_post(url: str, headers: dict, json: dict, timeout: float) -> object:
        sent_payloads.append(json)
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr("src.notifications.email_channel.requests.post", fake_post)
    settings = AppSettings(
        email_provider="resend",
        resend_api_key="re_test_key",
        email_to="holger@example.com",
        streamlit_app_url="https://ytbot.streamlit.app",
    )
    channel = EmailNotificationChannel(settings)
    res = UploadResult(
        video_id="yt_1",
        youtube_url="https://youtube.com/shorts/yt_1",
        title="Nice <Clip>",
        description="Desc",
        tags=("shorts",),
        privacy_status=PrivacyStatus.PUBLIC,
    )
    assert channel.send_upload_success(
        res,
        profile_name="shorts",
        remaining_in_queue=4,
        channel_label="Helen and Holli (helen@example.com)",
    )
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["subject"] == "[Youtube Upload] Nice <Clip>"
    assert "Nice &lt;Clip&gt;" in sent_payloads[0]["html"]
    assert "Helen and Holli" in sent_payloads[0]["html"]
    assert "helen@example.com" not in sent_payloads[0]["html"]
    assert "YouTube Short" in sent_payloads[0]["html"]
    assert "https://youtube.com/shorts/yt_1" in sent_payloads[0]["html"]
    assert "https://ytbot.streamlit.app?view=history" in sent_payloads[0]["html"]
    assert "token=" not in sent_payloads[0]["html"]

    # Leer-Queue-Mail nennt Kanal klar (nie 'auto') und verlinkt direkt auf die Queue-Startseite
    assert channel.send_empty_queue_notice(
        "auto",
        channel_label="Drone - Travel (holli@example.com)",
    )
    empty_mail = sent_payloads[-1]
    assert "Drone - Travel (holli@example.com)" in empty_mail["subject"]
    assert "Drone - Travel (holli@example.com)" in empty_mail["html"]
    assert "Für <b>auto</b>" not in empty_mail["html"]
    assert "https://ytbot.streamlit.app'" in empty_mail["html"]
    assert "?view=history" not in empty_mail["html"]

    # Test-E-Mail gibt bei Resend HTTP 403 die verständliche API-Fehlermeldung ohne Key-Leak zurück
    monkeypatch.setattr(
        "src.notifications.email_channel.requests.post",
        lambda *args, **kwargs: SimpleNamespace(
            status_code=403,
            json=lambda: {"message": "You can only send testing emails to your own email address."},
        ),
    )
    ok, detail = channel.send_test_email()
    assert ok is False
    assert "Resend HTTP 403" in detail
    assert "your own email address" in detail
    assert "re_test_key" not in detail


def test_email_channel_logs_warning_when_resend_key_missing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = AppSettings(
        email_provider="resend",
        resend_api_key="",
        email_to="helen.and.holli@gmail.com",
        notify_on_upload=True,
    )
    channel = EmailNotificationChannel(settings)
    with caplog.at_level("WARNING", logger="src.notifications.email_channel"):
        sent = channel.send_empty_queue_notice("auto", channel_label="Helen Holli")

    assert sent is False
    assert any(
        "he***@gmail.com" in rec.message and "RESEND" in rec.message and rec.levelname == "WARNING"
        for rec in caplog.records
    )
    assert all("helen.and.holli@gmail.com" not in rec.message for rec in caplog.records)


def test_ai_brain_video_metadata_generator_calls_analyze_video_structured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_file = tmp_path / "short_clip.mp4"
    video_file.write_bytes(b"fake-short-mp4")

    connect_calls: list[dict[str, object]] = []
    analyze_calls: list[dict[str, object]] = []

    class _FakeBrain:
        def __enter__(self) -> _FakeBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier="paid")

        def list_access_logs(self, *, limit: int = 5, caller_app: str = "") -> list[object]:
            return [
                SimpleNamespace(
                    action="analyze_video_structured",
                    status="Success",
                    tier="paid",
                    budget_mode="paid",
                    input_tokens=4200,
                    output_tokens=510,
                    estimated_cost_usd=0.010125,
                )
            ]

        def analyze_video_structured(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            *,
            mime_type: str = "video/mp4",
            tier: str = "free",
            system_instruction: str = "",
        ) -> tuple[GeneratedVideoMetadata, str]:
            analyze_calls.append(
                {
                    "video_path": video_path,
                    "prompt": prompt,
                    "schema_cls": schema_cls,
                    "mime_type": mime_type,
                    "tier": tier,
                    "system_instruction": system_instruction,
                }
            )
            return (
                GeneratedVideoMetadata(
                    title="Waves at Sunset Beach",
                    description="Golden hour waves rolling along the shore.",
                    hashtags=["#Sunset", "#Beach"],
                    tags=["sunset", "beach"],
                ),
                "gemini-3.8-flash",
            )

    def _fake_connect(*, caller: str = "", **kwargs: object) -> _FakeBrain:
        connect_calls.append({"caller": caller, **kwargs})
        return _FakeBrain()

    monkeypatch.setattr("src.ai.metadata_generator.ai_brain.connect", _fake_connect)

    gen = AIBrainVideoMetadataGenerator()
    profile = UploadProfile(
        name="shorts",
        display_name="YouTube Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
        description_footer="Subscribe!",
    )
    video = VideoQueueItem(
        id="v_brain_1",
        drive_file_id="drv_brain_1",
        filename="IMG_5001.MOV",
        mime_type="video/quicktime",
        location_name="Sylt",
    )

    meta = gen.generate(video_file, video, profile)
    assert connect_calls == [{"caller": "YouTube-Upload-Bot"}]
    assert len(analyze_calls) == 1
    assert analyze_calls[0]["video_path"] == video_file
    assert analyze_calls[0]["tier"] == "auto"
    assert analyze_calls[0]["mime_type"] == "video/quicktime"
    assert analyze_calls[0]["schema_cls"] is GeneratedVideoMetadata
    assert "Sylt" in str(analyze_calls[0]["prompt"])
    assert "YouTube metadata expert" in str(analyze_calls[0]["system_instruction"])
    assert gen.last_model_used == "gemini-3.8-flash"
    assert gen.last_usage.tier == "paid"
    assert gen.last_usage.budget_mode == "paid"
    assert gen.last_usage.input_tokens == 4200
    assert gen.last_usage.output_tokens == 510
    assert gen.last_usage.total_tokens == 4710
    assert gen.last_usage.estimated_cost_usd == pytest.approx(0.010125)
    assert gen.last_usage.prompt_chars > 0
    assert "#Shorts" in meta.hashtags
    assert "#Sunset" in meta.hashtags
    assert "Subscribe!" in meta.description


def test_ai_brain_generator_prefers_analyze_video_structured_with_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ai_brain import BrainTier, BrainVideoResult

    video_file = tmp_path / "detailed_short.mp4"
    video_file.write_bytes(b"fake-short-mp4")

    class _DetailedFakeBrain:
        def __enter__(self) -> _DetailedFakeBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier=BrainTier.PAID)

        def analyze_video_structured_with_details(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            **kwargs: object,
        ) -> BrainVideoResult[GeneratedVideoMetadata]:
            assert "allow_paid" not in kwargs
            return BrainVideoResult(
                parsed=GeneratedVideoMetadata(
                    title="Galveston Ferry Crossing",
                    description="Crossing Galveston Bay under clear Texas skies.",
                    hashtags=["#Shorts", "#Galveston", "#Texas"],
                    tags=["shorts", "galveston ferry", "texas bay"],
                ),
                model_used="gemini-3.8-flash + gemini-4-neon",
                models_used=["gemini-3.8-flash", "gemini-4-neon"],
                merge_strategy="dual_json_merge",
                tier=BrainTier.PAID,
                budget_mode="hybrid",
                thinking_level="low",
                input_tokens=3100,
                output_tokens=280,
                thought_tokens=140,
                estimated_cost_usd=0.0039,
                latency_ms=14200,
            )

        def analyze_video_structured(self, *args: object, **kwargs: object) -> object:
            raise AssertionError("Legacy analyze_video_structured darf hier nicht aufgerufen werden")

    monkeypatch.setattr("src.ai.metadata_generator.ai_brain.connect", lambda **kw: _DetailedFakeBrain())

    gen = AIBrainVideoMetadataGenerator()
    profile = UploadProfile(
        name="shorts",
        display_name="YouTube Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
    )
    video = VideoQueueItem(
        id="v_det_1",
        drive_file_id="drv_det_1",
        filename="IMG_6642.MOV",
        location_name="Galveston, Texas",
    )

    meta = gen.generate(video_file, video, profile)
    assert meta.title == "Galveston Ferry Crossing"
    assert gen.last_model_used == "gemini-3.8-flash + gemini-4-neon"
    assert gen.last_usage.tier == "paid"
    assert gen.last_usage.budget_mode == "hybrid"
    assert gen.last_usage.models_used == ("gemini-3.8-flash", "gemini-4-neon")
    assert gen.last_usage.merge_strategy == "dual_json_merge"
    assert gen.last_usage.input_tokens == 3100
    assert gen.last_usage.output_tokens == 280
    assert gen.last_usage.thought_tokens == 140
    assert gen.last_usage.total_tokens == 3520
    assert gen.last_usage.estimated_cost_usd == pytest.approx(0.0039)


def test_metadata_fallback_chain_ai_brain_to_template(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from src.worker.pipeline import UploadPipelineService

    video_file = tmp_path / "fallback_clip.mp4"
    video_file.write_bytes(b"fake-video")
    profile = UploadProfile(
        name="shorts",
        display_name="Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
    )
    video = VideoQueueItem(
        id="v_fb_1",
        drive_file_id="drv_fb_1",
        filename="holiday_clip.mp4",
        location_name="Hamburg",
    )

    monkeypatch.setattr("src.worker.pipeline.is_ai_brain_configured", lambda: True)

    class _FailingBrain:
        def __enter__(self) -> _FailingBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier="paid")

        def analyze_video_structured(self, *args: object, **kwargs: object) -> object:
            raise BrainError("Turso token expired")

    monkeypatch.setattr("src.ai.metadata_generator.ai_brain.connect", lambda **kw: _FailingBrain())

    settings = AppSettings()
    chain_gen = UploadPipelineService._build_metadata_generator(settings)

    with caplog.at_level("WARNING"):
        res_template = chain_gen.generate(video_file, video, profile)

    assert "Hamburg" in res_template.title
    assert "#Shorts" in res_template.hashtags
    assert "AI-Brain fehlgeschlagen" in caplog.text


def test_mode_ai_comparison_and_saved_test_video(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    from src.ai.metadata_generator import MetadataUsageStats
    from src.domain.models import MediaProbeResult
    from src.worker.test_mode import (
        TestAIEngine,
        TestAIResult,
        build_context_from_saved_test_video,
        delete_saved_test_video,
        load_saved_test_video,
        run_single_ai_test,
        save_test_video,
    )

    test_store = tmp_path / "test_videos"
    probe = MediaProbeResult(
        raw_width=1920,
        raw_height=1080,
        display_width=1080,
        display_height=1920,
        rotation_degrees=90,
        duration_seconds=9.5,
        fps=30.0,
    )

    saved = save_test_video(
        "acc_test_1",
        io.BytesIO(b"fake-short-video-bytes"),
        filename="../../IMG_6642.MOV",
        mime_type="video/quicktime",
        size_bytes=22,
        base_dir=test_store,
        probe_fn=lambda p: probe,
        location_fn=lambda pr: "Galveston, Texas",
    )
    assert saved.video_path.is_file()
    assert saved.filename == "IMG_6642.MOV"
    assert saved.location_name == "Galveston, Texas"
    assert load_saved_test_video("acc_other", base_dir=test_store) is None

    reloaded = load_saved_test_video("acc_test_1", base_dir=test_store)
    assert reloaded is not None
    assert reloaded.filename == "IMG_6642.MOV"

    video, profile, is_short = build_context_from_saved_test_video(reloaded)
    assert is_short is True
    assert video.location_name == "Galveston, Texas"

    class _FreeBrainGen:
        last_model_used = "gemini-3.8-flash"
        last_usage = MetadataUsageStats(
            model_used="gemini-3.8-flash",
            tier="free",
            budget_mode="free",
            input_tokens=1800,
            output_tokens=210,
            estimated_cost_usd=0.0,
            prompt_chars=950,
            models_used=("gemini-3.8-flash",),
        )

        def generate(self, vp: Path, vid: VideoQueueItem, prof: UploadProfile) -> GeneratedVideoMetadata:
            return GeneratedVideoMetadata(
                title="AI-Brain Free Short Title",
                description="Free description",
                hashtags=["#Shorts", "#Galveston"],
                tags=["shorts", "galveston ferry"],
            )

    class _PaidBrainGen:
        last_model_used = "gemini-3.8-flash + gemini-4-neon"
        last_usage = MetadataUsageStats(
            model_used="gemini-3.8-flash + gemini-4-neon",
            tier="paid",
            budget_mode="hybrid",
            input_tokens=3600,
            output_tokens=420,
            estimated_cost_usd=0.00855,
            prompt_chars=950,
            models_used=("gemini-3.8-flash", "gemini-4-neon"),
            merge_strategy="dual_json_merge",
        )

        def generate(self, vp: Path, vid: VideoQueueItem, prof: UploadProfile) -> GeneratedVideoMetadata:
            return GeneratedVideoMetadata(
                title="AI-Brain Paid Short Title",
                description="Paid hybrid description",
                hashtags=["#Shorts", "#Galveston"],
                tags=["shorts", "galveston ferry"],
            )

    class _FailingBrainGen:
        def generate(self, vp: Path, vid: VideoQueueItem, prof: UploadProfile) -> GeneratedVideoMetadata:
            raise RuntimeError("Budget exhausted")

    monkeypatch.setattr("src.worker.test_mode.is_ai_brain_configured", lambda: True)
    settings = AppSettings()

    res_free = run_single_ai_test(
        reloaded.video_path,
        video,
        profile,
        engine=TestAIEngine.AI_BRAIN_FREE,
        settings=settings,
        ai_brain_generator=_FreeBrainGen(),
    )
    assert res_free.ok is True
    assert res_free.tier_label == "Free"
    assert res_free.budget_label == "Free ($0)"
    assert res_free.metadata is not None
    assert res_free.metadata.title == "AI-Brain Free Short Title"

    res_paid = run_single_ai_test(
        reloaded.video_path,
        video,
        profile,
        engine=TestAIEngine.AI_BRAIN_PAID,
        settings=settings,
        ai_brain_generator=_PaidBrainGen(),
    )
    assert res_paid.ok is True
    assert res_paid.model_used == "gemini-3.8-flash + gemini-4-neon"
    assert res_paid.tier_label == "Paid"
    assert res_paid.budget_label == "⚡ Hybrid"
    assert res_paid.models_used == ("gemini-3.8-flash", "gemini-4-neon")
    assert res_paid.merge_strategy == "dual_json_merge"
    assert res_paid.total_tokens == 4020
    assert res_paid.estimated_cost_usd == pytest.approx(0.00855)
    assert res_paid.prompt_chars == 950
    assert res_paid.metadata is not None
    assert res_paid.metadata.title == "AI-Brain Paid Short Title"

    from src.ui.views.test_mode_view import _format_cost_summary

    assert _format_cost_summary(res_free) == "$0.00 (Free)"
    assert "ct)" in _format_cost_summary(res_paid)
    assert _format_cost_summary(replace_res := TestAIResult(
        engine=TestAIEngine.AI_BRAIN_PAID,
        engine_label="💎 AI-Brain • Paid (Hybrid)",
        model_used="gemini-3.8-flash + gemini-4-neon",
        duration_seconds=1.2,
        budget_label="⚡ Hybrid",
        estimated_cost_usd=0.0,
    )) == "$0.0000 (⚡ Hybrid)"
    assert replace_res.budget_label == "⚡ Hybrid"

    # Isolierter Fehlerfall ohne Cross-Fallback
    res_fail = run_single_ai_test(
        reloaded.video_path,
        video,
        profile,
        engine=TestAIEngine.AI_BRAIN_PAID,
        settings=settings,
        ai_brain_generator=_FailingBrainGen(),
    )
    assert res_fail.ok is False
    assert "Budget exhausted" in res_fail.error

    assert delete_saved_test_video("acc_test_1", base_dir=test_store) is True
    assert load_saved_test_video("acc_test_1", base_dir=test_store) is None


def test_youtube_uploader_get_video_view_counts_batches_and_parses_safely() -> None:
    calls: list[dict[str, object]] = []

    class FakeVideosResource:
        def list(self, **kwargs: object) -> object:
            calls.append(dict(kwargs))
            ids = str(kwargs.get("id") or "").split(",")
            items = []
            for idx, vid in enumerate(ids):
                if vid == "vid_missing":
                    continue
                if vid == "vid_bad":
                    items.append({"id": vid, "statistics": {"viewCount": "not-a-num"}})
                else:
                    items.append({"id": vid, "statistics": {"viewCount": str(100 + idx)}})
            return SimpleNamespace(execute=lambda: {"items": items})

    fake_service = SimpleNamespace(videos=lambda: FakeVideosResource())
    uploader = YouTubeUploaderClient(_FakeCreds(), service=fake_service)  # type: ignore[arg-type]

    assert uploader.get_video_view_counts([]) == {}
    assert calls == []

    batch_ids = [f"vid_{i}" for i in range(49)] + ["vid_missing", "vid_bad", "vid_50", "vid_0", "  "]
    counts = uploader.get_video_view_counts(batch_ids)
    assert len(calls) == 2
    assert len(str(calls[0]["id"]).split(",")) == 50
    assert len(str(calls[1]["id"]).split(",")) == 2
    assert counts["vid_0"] == 100
    assert counts["vid_50"] == 101
    assert "vid_missing" not in counts
    assert "vid_bad" not in counts


def test_ai_brain_profile_registration_idempotent_and_passes_video_metadata_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.__version__ import __version__
    from src.ai import metadata_generator

    video_file = tmp_path / "profile_clip.mp4"
    video_file.write_bytes(b"fake-video")

    preset_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    registered_profiles: list[dict[str, object]] = []
    detailed_calls: list[dict[str, object]] = []

    def _fake_build_task_preset(*args: object, **kwargs: object) -> dict[str, object]:
        preset_calls.append((args, dict(kwargs)))
        return {"preset": args[0] if args else "", **kwargs}

    class _FakeAppProfileSpec(dict):
        def __init__(self, **kwargs: object) -> None:
            super().__init__(**kwargs)

    class _V45Brain:
        def __enter__(self) -> _V45Brain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier="paid")

        def register_app_profile(self, profile: dict[str, object]) -> dict[str, object]:
            registered_profiles.append(profile)
            return profile

        def analyze_video_structured_with_details(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            *,
            mime_type: str = "video/mp4",
            tier: str = "auto",
            system_instruction: str = "",
            task: str | None = None,
            on_action: object = None,
        ) -> object:
            detailed_calls.append({"task": task, "tier": tier, "mime_type": mime_type})
            return SimpleNamespace(
                parsed=GeneratedVideoMetadata(
                    title="Ferry Across The Bay",
                    description="Smooth ferry ride.",
                    hashtags=["#Ferry", "#Shorts"],
                    tags=["ferry"],
                ),
                model_used="gemini-4-neon",
                tier="paid",
                budget_mode="paid",
                models_used=("gemini-4-neon",),
                merge_strategy="single",
                input_tokens=1500,
                output_tokens=120,
                thought_tokens=50,
                estimated_cost_usd=0.004,
            )

    fake_mod = SimpleNamespace(
        __version__="0.45.0",
        AppProfileSpec=_FakeAppProfileSpec,
        build_task_preset=_fake_build_task_preset,
        connect=lambda **kw: _V45Brain(),
        is_configured=lambda: True,
    )
    monkeypatch.setattr(metadata_generator, "ai_brain", fake_mod)

    gen = AIBrainVideoMetadataGenerator()
    profile = UploadProfile(
        name="shorts",
        display_name="Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
    )
    video = VideoQueueItem(id="v_p1", drive_file_id="d_p1", filename="clip.mp4")

    gen.generate(video_file, video, profile)
    gen.generate(video_file, video, profile)

    assert len(preset_calls) == 1
    assert preset_calls[0][0] == ("video_analysis",)
    assert preset_calls[0][1] == {
        "task_id": "video_metadata",
        "label": "Video Metadata",
        "paid_execution_mode": "single",
    }
    assert len(registered_profiles) == 1
    reg = registered_profiles[0]
    assert reg["app_id"] == "youtube-upload-bot"
    assert reg["display_name"] == "YouTube-Upload-Bot"
    assert reg["icon"] == "🎬"
    assert reg["app_version"] == __version__
    assert len(reg["tasks"]) == 1  # type: ignore[arg-type]
    assert len(detailed_calls) == 2
    assert all(call["task"] == "video_metadata" for call in detailed_calls)


def test_ai_brain_legacy_backwards_compatibility_and_registration_error_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from src.ai import metadata_generator

    video_file = tmp_path / "compat_clip.mp4"
    video_file.write_bytes(b"fake-video")
    profile = UploadProfile(
        name="shorts",
        display_name="Shorts",
        orientation=VideoOrientation.PORTRAIT,
        required_hashtags=("#Shorts",),
    )
    video = VideoQueueItem(id="v_c1", drive_file_id="d_c1", filename="clip.mp4")

    # 1. Älteres ai_brain ohne register_app_profile & ohne task-Parameter auf analyze_video_structured_with_details
    seen_detailed_no_task: list[str] = []

    class _LegacyDetailedBrain:
        def __enter__(self) -> _LegacyDetailedBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier="free")

        def analyze_video_structured_with_details(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            *,
            mime_type: str = "video/mp4",
            tier: str = "free",
            system_instruction: str = "",
        ) -> object:
            seen_detailed_no_task.append(tier)
            return SimpleNamespace(
                parsed=GeneratedVideoMetadata(
                    title="Legacy Detailed Title",
                    description="Legacy detailed desc",
                    hashtags=["#Shorts"],
                    tags=["legacy"],
                ),
                model_used="gemini-3.8-flash",
                tier="free",
                budget_mode="free",
                models_used=("gemini-3.8-flash",),
                merge_strategy="single",
                input_tokens=100,
                output_tokens=20,
                thought_tokens=0,
                estimated_cost_usd=0.0,
            )

    monkeypatch.setattr(
        metadata_generator,
        "ai_brain",
        SimpleNamespace(connect=lambda **kw: _LegacyDetailedBrain(), is_configured=lambda: True),
    )
    gen = AIBrainVideoMetadataGenerator()
    meta1 = gen.generate(video_file, video, profile)
    assert meta1.title == "Legacy Detailed Title"
    assert seen_detailed_no_task == ["auto"]

    # 2. Legacy analyze_video_structured mit task-Parameter erhält task="video_metadata"
    legacy_tasks: list[str | None] = []

    class _TaskAcceptingLegacyBrain:
        def __enter__(self) -> _TaskAcceptingLegacyBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_app_policy(self) -> object:
            return SimpleNamespace(llm_tier="free")

        def analyze_video_structured(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            *,
            mime_type: str = "video/mp4",
            tier: str = "free",
            system_instruction: str = "",
            task: str | None = None,
        ) -> tuple[GeneratedVideoMetadata, str]:
            legacy_tasks.append(task)
            return (
                GeneratedVideoMetadata(
                    title="Legacy With Task",
                    description="Legacy test description",
                    hashtags=["#Shorts"],
                    tags=["task"],
                ),
                "gemini-3.8-flash",
            )

    monkeypatch.setattr(
        metadata_generator,
        "ai_brain",
        SimpleNamespace(connect=lambda **kw: _TaskAcceptingLegacyBrain(), is_configured=lambda: True),
    )
    meta2 = gen.generate(video_file, video, profile)
    assert meta2.title == "Legacy With Task"
    assert legacy_tasks == ["video_metadata"]

    # 3. Fehlgeschlagene Profil-Registrierung wird nicht gecacht und blockiert Generate nicht
    reg_attempts: list[str] = []
    should_fail_reg = True

    class _RetryRegBrain:
        def __enter__(self) -> _RetryRegBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def register_app_profile(self, profile_obj: object) -> object:
            reg_attempts.append("attempt")
            if should_fail_reg:
                raise BrainError("temporary network failure")
            return profile_obj

        def analyze_video_structured(
            self,
            video_path: Path,
            prompt: str,
            schema_cls: type[GeneratedVideoMetadata],
            *,
            mime_type: str = "video/mp4",
            tier: str = "free",
            system_instruction: str = "",
        ) -> tuple[GeneratedVideoMetadata, str]:
            return (
                GeneratedVideoMetadata(
                    title="Resilient Title",
                    description="Resilient test description",
                    hashtags=["#Shorts"],
                    tags=["ok"],
                ),
                "gemini-3.8-flash",
            )

    monkeypatch.setattr(
        metadata_generator,
        "ai_brain",
        SimpleNamespace(
            __version__="0.45.0",
            AppProfileSpec=lambda **kw: kw,
            build_task_preset=lambda *a, **kw: {"preset": a[0], **kw},
            connect=lambda **kw: _RetryRegBrain(),
            is_configured=lambda: True,
        ),
    )
    with caplog.at_level("WARNING"):
        meta3 = gen.generate(video_file, video, profile)
    assert meta3.title == "Resilient Title"
    assert "AI-Brain app profile registration skipped" in caplog.text
    assert len(reg_attempts) == 1

    should_fail_reg = False
    gen.generate(video_file, video, profile)
    gen.generate(video_file, video, profile)
    assert len(reg_attempts) == 2


def test_ai_brain_version_status_resolution_and_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ai import brain_profile
    from src.ai.metadata_generator import fetch_ai_brain_version_status

    # 1. Fehlender AI_BRAIN_KEY -> None ohne connect()-Aufruf
    monkeypatch.setattr(
        brain_profile,
        "ai_brain",
        SimpleNamespace(
            is_configured=lambda: False,
            connect=lambda **kw: (_ for _ in ()).throw(AssertionError("connect darf nicht laufen")),
        ),
    )
    assert fetch_ai_brain_version_status() is None

    # 2. Up to date
    class _UpToDateBrain:
        def __enter__(self) -> _UpToDateBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_version_status(self) -> object:
            return SimpleNamespace(
                installed_version="0.45.0",
                latest_version="0.45.0",
                is_up_to_date=True,
                status="Up to date",
            )

    monkeypatch.setattr(
        brain_profile,
        "ai_brain",
        SimpleNamespace(
            __version__="0.45.0",
            is_configured=lambda: True,
            connect=lambda **kw: _UpToDateBrain(),
            format_version_caption=lambda s: f"AI-Brain `v{s.installed_version}` · Up to date",
            build_stale_version_warning=lambda s: None,
        ),
    )
    up_info = fetch_ai_brain_version_status()
    assert up_info is not None
    assert up_info.status == "Up to date"
    assert up_info.is_up_to_date is True
    assert "Up to date" in up_info.caption
    assert up_info.warning is None

    # 3. Update available
    class _StaleBrain:
        def __enter__(self) -> _StaleBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get_version_status(self) -> object:
            return SimpleNamespace(
                installed_version="0.44.0",
                latest_version="0.45.0",
                is_up_to_date=False,
                status="Update available",
            )

    monkeypatch.setattr(
        brain_profile,
        "ai_brain",
        SimpleNamespace(
            __version__="0.44.0",
            is_configured=lambda: True,
            connect=lambda **kw: _StaleBrain(),
        ),
    )
    stale_info = fetch_ai_brain_version_status()
    assert stale_info is not None
    assert stale_info.status == "Update available"
    assert stale_info.is_up_to_date is False
    assert "Update available" in stale_info.caption
    assert stale_info.warning is not None
    assert "Manage app -> Reboot app" in stale_info.warning

    # 4. Älteres ai_brain ohne get_version_status() -> sauberer Unknown-Fallback
    class _OldVersionlessBrain:
        def __enter__(self) -> _OldVersionlessBrain:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(
        brain_profile,
        "ai_brain",
        SimpleNamespace(
            __version__="0.44.0",
            is_configured=lambda: True,
            connect=lambda **kw: _OldVersionlessBrain(),
        ),
    )
    old_info = fetch_ai_brain_version_status()
    assert old_info is not None
    assert old_info.installed_version == "0.44.0"
    assert old_info.status == "Unknown"
    assert old_info.warning is None
