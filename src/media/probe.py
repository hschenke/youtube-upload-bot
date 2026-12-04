"""Video-Inspektion mit `ffprobe` (inkl. Rotations-Erkennung) und SHA-256-Hashing."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import requests

from src.config.constants import (
    FFMPEG_THUMBNAIL_TIMEOUT_SECONDS,
    FFPROBE_TIMEOUT_SECONDS,
    GEOCODING_CACHE_COORD_PRECISION,
    GEOCODING_MAX_RETRIES,
    GEOCODING_MIN_INTERVAL_SECONDS,
    GEOCODING_RETRY_BACKOFF_SECONDS,
    GEOCODING_TIMEOUT_SECONDS,
    GEOCODING_USER_AGENT,
    HASH_CHUNK_SIZE_BYTES,
    MAX_THUMBNAIL_BYTES,
    NOMINATIM_REVERSE_URL,
    THUMBNAIL_MAX_WIDTH,
)
from src.domain.exceptions import MediaProbeError
from src.domain.models import MediaProbeResult

_ISO6709_RE = re.compile(r"^\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_RETRYABLE_GEOCODE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_GEOCODE_LOCK = threading.Lock()
_GEOCODE_CACHE: dict[tuple[float, float], str] = {}
_LAST_GEOCODE_MONO: float = 0.0


def compute_file_sha256(file_path: Path) -> str:
    """Berechnet den SHA-256-Hash einer Videodatei speicherschonend per Chunk-Streaming."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(HASH_CHUNK_SIZE_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _parse_fps(raw_rate: str | None) -> float | None:
    if not raw_rate or raw_rate in {"0/0", "0"}:
        return None
    if "/" in raw_rate:
        num_str, den_str = raw_rate.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
            return round(num / den, 3) if den > 0 else None
        except ValueError:
            return None
    try:
        return round(float(raw_rate), 3)
    except ValueError:
        return None


def _extract_rotation_degrees(video_stream: dict[str, Any]) -> int:
    """Liest Rotations-Metadaten aus `tags.rotate` sowie `side_data_list[].rotation`."""
    tags = video_stream.get("tags")
    if isinstance(tags, dict) and tags.get("rotate") is not None:
        try:
            return int(float(tags["rotate"])) % 360
        except (ValueError, TypeError):
            pass

    for side_data in video_stream.get("side_data_list") or []:
        if not isinstance(side_data, dict):
            continue
        if side_data.get("rotation") is not None:
            try:
                return int(round(float(side_data["rotation"]))) % 360
            except (ValueError, TypeError):
                continue
    return 0


