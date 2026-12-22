"""Configurable Text-to-Speech (TTS) service with gTTS fallback & temp cleanup.

Limitations of gTTS fallback (documented honestly):
- Requires outbound internet access to Google Translate TTS endpoint.
- Mixed-language (Hinglish) pronunciation can sound robotic compared to commercial
  neural TTS voices.
- Not designed for real-time full-duplex streaming or barge-in telephony.

Designed behind the `TTSProvider` protocol so higher-quality providers
(e.g., ElevenLabs, Azure Speech, Cartesia) can be plugged in via `TTS_PROVIDER`.
"""

from __future__ import annotations

import base64
import logging
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.config import Settings, get_settings
from app.core.exceptions import VoiceOpsError
from app.services.speech_to_text import TEMP_AUDIO_DIR, cleanup_temp_audio

logger = logging.getLogger("voiceops.tts")

# Minimal valid silent WAV header (44 bytes) used strictly in mock test mode
_MOCK_WAV_BYTES = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
)


class TTSProviderError(VoiceOpsError):
    """Raised when text-to-speech synthesis fails."""


@dataclass
class SynthesisResult:
    audio_bytes: bytes
    mime_type: str
    provider: str  # gtts | mock | custom
    model_name: str
    latency_ms: float
    request_id: str
    estimated_cost_usd: float | None
    pricing_note: str
    limitation_note: str | None = None

    @property
    def audio_base64(self) -> str:
        return base64.b64encode(self.audio_bytes).decode("ascii")


class TTSProvider(Protocol):
    name: str

    def synthesize(self, text: str, language: str = "english") -> SynthesisResult:
        ...


def _map_gtts_lang(language: str) -> str:
    low = (language or "english").lower().strip()
    if low == "hindi":
        return "hi"
    if low == "hinglish":
        # gTTS Indian English ('en', tld='co.in') handles Latin-script Hinglish best
        return "en"
    return "en"


class GTTSProvider:
    """Basic gTTS fallback provider (requires internet access)."""

    name = "gtts"

    def synthesize(self, text: str, language: str = "english") -> SynthesisResult:
        if not text or not text.strip():
            raise TTSProviderError("Cannot synthesize empty text.")
        t0 = time.perf_counter()
        request_id = f"tts_{uuid.uuid4().hex[:14]}"
        settings = get_settings()
        TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            from gtts import gTTS

            lang_code = _map_gtts_lang(language)
            tld = "co.in" if language.lower() in ("hinglish", "english") else "com"
            tts = gTTS(text=text.strip(), lang=lang_code, tld=tld)
            with tempfile.NamedTemporaryFile(
                dir=TEMP_AUDIO_DIR, suffix=".mp3", prefix="tts_", delete=False
            ) as tmp:
                tmp_path = Path(tmp.name)
            tts.save(str(tmp_path))
            data = tmp_path.read_bytes()
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return SynthesisResult(
                audio_bytes=data,
                mime_type="audio/mpeg",
                provider="gtts",
                model_name=f"gtts-{lang_code}-{tld}",
                latency_ms=latency_ms,
                request_id=request_id,
                estimated_cost_usd=None,
                pricing_note="Free fallback (unofficial Google Translate TTS; no SLA).",
                limitation_note=(
                    "gTTS requires outbound network and may mispronounce mixed-language Hinglish."
                ),
            )
        except Exception as exc:
            raise TTSProviderError(f"gTTS synthesis failed: {exc}") from exc
        finally:
            cleanup_temp_audio(tmp_path, retain=settings.retain_synthetic_audio)


class MockTTSProvider:
    """Deterministic mock TTS provider returning a tiny silent WAV for tests."""

    name = "mock"

    def synthesize(self, text: str, language: str = "english") -> SynthesisResult:
        if not text or not text.strip():
            raise TTSProviderError("Cannot synthesize empty text.")
        return SynthesisResult(
            audio_bytes=_MOCK_WAV_BYTES,
            mime_type="audio/wav",
            provider="mock",
            model_name="mock_tts_silent",
            latency_ms=4.0,
            request_id=f"tts_mock_{uuid.uuid4().hex[:10]}",
            estimated_cost_usd=None,
            pricing_note="Mock silent WAV — excluded from real TTS latency metrics.",
            limitation_note="Mock audio is silent; not real speech synthesis.",
        )


def get_tts_provider(
    *, mock_mode: bool | None = None, settings: Settings | None = None
) -> TTSProvider:
    cfg = settings or get_settings()
    use_mock = cfg.mock_llm if mock_mode is None else mock_mode
    if use_mock or cfg.tts_provider.lower() == "mock":
        return MockTTSProvider()
    if cfg.tts_provider.lower() == "gtts":
        return GTTSProvider()
    raise TTSProviderError(
        f"Unsupported TTS_PROVIDER '{cfg.tts_provider}'. Supported: gtts, mock."
    )
