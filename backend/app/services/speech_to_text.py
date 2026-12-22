"""Speech-to-Text service (Groq Whisper integration + validated mock mode).

Verified Groq STT models & pricing (Dec 2026):
- whisper-large-v3-turbo: $0.04 / hour of audio (transcription only)
- whisper-large-v3:       $0.111 / hour of audio (multilingual transcription & translation)
Supported formats on Groq: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm.
"""

from __future__ import annotations

import logging
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.config import REPO_ROOT, Settings, get_settings
from app.core.exceptions import VoiceOpsError
from app.core.security import validate_audio_magic_bytes

logger = logging.getLogger("voiceops.stt")

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".wav", ".webm"}
)
VERIFIED_STT_HOURLY_USD: dict[str, float] = {
    "whisper-large-v3-turbo": 0.04,
    "whisper-large-v3": 0.111,
}
TEMP_AUDIO_DIR = REPO_ROOT / "backend" / "temp_audio"
MAX_DURATION_SECONDS = 120.0


class AudioValidationError(VoiceOpsError):
    """Raised when uploaded audio fails format, size, or emptiness validation."""


class STTProviderError(VoiceOpsError):
    """Raised when speech-to-text transcription fails."""


@dataclass
class TranscriptionResult:
    text: str
    language: str | None
    duration_seconds: float | None
    latency_ms: float
    provider: str  # groq | mock
    model_name: str
    request_id: str
    estimated_cost_usd: float | None
    pricing_note: str


def estimate_stt_cost_usd(
    model_name: str, duration_seconds: float | None
) -> tuple[float | None, str]:
    rate = VERIFIED_STT_HOURLY_USD.get(model_name)
    if rate is None or duration_seconds is None or duration_seconds < 0:
        return None, "Pricing unavailable (N/A) — duration or model pricing unknown."
    cost = (duration_seconds / 3600.0) * rate
    return round(cost, 8), "Estimated from Groq Whisper pricing (Dec 2026)."


def validate_audio_upload(
    *,
    filename: str,
    content: bytes,
    max_mb: int = 10,
    duration_seconds: float | None = None,
) -> str:
    """Validate audio extension, non-empty payload, size cap, and max duration."""
    if not content or len(content) == 0:
        raise AudioValidationError("Audio recording is empty (0 bytes).")

    ext = Path(filename or "recording.webm").suffix.lower() or ".webm"
    if ext not in SUPPORTED_AUDIO_EXTENSIONS:
        allowed = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
        raise AudioValidationError(
            f"Unsupported audio format '{ext}'. Supported formats: {allowed}."
        )

    max_bytes = max_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise AudioValidationError(
            f"Audio file exceeds maximum size limit of {max_mb} MB."
        )

    if duration_seconds is not None and duration_seconds > MAX_DURATION_SECONDS:
        raise AudioValidationError(
            f"Audio duration ({duration_seconds:.1f}s) exceeds maximum "
            f"{MAX_DURATION_SECONDS:.0f}s."
        )

    # Validate binary header signature so disguised non-audio files are rejected
    magic_ok, magic_detail = validate_audio_magic_bytes(content, ext)
    if not magic_ok:
        raise AudioValidationError(
            f"Malformed or spoofed audio content for '{ext}': {magic_detail}"
        )
    return ext


def _map_whisper_language(language_hint: str | None) -> str | None:
    if not language_hint:
        return None
    low = language_hint.lower().strip()
    if low in ("en", "english"):
        return "en"
    if low in ("hi", "hindi"):
        return "hi"
    # For hinglish (code-switched), let Whisper auto-detect rather than forcing Latin/Devanagari
    return None


def cleanup_temp_audio(path: Path | None, *, retain: bool = False) -> None:
    """Always remove temporary audio unless synthetic retention is explicitly enabled."""
    if path is None or retain:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError as exc:
        logger.warning("Failed to delete temp audio file %s: %s", path, exc)


def transcribe_audio_bytes(
    *,
    content: bytes,
    filename: str = "recording.webm",
    language_hint: str | None = None,
    duration_seconds: float | None = None,
    mock_mode: bool | None = None,
    settings: Settings | None = None,
) -> TranscriptionResult:
    """Validate and transcribe audio via Groq Whisper or explicitly labeled mock mode."""
    cfg = settings or get_settings()
    ext = validate_audio_upload(
        filename=filename,
        content=content,
        max_mb=cfg.max_audio_upload_mb,
        duration_seconds=duration_seconds,
    )
    use_mock = cfg.mock_llm if mock_mode is None else mock_mode
    request_id = f"stt_{uuid.uuid4().hex[:14]}"
    t0 = time.perf_counter()

    if use_mock:
        latency_ms = round((time.perf_counter() - t0) * 1000 + 12.0, 2)
        return TranscriptionResult(
            text="[MOCK STT — not real speech recognition] Haan, boliye.",
            language=language_hint or "hinglish",
            duration_seconds=duration_seconds or 1.5,
            latency_ms=latency_ms,
            provider="mock",
            model_name="mock_stt",
            request_id=request_id,
            estimated_cost_usd=None,
            pricing_note="Mock STT mode — excluded from real speech recognition metrics.",
        )

    if not cfg.groq_api_key.strip():
        raise STTProviderError(
            "GROQ_API_KEY is not configured for Groq Whisper speech-to-text."
        )

    TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=TEMP_AUDIO_DIR, suffix=ext, prefix="stt_", delete=False
        ) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)

        from groq import Groq

        client = Groq(
            api_key=cfg.groq_api_key,
            timeout=float(cfg.llm_timeout_seconds),
        )
        whisper_lang = _map_whisper_language(language_hint)
        with tmp_path.open("rb") as audio_file:
            kwargs: dict = {
                "file": (tmp_path.name, audio_file.read()),
                "model": cfg.stt_model,
                "response_format": "verbose_json",
            }
            if whisper_lang:
                kwargs["language"] = whisper_lang
            resp = client.audio.transcriptions.create(**kwargs)

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        text = (getattr(resp, "text", None) or "").strip()
        detected_lang = getattr(resp, "language", None) or language_hint
        dur = getattr(resp, "duration", None) or duration_seconds
        cost, note = estimate_stt_cost_usd(cfg.stt_model, dur)
        return TranscriptionResult(
            text=text,
            language=detected_lang,
            duration_seconds=float(dur) if dur is not None else None,
            latency_ms=latency_ms,
            provider="groq",
            model_name=cfg.stt_model,
            request_id=request_id,
            estimated_cost_usd=cost,
            pricing_note=note,
        )
    except AudioValidationError:
        raise
    except Exception as exc:
        raise STTProviderError(f"Groq Whisper transcription failed: {exc}") from exc
    finally:
        cleanup_temp_audio(tmp_path, retain=cfg.retain_synthetic_audio)
