"""Video-Analyse via AI-Brain Framework, Google Gemini API sowie Template-Fallback."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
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


from src.ai.brain_profile import (
    AIBrainVersionInfo as AIBrainVersionInfo,
)
from src.ai.brain_profile import (
    build_youtube_app_profile as build_youtube_app_profile,
)
from src.ai.brain_profile import (
    fetch_ai_brain_version_status as fetch_ai_brain_version_status,
)
from src.ai.brain_profile import (
    method_accepts_kwarg,
    register_app_profile_once,
)
from src.ai.brain_profile import (
    reset_app_profile_registration_cache as reset_app_profile_registration_cache,
)
from src.ai.brain_profile import (
    resolve_version_info_from_brain as resolve_version_info_from_brain,
)
from src.config.constants import (
    AI_BRAIN_CALLER_NAME,
    AI_BRAIN_VIDEO_METADATA_TASK_ID,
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

# USD-Preise pro 1 Mio. Tokens (Input, Output+Thinking), abgestimmt mit ai_brain.pricing
_GEMINI_RATES_PER_1M: tuple[tuple[str, tuple[float, float]], ...] = (
    ("gemini-4-carbon", (4.00, 20.00)),
    ("gemini-4-argon", (4.00, 20.00)),
    ("gemini-4-neon", (3.00, 15.00)),
    ("gemini-4-hydrogen", (1.50, 7.50)),
    ("gemini-3.9-flash", (0.75, 3.75)),
    ("gemini-3.8-flash", (0.75, 3.75)),
    ("gemini-3.7-flash", (0.75, 3.75)),
    ("gemini-3.6-flash", (0.75, 3.75)),
    ("gemini-3.5-flash-lite", (0.30, 2.50)),
    ("gemini-3.1-flash-lite", (0.25, 1.50)),
    ("gemini-3.1-pro", (2.00, 12.00)),
    ("gemini-2.5-flash-lite", (0.10, 0.40)),
    ("gemini-2.5-flash", (0.30, 2.50)),
    ("gemini-2.5-pro", (1.25, 10.00)),
)


@dataclass(frozen=True)
class MetadataUsageStats:
    """Telemetrie über Modell, Tier, Budget, Token-Kontext und geschätzte Kosten."""

    model_used: str = ""
    tier: str = ""
    budget_mode: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    estimated_cost_usd: float = 0.0
    prompt_chars: int = 0
    models_used: tuple[str, ...] = ()
    merge_strategy: str = ""

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.thought_tokens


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


def _safe_int_attr(obj: Any, *names: str) -> int:
    for name in names:
        val = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
            return val
    return 0


def _extract_usage_tokens(interaction: Any) -> tuple[int, int, int]:
    """Liest `(input_tokens, output_tokens, thought_tokens)` aus `interaction.usage`."""
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return 0, 0, 0
    in_tok = _safe_int_attr(
        usage, "total_input_tokens", "input_tokens", "prompt_tokens", "prompt_token_count"
    )
    out_tok = _safe_int_attr(
        usage, "total_output_tokens", "output_tokens", "completion_tokens", "candidates_token_count"
    )
    thought_tok = _safe_int_attr(
        usage, "total_thought_tokens", "thought_tokens", "reasoning_tokens", "thoughts_token_count"
    )
    return in_tok, out_tok, thought_tok


def _estimate_gemini_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    thought_tokens: int = 0,
) -> float:
    """Schätzt die USD-Kosten pro Anfrage anhand bekannter Gemini-Token-Preise."""
    if input_tokens <= 0 and output_tokens <= 0 and thought_tokens <= 0:
        return 0.0
    low = (model_name or "").strip().lower()
    in_rate, out_rate = 0.75, 3.75
    for prefix, rates in _GEMINI_RATES_PER_1M:
        if prefix in low:
            in_rate, out_rate = rates
            break
    cost = (input_tokens * in_rate + (output_tokens + thought_tokens) * out_rate) / 1_000_000.0
    return round(max(0.0, cost), 6)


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
    last_usage: MetadataUsageStats = MetadataUsageStats(
        model_used="template",
        tier="template",
        budget_mode="free",
    )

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
        on_action: Callable[[str], None] | None = None,
    ) -> None:
        self._caller = caller
        self._tier = tier
        self._on_action = on_action
        self.last_model_used: str = ""
        self.last_usage: MetadataUsageStats = MetadataUsageStats()

    def generate(
        self,
        video_path: Path,
        video: VideoQueueItem,
        profile: UploadProfile,
    ) -> GeneratedVideoMetadata:
        """Analysiert `video_path` über `brain.analyze_video_structured` mit Policy/Tier-Support."""
        if ai_brain is None:
            raise LLMProviderError("ai_brain-Paket ist nicht installiert.")

        prompt = build_video_metadata_prompt(video, profile)
        system_instruction = build_video_system_instruction(profile)
        prompt_chars = len(prompt) + len(system_instruction)

        with ai_brain.connect(caller=self._caller) as brain:
            register_app_profile_once(brain, caller=self._caller, brain_module=ai_brain)
            resolved_tier = self._resolve_policy_tier(brain)
            call_kwargs: dict[str, Any] = {
                "mime_type": video.mime_type or "video/mp4",
                "tier": self._tier,
                "system_instruction": system_instruction,
            }
            if self._on_action is not None:
                call_kwargs["on_action"] = self._on_action

            detailed_fn = getattr(brain, "analyze_video_structured_with_details", None)
            if callable(detailed_fn):
                detailed_kwargs = dict(call_kwargs)
                if method_accepts_kwarg(detailed_fn, "task"):
                    detailed_kwargs["task"] = AI_BRAIN_VIDEO_METADATA_TASK_ID
                detailed = detailed_fn(
                    video_path,
                    prompt,
                    GeneratedVideoMetadata,
                    **detailed_kwargs,
                )
                parsed = detailed.parsed
                self.last_model_used = str(getattr(detailed, "model_used", "") or "")
                tier_obj = getattr(detailed, "tier", None)
                eff_tier = str(getattr(tier_obj, "value", tier_obj) or resolved_tier).lower()
                eff_budget = str(getattr(detailed, "budget_mode", "") or "").lower()
                models_used = tuple(
                    str(m).strip()
                    for m in (getattr(detailed, "models_used", None) or ())
                    if str(m).strip()
                )
                merge_strategy = str(getattr(detailed, "merge_strategy", "") or "").strip()
                in_tok = int(getattr(detailed, "input_tokens", 0) or 0)
                out_tok = int(getattr(detailed, "output_tokens", 0) or 0)
                thought_tok = int(getattr(detailed, "thought_tokens", 0) or 0)
                est_cost = float(getattr(detailed, "estimated_cost_usd", 0.0) or 0.0)
                if (
                    eff_budget == "paid"
                    and est_cost <= 0.0
                    and (in_tok > 0 or out_tok > 0 or thought_tok > 0)
                ):
                    est_cost = _estimate_gemini_cost_usd(
                        self.last_model_used, in_tok, out_tok, thought_tok
                    )
                self.last_usage = MetadataUsageStats(
                    model_used=self.last_model_used,
                    tier=eff_tier,
                    budget_mode=eff_budget,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    thought_tokens=thought_tok,
                    estimated_cost_usd=est_cost,
                    prompt_chars=prompt_chars,
                    models_used=models_used,
                    merge_strategy=merge_strategy,
                )
            else:
                legacy_fn = brain.analyze_video_structured
                legacy_kwargs = dict(call_kwargs)
                if method_accepts_kwarg(legacy_fn, "task"):
                    legacy_kwargs["task"] = AI_BRAIN_VIDEO_METADATA_TASK_ID
                parsed, model_used = legacy_fn(
                    video_path,
                    prompt,
                    GeneratedVideoMetadata,
                    **legacy_kwargs,
                )
                self.last_model_used = str(model_used or "")
                self.last_usage = self._collect_usage_stats(
                    brain,
                    model_used=self.last_model_used,
                    fallback_tier=resolved_tier,
                    fallback_budget="",
                    prompt_chars=prompt_chars,
                )

        logger.info(
            "AI-Brain Video-Analyse erfolgreich (Modell: %s) für '%s'.",
            self.last_model_used or "unbekannt",
            video.filename,
        )
        return compose_final_metadata(parsed, profile, video)

    def _resolve_policy_tier(self, brain: Any) -> str:
        resolved_tier = self._tier if self._tier != "auto" else ""
        get_policy = getattr(brain, "get_app_policy", None)
        if callable(get_policy) and not resolved_tier:
            try:
                policy = get_policy()
                if getattr(policy, "llm_tier", None) is not None:
                    resolved_tier = str(getattr(policy.llm_tier, "value", policy.llm_tier)).lower()
            except Exception as exc:
                logger.debug("AI-Brain Policy-Abruf für Telemetrie übersprungen: %s", exc)
        return resolved_tier or self._tier

    def _collect_usage_stats(
        self,
        brain: Any,
        *,
        model_used: str,
        fallback_tier: str,
        fallback_budget: str,
        prompt_chars: int,
    ) -> MetadataUsageStats:
        in_tok = 0
        out_tok = 0
        est_cost = 0.0
        eff_tier = fallback_tier
        eff_budget = fallback_budget

        list_logs = getattr(brain, "list_access_logs", None)
        if callable(list_logs):
            try:
                logs = list_logs(limit=5, caller_app=self._caller)
                for entry in logs or ():
                    if (
                        getattr(entry, "action", "") == "analyze_video_structured"
                        and getattr(entry, "status", "") == "Success"
                    ):
                        in_tok = int(getattr(entry, "input_tokens", 0) or 0)
                        out_tok = int(getattr(entry, "output_tokens", 0) or 0)
                        est_cost = float(getattr(entry, "estimated_cost_usd", 0.0) or 0.0)
                        eff_tier = str(getattr(entry, "tier", "") or eff_tier)
                        eff_budget = str(getattr(entry, "budget_mode", "") or eff_budget)
                        break
            except Exception as exc:
                logger.debug("AI-Brain Zugriffslog-Telemetrie übersprungen: %s", exc)

        if eff_budget == "paid" and est_cost <= 0.0 and (in_tok > 0 or out_tok > 0):
            est_cost = _estimate_gemini_cost_usd(model_used, in_tok, out_tok)

        return MetadataUsageStats(
            model_used=model_used,
            tier=eff_tier,
            budget_mode=eff_budget,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thought_tokens=0,
            estimated_cost_usd=est_cost,
            prompt_chars=prompt_chars,
        )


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
        self.last_usage: MetadataUsageStats = MetadataUsageStats()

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
            prompt_chars = len(prompt) + len(system_instruction)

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
                    in_tok, out_tok, thought_tok = _extract_usage_tokens(interaction)
                    est_cost = _estimate_gemini_cost_usd(model_name, in_tok, out_tok, thought_tok)
                    self.last_model_used = model_name
                    self.last_usage = MetadataUsageStats(
                        model_used=model_name,
                        tier="direct",
                        budget_mode="direct",
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        thought_tokens=thought_tok,
                        estimated_cost_usd=est_cost,
                        prompt_chars=prompt_chars,
                    )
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
        self.last_usage: MetadataUsageStats = MetadataUsageStats()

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
                gen_usage = getattr(generator, "last_usage", None)
                if isinstance(gen_usage, MetadataUsageStats):
                    self.last_usage = gen_usage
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