def parse_ffprobe_payload(payload: dict[str, Any], file_size_bytes: int = 0) -> MediaProbeResult:
    """Wandelt eine `ffprobe -print_format json`-Ausgabe in `MediaProbeResult` um."""
    streams = payload.get("streams")
    if not isinstance(streams, list):
        raise MediaProbeError("ffprobe lieferte keine gültige Stream-Liste.")

    video_stream = next(
        (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
        None,
    )
    if video_stream is None:
        raise MediaProbeError("Datei enthält keinen Video-Stream.")

    has_audio = any(isinstance(s, dict) and s.get("codec_type") == "audio" for s in streams)
    raw_width = int(video_stream.get("width") or 0)
    raw_height = int(video_stream.get("height") or 0)
    if raw_width <= 0 or raw_height <= 0:
        raise MediaProbeError("Ungültige Video-Abmessungen aus ffprobe.")

    rotation = _extract_rotation_degrees(video_stream)
    if abs(rotation) % 180 == 90:
        display_width, display_height = raw_height, raw_width
    else:
        display_width, display_height = raw_width, raw_height

    fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    raw_duration = video_stream.get("duration") or fmt.get("duration") or 0.0
    try:
        duration_seconds = round(float(raw_duration), 3)
    except (ValueError, TypeError) as exc:
        raise MediaProbeError("Ungültige Videolänge aus ffprobe.") from exc

    fmt_tags = fmt.get("tags") if isinstance(fmt.get("tags"), dict) else {}
    stream_tags = video_stream.get("tags") if isinstance(video_stream.get("tags"), dict) else {}
    creation_time = fmt_tags.get("creation_time") or stream_tags.get("creation_time")
    loc_lat, loc_lon, loc_name = _extract_location_tags(fmt_tags, stream_tags)

    fps = _parse_fps(video_stream.get("avg_frame_rate")) or _parse_fps(
        video_stream.get("r_frame_rate")
    )

    return MediaProbeResult(
        raw_width=raw_width,
        raw_height=raw_height,
        display_width=display_width,
        display_height=display_height,
        rotation_degrees=rotation,
        duration_seconds=duration_seconds,
        fps=fps,
        video_codec=str(video_stream.get("codec_name") or ""),
        has_audio=has_audio,
        creation_time=str(creation_time) if creation_time else None,
        file_size_bytes=file_size_bytes,
        location_lat=loc_lat,
        location_lon=loc_lon,
        location_name=loc_name,
    )


def parse_iso6709_location(raw: str | None) -> tuple[float, float] | None:
    """Parst ISO-6709-Koordinaten (z. B. `+52.5200+013.4050/`) mit Bereichsvalidierung."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    match = _ISO6709_RE.match(cleaned)
    if match is None:
        return None
    try:
        lat = float(match.group(1))
        lon = float(match.group(2))
    except ValueError:
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def _extract_location_tags(
    fmt_tags: dict[str, Any],
    stream_tags: dict[str, Any],
) -> tuple[float | None, float | None, str | None]:
    lowered: dict[str, str] = {}
    for source in (stream_tags, fmt_tags):
        for key, value in source.items():
            if value is not None:
                lowered[str(key).strip().lower()] = str(value).strip()

    raw_name = lowered.get("com.apple.quicktime.location.name") or lowered.get("location_name")
    clean_name = _CONTROL_CHARS_RE.sub("", raw_name).strip()[:120] if raw_name else None

    for coord_key in (
        "com.apple.quicktime.location.iso6709",
        "location",
        "location-eng",
        "xyz",
    ):
        coords = parse_iso6709_location(lowered.get(coord_key))
        if coords is not None:
            return coords[0], coords[1], clean_name or None
    return None, None, clean_name or None


def clear_geocode_cache() -> None:
    """Leert den In-Memory-Koordinaten-Cache und setzt das Rate-Limit-Tracking zurück."""
    global _LAST_GEOCODE_MONO
    with _GEOCODE_LOCK:
        _GEOCODE_CACHE.clear()
        _LAST_GEOCODE_MONO = 0.0


def _wait_nominatim_rate_limit() -> None:
    """Erzwingt mindestens `GEOCODING_MIN_INTERVAL_SECONDS` zwischen Nominatim-Aufrufen."""
    global _LAST_GEOCODE_MONO
    with _GEOCODE_LOCK:
        now = time.monotonic()
        elapsed = now - _LAST_GEOCODE_MONO
        if _LAST_GEOCODE_MONO > 0 and elapsed < GEOCODING_MIN_INTERVAL_SECONDS:
            time.sleep(GEOCODING_MIN_INTERVAL_SECONDS - elapsed)
        _LAST_GEOCODE_MONO = time.monotonic()


def _parse_nominatim_location(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None

    address = payload.get("address")
    parts: list[str] = []
    if isinstance(address, dict):
        place = (
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("municipality")
            or address.get("county")
        )
        state = address.get("state")
        country = address.get("country")
        for item in (place, state, country):
            cleaned = _CONTROL_CHARS_RE.sub("", str(item or "")).strip()
            if cleaned and cleaned not in parts:
                parts.append(cleaned)

    if not parts:
        display_name = _CONTROL_CHARS_RE.sub("", str(payload.get("display_name") or "")).strip()
        if display_name:
            parts = [seg.strip() for seg in display_name.split(",")[:2] if seg.strip()]

    joined = ", ".join(parts).strip()
    return joined[:120] if joined else None


def reverse_geocode_location(lat: float, lon: float) -> str | None:
    """Löst GPS-Koordinaten gecached, rate-limited & mit Retry über Nominatim auf."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None

    cache_key = (
        round(lat, GEOCODING_CACHE_COORD_PRECISION),
        round(lon, GEOCODING_CACHE_COORD_PRECISION),
    )
    with _GEOCODE_LOCK:
        cached = _GEOCODE_CACHE.get(cache_key)
    if cached is not None:
        return cached

    params = {
        "format": "jsonv2",
        "lat": f"{lat:.5f}",
        "lon": f"{lon:.5f}",
        "zoom": "10",
        "accept-language": "en",
    }
    headers = {"User-Agent": GEOCODING_USER_AGENT}

    for attempt in range(GEOCODING_MAX_RETRIES + 1):
        _wait_nominatim_rate_limit()
        try:
            resp = requests.get(
                NOMINATIM_REVERSE_URL,
                params=params,
                headers=headers,
                timeout=GEOCODING_TIMEOUT_SECONDS,
            )
        except requests.RequestException:
            if attempt < GEOCODING_MAX_RETRIES:
                time.sleep(GEOCODING_RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue
            return None

        if resp.status_code == 200:
            try:
                payload = resp.json()
            except ValueError:
                return None
            resolved = _parse_nominatim_location(payload)
            if resolved:
                with _GEOCODE_LOCK:
                    _GEOCODE_CACHE[cache_key] = resolved
            return resolved

        if resp.status_code in _RETRYABLE_GEOCODE_STATUS_CODES and attempt < GEOCODING_MAX_RETRIES:
            time.sleep(GEOCODING_RETRY_BACKOFF_SECONDS * (attempt + 1))
            continue
        return None

    return None


def resolve_probe_location_name(probe: MediaProbeResult | None) -> str | None:
    """Liefert den Ortsnamen aus Probe-Metadaten oder löst GPS-Koordinaten per Geocoding auf."""
    if probe is None:
        return None
    if probe.location_name and probe.location_name.strip():
        return probe.location_name.strip()[:120]
    if probe.location_lat is not None and probe.location_lon is not None:
        return reverse_geocode_location(probe.location_lat, probe.location_lon)
    return None


def probe_video_file(video_path: Path) -> MediaProbeResult:
    """Führt `ffprobe` sicher (`shell=False`) auf einer lokalen Videodatei aus."""
    if not video_path.exists():
        raise MediaProbeError(f"Videodatei existiert nicht: {video_path.name}")

    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    try:
        completed = subprocess.run(  # noqa: S603
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaProbeError(
            "ffprobe wurde nicht gefunden. Bitte `ffmpeg` installieren."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaProbeError(f"ffprobe Timeout nach {FFPROBE_TIMEOUT_SECONDS}s.") from exc

    if completed.returncode != 0 or not completed.stdout.strip():
        raise MediaProbeError(f"ffprobe fehlgeschlagen für '{video_path.name}'.")

    try:
        payload = json.loads(completed.stdout)
    except ValueError as exc:
        raise MediaProbeError("ffprobe lieferte ungültiges JSON.") from exc

    return parse_ffprobe_payload(payload, file_size_bytes=video_path.stat().st_size)


def extract_video_thumbnail_b64(video_path: Path) -> str | None:
    """Extrahiert ein kompaktes JPEG-Vorschaubild (<=256 KB) sicher per `ffmpeg`."""
    if not video_path.exists():
        return None

    for seek_time in ("00:00:01", "00:00:00"):
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            seek_time,
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={THUMBNAIL_MAX_WIDTH}:-2",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-q:v",
            "6",
            "pipe:1",
        ]
        try:
            completed = subprocess.run(  # noqa: S603
                cmd,
                shell=False,
                capture_output=True,
                timeout=FFMPEG_THUMBNAIL_TIMEOUT_SECONDS,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

        raw = completed.stdout
        if (
            completed.returncode == 0
            and raw
            and len(raw) <= MAX_THUMBNAIL_BYTES
            and raw.startswith(b"\xff\xd8")
        ):
            return base64.b64encode(raw).decode("ascii")

    return None
