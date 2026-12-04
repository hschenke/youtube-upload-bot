"""Video-Analyse via AI-Brain Framework, Google Gemini API sowie Template-Fallback."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from google import genai

try:
    import ai_brain
    from ai_brain import BrainError
except ImportError:  # pragma: no cover
    ai_brain = None  # type: ignore[assignment]

    class BrainError(Exception):  # type: ignore[no-redef]
        """Fallback-Exception, falls ai_brain nicht installiert ist."""


from src.config.constants import (
    AI_BRAIN_CALLER_NAME,
    CANDIDATE_MODELS,
    GEMINI_FILE_MAX_WAIT_SECONDS,
    GEMINI_FILE_POLL_INTERVAL_SECONDS,
    LLM_MAX_ATTEMPTS,
    LLM_TIMEOUT_SECONDS,
    RETRY_BACKOFF_BASE_SECONDS,
    YOUTUBE_MAX_DESCRIPTION_LENGTH,
)
from src.config.settings import AppSettings
from src.domain.exceptions import LLMProviderError
from src.domain.models import UploadProfile, VideoQueueItem
from src.domain.schemas import GeneratedVideoMetadata, normalize_hashtag
from src.security.sanitization import sanitize_youtube_description, sanitize_youtube_title

logger = logging.getLogger(__name__)
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class VideoMetadataGenerator(Protocol):
    """Abstrakte Schnittstelle für Video-Metadaten-Generatoren."""

    def generate(
        self,
        video_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata: ...


def is_ai_brain_configured() -> bool:
    """Prüft schnell und ohne Netzwerkanfrage, ob ein gültiger `AI_BRAIN_KEY` gesetzt ist."""
    return bool(ai_brain is not None and ai_brain.is_configured())


def build_video_metadata_prompt(video: VideoQueueItem, profile: UploadProfile) -> str:
    """Erstellt den einheitlichen multimodalen Analyse-Prompt für AI-Brain und Gemini Direkt."""
    req_tags = ", ".join(profile.required_hashtags) if profile.required_hashtags else "none"
    location_info = (
        video.location_name.strip()
        if video.location_name and video.location_name.strip()
        else "unknown (include in title & description only if clearly recognizable from visuals/audio, otherwise omit)"
    )
    return (
        f"{profile.ai_prompt.strip()}\n\n"
        f"Video context:\n"
        f"- Original filename: {video.filename}\n"
        f"- Recorded at: {video.recorded_at or 'unknown'}\n"
        f"- Filming location: {location_info}\n"
        f"- Duration (seconds): {video.duration_seconds or 'unknown'}\n"
        f"- Target language: {profile.language}\n"
        f"- Required hashtags to include: {req_tags}\n"
        f"Constraints: Title max 95 chars, no '<' or '>', hashtags as #Tag list. "
        f"If a filming location is known or clearly recognizable, include it naturally in both the title and description."
    )


def build_video_system_instruction(profile: UploadProfile) -> str:
    """Erstellt die einheitliche System-Instruction für strukturierte YouTube-Metadaten."""
    return (
        f"You are a YouTube metadata expert. Write all output in language '{profile.language}'. "
        "Return strictly valid JSON matching the schema without angle brackets (< or >)."
    )


def _extract_interaction_text(interaction: Any) -> str:
    """Liest `output_text` oder verkettet Text-Blöcke aus `model_output`-Steps."""
    direct = str(getattr(interaction, "output_text", "") or "").strip()
    if direct:
        return direct

    parts: list[str] = []
    for step in getattr(interaction, "steps", None) or []:
        if getattr(step, "type", None) != "model_output":
            continue
        for block in getattr(step, "content", None) or []:
            if getattr(block, "type", None) == "text":
                txt = str(getattr(block, "text", "") or "").strip()
                if txt:
                    parts.append(txt)
    return "\n\n".join(parts).strip()


def _extract_file_state(file_obj: Any) -> str:
    state = getattr(file_obj, "state", None)
    if state is None:
        return ""
    name = getattr(state, "name", None)
    return str(name if name is not None else state).upper()


def compose_final_metadata(
    raw: GeneratedVideoMetadata,
    profile: UploadProfile,
    video: VideoQueueItem,
) -> GeneratedVideoMetadata:
    """Wendet manuelle Overrides, Pflicht-Hashtags (`#Shorts`), Footer und Limits an."""
    final_title = sanitize_youtube_title(video.title_override or raw.title)
    base_desc = (video.description_override or raw.description).strip()

    merged_hashtags: list[str] = []
    seen_hashtags: set[str] = set()
    source_hashtags = (
        list(video.hashtags_override) if video.hashtags_override else list(raw.hashtags)
    )
    for tag in [*profile.required_hashtags, *source_hashtags]:
        norm = normalize_hashtag(tag)
        if not norm:
            continue
        key = norm.lower()
        if key not in seen_hashtags:
            seen_hashtags.add(key)
            merged_hashtags.append(norm)

    desc_blocks: list[str] = [base_desc] if base_desc else []
    if profile.description_footer.strip():
        desc_blocks.append(profile.description_footer.strip())
    if merged_hashtags:
        hashtag_line = " ".join(merged_hashtags)
        if hashtag_line.lower() not in base_desc.lower():
            desc_blocks.append(hashtag_line)

    final_description = sanitize_youtube_description(
        "\n\n".join(desc_blocks)[:YOUTUBE_MAX_DESCRIPTION_LENGTH]
    )

    merged_tags: list[str] = []
    seen_tags: set[str] = set()
    for tag in [*profile.default_tags, *raw.tags, *(h.lstrip("#") for h in merged_hashtags)]:
        clean = tag.strip().lstrip("#")
        if not clean:
            continue
        key = clean.lower()
        if key not in seen_tags:
            seen_tags.add(key)
            merged_tags.append(clean[:40])

    return GeneratedVideoMetadata(
        title=final_title,
        description=final_description or final_title,
        hashtags=merged_hashtags[:15],
        tags=merged_tags[:20],
    )


class TemplateVideoMetadataGenerator:
    """Deterministischer Fallback-Generator ohne externe KI-Abhängigkeit."""

    last_model_used: str = "template"

    def generate(
        self,
        video_path: Path,  # noqa: ARG002
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        stem = Path(video.filename).stem.replace("_", " ").replace("-", " ").strip()
        date_hint = (video.recorded_at or "")[:10]
        loc_hint = (video.location_name or "").strip()
        base_title = stem or "Clip"
        if loc_hint and loc_hint.lower() not in base_title.lower():
            base_title = f"{base_title} - {loc_hint}"
        title = f"{base_title} ({date_hint})" if date_hint and len(base_title) < 60 else base_title

        desc_parts: list[str] = []
        if loc_hint:
            desc_parts.append(f"Filmed in {loc_hint}.")
        if date_hint:
            desc_parts.append(f"Recorded on {date_hint}.")
        if not desc_parts:
            desc_parts.append(f"Uploaded automatically with profile '{profile.display_name}'.")
        description = " ".join(desc_parts)
        raw = GeneratedVideoMetadata(
            title=sanitize_youtube_title(title),
            description=description,
            hashtags=list(profile.required_hashtags),
            tags=list(profile.default_tags),
        )
        return compose_final_metadata(raw, profile, video)


class AIBrainVideoMetadataGenerator:
    """Analysiert Videos multimodal über das zentrale `ai_brain`-Framework (`AI_BRAIN_KEY`)."""

    def __init__(
        self,
        *,
        caller: str = AI_BRAIN_CALLER_NAME,
        tier: str = "auto",
    ) -> None:
        self._caller = caller
        self._tier = tier
        self.last_model_used: str = ""

    def generate(
        self,
        video_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        """Analysiert `video_path` über `brain.analyze_video_structured` mit `tier='auto'`."""
        if ai_brain is None:
            raise LLMProviderError("ai_brain-Paket ist nicht installiert.")

        prompt = build_video_metadata_prompt(video, profile)
        system_instruction = build_video_system_instruction(profile)

        with ai_brain.connect(caller=self._caller) as brain:
            parsed, model_used = brain.analyze_video_structured(
                video_path,
                prompt,
                GeneratedVideoMetadata,
                mime_type=video.mime_type or "video/mp4",
                tier=self._tier,
                system_instruction=system_instruction,
            )
        self.last_model_used = str(model_used or "")
        logger.info(
            "AI-Brain Video-Analyse erfolgreich (Modell: %s) für '%s'.",
            self.last_model_used or "unbekannt",
            video.filename,
        )
        return compose_final_metadata(parsed, profile, video)


class GeminiVideoMetadataGenerator:
    """Analysiert Videos multimodal mit Gemini Files API + Interactions API."""

    def __init__(
        self,
        settings: AppSettings,
        client: genai.Client | None = None,
    ) -> None:
        if not settings.has_gemini_configured and client is None:
            raise LLMProviderError("Kein gültiger GEMINI_API_KEY konfiguriert.")
        self._settings = settings
        self._client = client or self._create_client(settings.gemini_api_key)
        self._models = self._build_model_chain(settings)
        self.last_model_used: str = ""

    @staticmethod
    def _create_client(api_key: str) -> genai.Client:
        http_opts = {"timeout": int(LLM_TIMEOUT_SECONDS * 1000), "retry_options": {"attempts": 1}}
        try:
            return genai.Client(api_key=api_key, http_options=http_opts)
        except TypeError:
            return genai.Client(api_key=api_key)

    @staticmethod
    def _build_model_chain(settings: AppSettings) -> list[str]:
        candidates = [settings.gemini_model, *settings.allowed_models, *CANDIDATE_MODELS]
        chain: list[str] = []
        for model in candidates:
            clean = model.strip()
            if clean and clean not in chain:
                chain.append(clean)
        return chain

    def _upload_and_wait_active(self, video_path: Path, mime_type: str) -> Any:
        uploaded = self._client.files.upload(
            file=str(video_path),
            config={"mime_type": mime_type or "video/mp4"},
        )
        deadline = time.monotonic() + GEMINI_FILE_MAX_WAIT_SECONDS
        while True:
            state_name = _extract_file_state(uploaded)
            if state_name in {"ACTIVE", ""}:
                return uploaded
            if state_name == "FAILED":
                raise LLMProviderError(f"Gemini File-Processing fehlgeschlagen für '{video_path.name}'.")
            if time.monotonic() >= deadline:
                raise LLMProviderError(
                    f"Timeout beim Gemini Video-Processing nach {GEMINI_FILE_MAX_WAIT_SECONDS:.0f}s."
                )
            time.sleep(GEMINI_FILE_POLL_INTERVAL_SECONDS)
            uploaded = self._client.files.get(name=uploaded.name)

    def _safe_delete_uploaded_file(self, uploaded: Any) -> None:
        file_name = getattr(uploaded, "name", None)
        if not file_name:
            return
        try:
            self._client.files.delete(name=file_name)
        except Exception as exc:
            logger.warning("Gemini Temp-Datei '%s' konnte nicht gelöscht werden: %s", file_name, exc)

    def generate(
        self,
        video_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        """Lädt das Video temporär zu Gemini hoch, erzeugt strukturiertes JSON und räumt auf."""
        uploaded = None
        try:
            uploaded = self._upload_and_wait_active(video_path, video.mime_type)
            prompt = self._build_prompt(video, profile)
            system_instruction = build_video_system_instruction(profile)

            last_exc: Exception | None = None
            for attempt in range(LLM_MAX_ATTEMPTS):
                model_name = self._models[attempt % len(self._models)]
                try:
                    interaction = self._client.interactions.create(
                        model=model_name,
                        input=[
                            {
                                "type": "video",
                                "uri": uploaded.uri,
                                "mime_type": getattr(uploaded, "mime_type", None)
                                or video.mime_type
                                or "video/mp4",
                            },
                            {"type": "text", "text": prompt},
                        ],
                        system_instruction=system_instruction,
                        response_format={
                            "type": "text",
                            "mime_type": "application/json",
                            "schema": GeneratedVideoMetadata.model_json_schema(),
                        },
                        timeout=LLM_TIMEOUT_SECONDS,
                    )
                    raw_text = _JSON_FENCE_RE.sub("", _extract_interaction_text(interaction)).strip()
                    if not raw_text:
                        raise ValueError("Leere JSON-Antwort von Gemini erhalten.")
                    parsed = GeneratedVideoMetadata.model_validate_json(raw_text)
                    self.last_model_used = model_name
                    return compose_final_metadata(parsed, profile, video)
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "Gemini Video-Analyse (%s, Versuch %d/%d) fehlgeschlagen: %s",
                        model_name,
                        attempt + 1,
                        LLM_MAX_ATTEMPTS,
                        exc,
                    )
                    if attempt + 1 < LLM_MAX_ATTEMPTS:
                        time.sleep(RETRY_BACKOFF_BASE_SECONDS * (attempt + 1))

            raise LLMProviderError(f"Gemini Video-Analyse endgültig fehlgeschlagen: {last_exc}")
        finally:
            if uploaded is not None:
                self._safe_delete_uploaded_file(uploaded)

    @staticmethod
    def _build_prompt(video: VideoQueueItem, profile: UploadProfile) -> str:
        return build_video_metadata_prompt(video, profile)


class FallbackVideoMetadataGenerator:
    """Führt Video-Metadaten-Generatoren geordnet mit automatischem Fallback aus."""

    def __init__(self, generators: Sequence[tuple[str, VideoMetadataGenerator]]) -> None:
        if not generators:
            raise ValueError("Mindestens ein VideoMetadataGenerator wird benötigt.")
        self._generators = list(generators)
        self.last_engine_used: str = ""
        self.last_model_used: str = ""

    def generate(
        self,
        video_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        last_exc: Exception | None = None
        total = len(self._generators)
        for idx, (engine_name, generator) in enumerate(self._generators):
            try:
                result = generator.generate(video_path, video, profile)
                self.last_engine_used = engine_name
                self.last_model_used = str(getattr(generator, "last_model_used", "") or "")
                return result
            except Exception as exc:
                last_exc = exc
                next_name = self._generators[idx + 1][0] if idx + 1 < total else ""
                if next_name:
                    logger.warning(
                        "%s fehlgeschlagen für '%s' (%s: %s) – wechsle auf Fallback '%s'.",
                        engine_name,
                        video.filename,
                        type(exc).__name__,
                        str(exc)[:180],
                        next_name,
                    )
                else:
                    logger.warning(
                        "%s fehlgeschlagen für '%s' (%s: %s) – kein weiterer Fallback verfügbar.",
                        engine_name,
                        video.filename,
                        type(exc).__name__,
                        str(exc)[:180],
                    )
        raise LLMProviderError(f"Alle Metadaten-Generatoren fehlgeschlagen: {last_exc}")
