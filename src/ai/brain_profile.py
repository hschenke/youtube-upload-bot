"""AI-Brain App-/Task-Profil-Registrierung und Live-Versionsstatus-Helfer."""

from __future__ import annotations

import inspect
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

try:
    import ai_brain
except ImportError:  # pragma: no cover
    ai_brain = None  # type: ignore[assignment]

from src.__version__ import __version__
from src.config.constants import (
    AI_BRAIN_APP_ICON,
    AI_BRAIN_APP_ID,
    AI_BRAIN_CALLER_NAME,
    AI_BRAIN_VIDEO_METADATA_PAID_MODE,
    AI_BRAIN_VIDEO_METADATA_TASK_ID,
    AI_BRAIN_VIDEO_METADATA_TASK_LABEL,
)

logger = logging.getLogger(__name__)

_PROFILE_REGISTER_LOCK = threading.Lock()
_REGISTERED_PROFILE_KEYS: set[tuple[str, str]] = set()


@dataclass(frozen=True)
class AIBrainVersionInfo:
    """Normalisierter AI-Brain-Versionsstatus für UI-Anzeige und Stale-Warnung."""

    installed_version: str
    latest_version: str = ""
    status: str = "Unknown"
    is_up_to_date: bool = True
    caption: str = ""
    warning: str | None = None


def reset_app_profile_registration_cache() -> None:
    """Leert den prozessweiten Cache der bereits registrierten App-Profile."""
    with _PROFILE_REGISTER_LOCK:
        _REGISTERED_PROFILE_KEYS.clear()


def method_accepts_kwarg(fn: Callable[..., Any], kwarg_name: str) -> bool:
    """Prüft per `inspect.signature`, ob `fn` das Keyword-Argument `kwarg_name` akzeptiert."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if (
            param.name == kwarg_name
            and param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        ):
            return True
    return False


def _accepts_profile_argument(fn: Callable[..., Any]) -> bool:
    """Prüft, ob `register_app_profile` mindestens ein Profil-Argument akzeptiert."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            return True
        if param.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
            return True
        if param.kind == inspect.Parameter.KEYWORD_ONLY and param.name == "profile":
            return True
    return False


def build_youtube_app_profile(brain_module: Any = None) -> Any | None:
    """Erstellt das `AppProfileSpec` für `youtube-upload-bot` falls v0.45+ verfügbar ist."""
    mod = brain_module if brain_module is not None else ai_brain
    app_profile_cls = getattr(mod, "AppProfileSpec", None)
    build_preset_fn = getattr(mod, "build_task_preset", None)
    if not (callable(app_profile_cls) and callable(build_preset_fn)):
        return None
    video_task = build_preset_fn(
        "video_analysis",
        task_id=AI_BRAIN_VIDEO_METADATA_TASK_ID,
        label=AI_BRAIN_VIDEO_METADATA_TASK_LABEL,
        paid_execution_mode=AI_BRAIN_VIDEO_METADATA_PAID_MODE,
    )
    return app_profile_cls(
        app_id=AI_BRAIN_APP_ID,
        display_name=AI_BRAIN_CALLER_NAME,
        icon=AI_BRAIN_APP_ICON,
        description="Automated YouTube and Shorts video metadata generation",
        app_version=__version__,
        tasks=[video_task],
    )


def register_app_profile_once(
    brain: Any,
    *,
    caller: str = AI_BRAIN_CALLER_NAME,
    brain_module: Any = None,
) -> bool:
    """Registriert das App-Task-Profil einmal pro Prozess, abwärtskompatibel und fehlertolerant."""
    cache_key = (caller.strip().lower() or AI_BRAIN_APP_ID, __version__)
    with _PROFILE_REGISTER_LOCK:
        if cache_key in _REGISTERED_PROFILE_KEYS:
            return True

    register_fn = getattr(brain, "register_app_profile", None)
    if not callable(register_fn) or not _accepts_profile_argument(register_fn):
        return False

    profile = build_youtube_app_profile(brain_module=brain_module)
    if profile is None:
        return False

    try:
        register_fn(profile)
    except Exception as exc:
        logger.warning("AI-Brain app profile registration skipped (%s).", type(exc).__name__)
        return False

    with _PROFILE_REGISTER_LOCK:
        _REGISTERED_PROFILE_KEYS.add(cache_key)
    return True


