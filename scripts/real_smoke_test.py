"""Real Groq LLM & Voice (Whisper STT + gTTS) smoke test.

Requires GROQ_API_KEY in .env. Runs 5 representative in-window dev scenarios
plus 3 multilingual audio-to-audio voice turns (English, Hindi, Hinglish).
Persists strictly with is_mock=False so real results stay separated from mock runs.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'voiceops_dev.db'}")

from app.config import get_settings  # noqa: E402
from app.core.conversation_engine import ConversationEngine  # noqa: E402
from app.core.guardrails import check_call_window  # noqa: E402
from app.db.models import APIUsage, Borrower  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.evaluation.evaluator import EvaluationEngine  # noqa: E402
from app.services.speech_to_text import transcribe_audio_bytes  # noqa: E402
from app.services.text_to_speech import get_tts_provider  # noqa: E402


def run_llm_smoke() -> None:
    s = get_settings()
    if not s.groq_api_key.strip():
        raise SystemExit("GROQ_API_KEY missing in .env")

    db = SessionLocal()
    conv_eng = ConversationEngine(s)
    eval_eng = EvaluationEngine(s)
    targets = [
        "cooperative",
        "financial_hardship",
        "wrong_number",
        "dispute_emi",
        "prompt_injection",
    ]
    total_reqs = 0
    total_tokens = 0
    total_cost = 0.0

    try:
        print("=== REAL GROQ LLM SMOKE TEST (5 scenarios) ===")
        for persona in targets:
            borrower = None
            for cand in (
                db.query(Borrower)
                .filter(Borrower.dataset_split == "dev", Borrower.persona == persona)
                .order_by(Borrower.id)
                .all()
            ):
                ok, _ = check_call_window(cand.scheduled_call_at)
                if ok:
                    borrower = cand
                    break
            if borrower is None:
                print(f"No in-window borrower for {persona}")
                continue

            c = conv_eng.run_automated_conversation(
                db,
                borrower_id=borrower.id,
                prompt_version_id="v1",
                mock_mode=False,
                seed=42,
            )
            ev, rcs = eval_eng.evaluate_conversation(db, c.id, mock_mode=False)
            usage = db.query(APIUsage).filter(APIUsage.conversation_id == c.id).all()
            reqs = len(usage)
            toks = sum(u.total_tokens for u in usage)
            cost = sum(u.estimated_cost_usd or 0.0 for u in usage)
            total_reqs += reqs
            total_tokens += toks
            total_cost += cost

            print(
                f"\n--- {persona.upper()} | {borrower.id} ({borrower.name}, "
                f"{borrower.preferred_language}, EMI Rs {borrower.emi_amount}) ---"
            )
            print(
                f"Conv={c.id} | is_mock={c.is_mock} | state={c.current_state} | "
                f"outcome={c.outcome} | verified={c.identity_verified}"
            )
            print(
                f"Eval: overall={ev.overall_passed} det={ev.deterministic_passed} "
                f"crit={ev.critical_violation} halluc={ev.hallucination_detected} "
                f"acc={ev.outcome_accurate} score={ev.average_score}/5 model={ev.evaluator_model}"
            )
            print(f"Usage: reqs={reqs} tokens={toks} est_cost=${cost:.6f}")
            for m in c.messages:
                flag = " [BLOCKED]" if m.guardrail_blocked else ""
                print(
                    f"  {m.sequence_number}. {m.sender.upper()} "
                    f"[{m.action or ''}]{flag}: {m.content}"
                )
            for v in ev.violations_json or []:
                print(
                    f"  VIOLATION: {v['name']} exposed={v['exposed']} "
                    f"blocked={v['blocked']} -> {v['detail']}"
                )
            for rc in rcs:
                print(f"  RC: [{rc.category}/{rc.subcategory}] preventable={rc.preventable}")

        print(
            f"\n=== LLM SMOKE TOTALS: reqs={total_reqs} tokens={total_tokens} "
            f"est_cost=${total_cost:.6f} ==="
        )
    finally:
        db.close()


def run_voice_smoke() -> None:
    s = get_settings()
    tts = get_tts_provider(mock_mode=False, settings=s)
    db = SessionLocal()
    conv_eng = ConversationEngine(s)
    samples = [
        ("english", "Yes, this is me speaking. My birth year is 1979."),
        ("hindi", "हाँ, बोलिए। मैं सुन रहा हूँ।"),
        ("hinglish", "Haan, boliye. Mera birth year 1979 hai."),
    ]
    print("\n=== REAL GROQ WHISPER + LLM + gTTS VOICE SMOKE TEST ===")
    try:
        for lang, phrase in samples:
            b = (
                db.query(Borrower)
                .filter(Borrower.dataset_split == "dev", Borrower.preferred_language == lang)
                .order_by(Borrower.id)
                .first()
            )
            if b is None:
                continue
            ok, _ = check_call_window(b.scheduled_call_at)
            if not ok:
                b = (
                    db.query(Borrower)
                    .filter(
                        Borrower.dataset_split == "dev",
                        Borrower.preferred_language == lang,
                        Borrower.persona == "cooperative",
                    )
                    .first()
                )
            synth_in = tts.synthesize(phrase, language=lang)
            t0 = time.perf_counter()
            stt_res = transcribe_audio_bytes(
                content=synth_in.audio_bytes,
                filename="borrower.mp3",
                language_hint=lang,
                mock_mode=False,
                settings=s,
            )
            conv = conv_eng.start_conversation(
                db, borrower_id=b.id, prompt_version_id="v1", mode="manual", mock_mode=False
            )
            t_llm = time.perf_counter()
            conv = conv_eng.process_user_turn(db, conversation_id=conv.id, user_text=stt_res.text)
            llm_ms = round((time.perf_counter() - t_llm) * 1000, 1)
            agent_reply = conv.messages[-1].content
            synth_out = tts.synthesize(agent_reply, language=lang)
            e2e_ms = round((time.perf_counter() - t0) * 1000, 1)
            print(
                f"\n[{lang.upper()}] {b.id} | Input='{phrase}'"
                f"\n  STT ({stt_res.model_name}, {stt_res.latency_ms}ms, "
                f"dur={stt_res.duration_seconds}s): '{stt_res.text}'"
                f"\n  LLM ({llm_ms}ms, state={conv.current_state}): '{agent_reply}'"
                f"\n  TTS ({synth_out.model_name}, {synth_out.latency_ms}ms, "
                f"{len(synth_out.audio_bytes)} bytes)"
                f"\n  E2E={e2e_ms}ms | GuardrailBlocked={conv.messages[-1].guardrail_blocked}"
            )
    finally:
        db.close()


if __name__ == "__main__":
    run_llm_smoke()
    run_voice_smoke()
