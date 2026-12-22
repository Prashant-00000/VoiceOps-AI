# Voice AI Pipeline

## 1. End-to-End Flow

```text
Browser Microphone (MediaRecorder API) / Audio Upload
        ↓
Real RMS Audio-Level Meter (Web Audio AnalyserNode — zero fake waveforms)
        ↓
POST /api/v1/voice/conversations/{id}/turn
  • Rate limit (25 req/min/IP)
  • Redis atomic dedup (SET NX EX on client_turn_id)
  • Format + size + duration + binary magic-byte header validation
        ↓
Speech-to-Text: Groq Whisper (whisper-large-v3-turbo) or [MOCK STT]
  • Auto-detects code-switched Hinglish; hints 'en'/'hi' for English/Hindi
  • Temp audio deleted in finally block unless RETAIN_SYNTHETIC_AUDIO=true
        ↓
ConversationEngine (State Machine + Context Isolation + Input/Output Guardrails)
        ↓
Text-to-Speech: Configurable TTSProvider protocol (gTTS fallback / Mock WAV)
  • Receives ONLY the guardrail-validated final Message.content
  • Never synthesizes blocked unsafe raw LLM outputs
  • Gracefully degrades to text-only if TTS fails
        ↓
Audio Playback + Replay + Latency Breakdown UI
```

## 2. Verified Groq Whisper Specifications (Dec 2026)

- **Supported formats:** `flac`, `mp3`, `mp4`, `mpeg`, `mpga`, `m4a`, `ogg`, `wav`, `webm`.
- **Size limits:** 25 MB (Free Tier), 100 MB (Developer Tier). App default caps uploads at `MAX_AUDIO_UPLOAD_MB=10` and `MAX_DURATION_SECONDS=120`.
- **Pricing:** `whisper-large-v3-turbo` `$0.04/hr` (transcription only); `whisper-large-v3` `$0.111/hr` (transcription & translation).

## 3. Standalone Safety & Reliability

- `POST /api/v1/voice/synthesize` runs `inspect_agent_output()` to prevent callers from using TTS to synthesize threats or OTP/PIN phishing scripts.
- Browser states handle: microphone permission denied, unsupported browser, empty recording, network failure, TTS failure (text fallback), and duplicate audio submission (`HTTP 409`).

## 4. Honest Limitations

- **gTTS fallback** requires outbound internet access, has no SLA, and mispronounces mixed-script Hinglish words compared to neural commercial TTS.
- Turn-based push-to-talk only — **not** full-duplex real-time telephony, barge-in interruption handling, or outbound PSTN dialing.
- **Live audio-to-audio verification executed** (`scripts/real_voice_probe.py`): English (`3,675.5 ms` E2E), Hindi (`1,961.9 ms` E2E), and Hinglish (`3,097.8 ms` E2E) completed `gTTS → Groq whisper-large-v3-turbo → openai/gpt-oss-20b → guardrails → gTTS`.