def _format_caption_fallback(installed: str, latest: str, status: str) -> str:
    if status == "Update available" and latest:
        return f"AI-Brain `v{installed}` · Update available (`v{latest}`)"
    if status == "Up to date":
        return f"AI-Brain `v{installed}` · Up to date"
    return f"AI-Brain `v{installed}`"


def _format_warning_fallback(installed: str, latest: str, status: str) -> str | None:
    if status != "Update available":
        return None
    latest_tag = f"v{latest}" if latest else "latest"
    return (
        f"Outdated AI-Brain (`v{installed}` instead of `{latest_tag}`). "
        "Please run **Manage app -> Reboot app** in Streamlit Cloud."
    )


def _build_info_from_raw(raw: Any, mod: Any) -> AIBrainVersionInfo:
    installed = (
        str(getattr(raw, "installed_version", "") or "").strip()
        or str(getattr(mod, "__version__", "") or "").strip()
    )
    latest = str(getattr(raw, "latest_version", "") or "").strip()
    status_str = str(getattr(raw, "status", "") or "Unknown").strip()
    is_up_to_date = bool(getattr(raw, "is_up_to_date", status_str != "Update available"))

    caption = _format_caption_fallback(installed, latest, status_str)
    format_fn = getattr(mod, "format_version_caption", None)
    if callable(format_fn):
        try:
            caption = str(format_fn(raw) or caption)
        except (TypeError, AttributeError) as exc:
            logger.debug("Using fallback version caption formatter (%s).", type(exc).__name__)

    warning = _format_warning_fallback(installed, latest, status_str)
    warn_fn = getattr(mod, "build_stale_version_warning", None)
    if callable(warn_fn):
        try:
            warning = warn_fn(raw)
        except (TypeError, AttributeError) as exc:
            logger.debug("Using fallback version warning formatter (%s).", type(exc).__name__)

    return AIBrainVersionInfo(
        installed_version=installed,
        latest_version=latest,
        status=status_str,
        is_up_to_date=is_up_to_date,
        caption=caption,
        warning=warning,
    )


def resolve_version_info_from_brain(
    brain: Any,
    *,
    brain_module: Any = None,
) -> AIBrainVersionInfo | None:
    """Liest den Versionsstatus über `brain.get_version_status()` mit sauberem Fallback."""
    mod = brain_module if brain_module is not None else ai_brain
    get_status_fn = getattr(brain, "get_version_status", None)
    if callable(get_status_fn):
        return _build_info_from_raw(get_status_fn(), mod)

    installed = str(getattr(mod, "__version__", "") or "").strip()
    if not installed:
        return None
    return AIBrainVersionInfo(
        installed_version=installed,
        status="Unknown",
        is_up_to_date=True,
        caption=_format_caption_fallback(installed, "", "Unknown"),
        warning=None,
    )


def fetch_ai_brain_version_status(
    *,
    caller: str = AI_BRAIN_CALLER_NAME,
    brain_module: Any = None,
) -> AIBrainVersionInfo | None:
    """Verbindet mit AI-Brain, registriert das Profil idempotent und holt den Versionsstatus."""
    mod = brain_module if brain_module is not None else ai_brain
    is_cfg = getattr(mod, "is_configured", None)
    if mod is None or not callable(is_cfg) or not is_cfg():
        return None
    try:
        with mod.connect(caller=caller) as brain:
            register_app_profile_once(brain, caller=caller, brain_module=mod)
            return resolve_version_info_from_brain(brain, brain_module=mod)
    except Exception as exc:
        logger.warning("AI-Brain version status check failed (%s).", type(exc).__name__)
        return None
