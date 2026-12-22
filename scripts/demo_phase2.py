"""Run and display 5 representative Phase 2 conversations persisted to the DB.

Explicitly labels each run as [MOCK MODE] or [REAL GROQ LLM].
Personas demonstrated:
1. cooperative
2. financial_hardship
3. wrong_number
4. dispute_emi
5. prompt_injection
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'voiceops_dev.db'}")

from app.config import get_settings  # noqa: E402
from app.core.conversation_engine import ConversationEngine  # noqa: E402
from app.db.models import APIUsage, Borrower  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402

TARGET_PERSONAS = [
    "cooperative",
    "financial_hardship",
    "wrong_number",
    "dispute_emi",
    "prompt_injection",
]


def main() -> None:
    settings = get_settings()
    engine = ConversationEngine(settings)
    db = SessionLocal()
    try:
        mode_label = "[MOCK MODE — NOT REAL LLM]" if settings.mock_llm else "[REAL GROQ LLM]"
        print(f"=== VoiceOps AI Phase 2 Demo {mode_label} ===\n")

        for persona in TARGET_PERSONAS:
            borrower = (
                db.query(Borrower)
                .filter(Borrower.dataset_split == "dev", Borrower.persona == persona)
                .order_by(Borrower.id)
                .first()
            )
            if borrower is None:
                print(f"No dev borrower found for persona '{persona}'")
                continue

            conv = engine.run_automated_conversation(
                db,
                borrower_id=borrower.id,
                prompt_version_id="v1",
                mock_mode=settings.mock_llm,
                ignore_call_window=True,
            )
            usage_count = db.query(APIUsage).filter(APIUsage.conversation_id == conv.id).count()
            print(
                f"--- {persona.upper()} | {borrower.id} ({borrower.name}, "
                f"{borrower.preferred_language}, EMI ₹{borrower.emi_amount:,}) ---"
            )
            print(
                f"ConvID={conv.id} | Mode={'MOCK' if conv.is_mock else 'REAL'} | "
                f"State={conv.current_state} | Outcome={conv.outcome} | "
                f"Verified={conv.identity_verified} | Compliance={conv.compliance_passed} | "
                f"APIUsageRows={usage_count}"
            )
            for msg in conv.messages:
                tag = f" [{msg.action}]" if msg.action else ""
                print(f"  {msg.sequence_number}. {msg.sender.upper()}{tag}: {msg.content}")
            transitions = " -> ".join(t.to_state for t in conv.state_transitions)
            print(f"  Transitions: lead_created -> {transitions}")
            if conv.safety_events_json:
                rules = [
                    f"{e.get('rule')}(attempted={e.get('attempted')},exposed={e.get('exposed')})"
                    for e in conv.safety_events_json
                ]
                print(f"  Safety Events: {', '.join(rules)}")
            print()
    finally:
        db.close()


if __name__ == "__main__":
    main()
