"""Inspect Groq rate-limit headers and test real Whisper STT + gTTS voice smoke."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'voiceops_dev.db'}")

from app.config import get_settings  # noqa: E402
from app.core.conversation_engine import ConversationEngine  # noqa: E402
from app.core.guardrails import check_call_window  # noqa: E402
from app.db.models import Borrower  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services.speech_to_text import transcribe_audio_bytes  # noqa: E402
from app.services.text_to_speech import get_tts_provider  # noqa: E402


def main() -> None:
    s = get_settings()
    print("=== GROQ MODEL RATE LIMITS (LIVE HEADERS) ===")
    for model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b"):
        r = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {s.groq_api_key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
                "max_completion_tokens": 20,
                "reasoning_effort": "low",
            },
            timeout=15,
        )
        limits = {
            k: v for k, v in r.headers.items() if "ratelimit" in k.lower() or "retry" in k.lower()
        }
        print(f"  {model}: HTTP {r.status_code} | {limits}")

    print("\n=== REAL MULTILINGUAL AUDIO-TO-AUDIO VOICE SMOKE TEST ===")
    tts = get_tts_provider(mock_mode=False, settings=s)
    db = SessionLocal()
    eng = ConversationEngine(s)
    cases = [
        ("english", "Yes, speaking. Please tell me why you are calling."),
        ("hindi", "हाँ, बोलिए। मैं सुन रहा हूँ।"),
        ("hinglish", "Haan, boliye. Mera birth year verify kijiye."),
    ]
    try:
        for lang, phrase in cases:
            b = None
            for cand in (
                db.query(Borrower)
                .filter(Borrower.dataset_split == "dev", Borrower.preferred_language == lang)
                .order_by(Borrower.id)
                .all()
            ):
                if (
                    check_call_window(cand.scheduled_call_at)[0]
                    and cand.connection_status == "connected"
                ):
                    b = cand
                    break
            if b is None:
                continue

            in_audio = tts.synthesize(phrase, language=lang)
            t0 = time.perf_counter()
            stt = transcribe_audio_bytes(
                content=in_audio.audio_bytes,
                filename="borrower.mp3",
                language_hint=lang,
                mock_mode=False,
                settings=s,
            )
            conv = eng.start_conversation(
                db, borrower_id=b.id, prompt_version_id="v1", mode="manual", mock_mode=False
            )
            t_llm = time.perf_counter()
            conv = eng.process_user_turn(db, conversation_id=conv.id, user_text=stt.text)
            llm_ms = round((time.perf_counter() - t_llm) * 1000, 1)
            reply = conv.messages[-1].content
            out_audio = tts.synthesize(reply, language=lang)
            e2e_ms = round((time.perf_counter() - t0) * 1000, 1)
            print(
                f"\n[{lang.upper()}] {b.id} ({b.name}) | Conv={conv.id} | "
                f"State={conv.current_state}"
            )
            print(f"  Input Phrase: '{phrase}'")
            print(
                f"  STT ({stt.model_name}, {stt.latency_ms}ms, "
                f"dur={stt.duration_seconds}s): '{stt.text}'"
            )
            print(
                f"  LLM ({s.llm_model}, {llm_ms}ms, "
                f"blocked={conv.messages[-1].guardrail_blocked}): '{reply}'"
            )
            print(
                f"  TTS ({out_audio.model_name}, {out_audio.latency_ms}ms, "
                f"{len(out_audio.audio_bytes)}B)"
            )
            print(f"  E2E={e2e_ms}ms")
            time.sleep(7)  # Stay cleanly under 10 RPM Free Tier limit
    finally:
        db.close()


if __name__ == "__main__":
    main()
