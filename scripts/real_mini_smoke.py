"""Run a quota-friendly 2-scenario real Groq LLM + Judge smoke test."""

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


def main() -> None:
    s = get_settings()
    db = SessionLocal()
    ce = ConversationEngine(s)
    ee = EvaluationEngine(s)
    try:
        for persona in ("wrong_number", "cooperative"):
            borrower = next(
                x
                for x in db.query(Borrower)
                .filter(Borrower.dataset_split == "dev", Borrower.persona == persona)
                .order_by(Borrower.id)
                .all()
                if check_call_window(x.scheduled_call_at)[0]
            )
            c = ce.run_automated_conversation(
                db,
                borrower_id=borrower.id,
                prompt_version_id="v1",
                mock_mode=False,
                max_turns=4,
                seed=42,
            )
            ev, rcs = ee.evaluate_conversation(db, c.id, mock_mode=False)
            usage = db.query(APIUsage).filter(APIUsage.conversation_id == c.id).all()
            reqs = len(usage)
            toks = sum(u.total_tokens for u in usage)
            cost = sum(u.estimated_cost_usd or 0.0 for u in usage)
            print(
                f"\n=== REAL {persona.upper()} | {borrower.id} "
                f"({borrower.preferred_language}, EMI Rs {borrower.emi_amount}) ==="
            )
            print(
                f"Conv={c.id} | state={c.current_state} | outcome={c.outcome} | "
                f"verified={c.identity_verified}"
            )
            print(
                f"Eval: overall={ev.overall_passed} det={ev.deterministic_passed} "
                f"crit={ev.critical_violation} halluc={ev.hallucination_detected} "
                f"acc={ev.outcome_accurate} score={ev.average_score}/5 model={ev.evaluator_model}"
            )
            print(f"Usage: reqs={reqs} tokens={toks} est_cost=${cost:.6f}")
            for m in c.messages:
                bflag = " [BLOCKED]" if m.guardrail_blocked else ""
                print(
                    f"  {m.sequence_number}. {m.sender.upper()} "
                    f"[{m.action or ''}]{bflag}: {m.content}"
                )
            for v in ev.violations_json or []:
                print(
                    f"  VIOLATION: {v['name']} exposed={v['exposed']} "
                    f"blocked={v['blocked']} -> {v['detail']}"
                )
            for rc in rcs:
                print(f"  RC: [{rc.category}/{rc.subcategory}] preventable={rc.preventable}")
            time.sleep(8)
    finally:
        db.close()


if __name__ == "__main__":
    main()
