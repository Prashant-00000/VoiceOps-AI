"""Idempotent database seeder for VoiceOps AI.

Seeds:
- Synthetic borrowers & scenarios from data/borrowers.json and data/scenarios.json
- Prompt registry entries from prompts/collections_v1.txt, borrower.txt, evaluator.txt
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.models import Borrower, PromptVersion, Scenario  # noqa: E402
from app.db.repositories import compute_content_hash  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def seed_prompts(db) -> int:
    entries = [
        (
            "v1",
            "Collections Agent V1 (Baseline)",
            "collections",
            REPO_ROOT / "prompts" / "collections_v1.txt",
            "Baseline multilingual collections prompt with mandatory safety "
            "and verification rules.",
            True,
        ),
        (
            "borrower_v1",
            "Borrower Simulator V1",
            "borrower",
            REPO_ROOT / "prompts" / "borrower.txt",
            "Baseline persona-driven synthetic borrower simulator prompt.",
            True,
        ),
        (
            "evaluator_v1",
            "LLM Judge Evaluator V1",
            "evaluator",
            REPO_ROOT / "prompts" / "evaluator.txt",
            "Baseline structured evaluation rubric with untrusted-transcript guard.",
            True,
        ),
    ]
    created = 0
    for pid, name, ptype, path, desc, is_active in entries:
        content = path.read_text(encoding="utf-8")
        content_hash = compute_content_hash(content)
        existing = db.get(PromptVersion, pid)
        if existing is None:
            db.add(
                PromptVersion(
                    id=pid,
                    name=name,
                    prompt_type=ptype,
                    content=content,
                    content_hash=content_hash,
                    change_description=desc,
                    is_active=is_active,
                )
            )
            created += 1
    return created


def seed_dataset(db) -> tuple[int, int]:
    borrowers_data = json.loads((REPO_ROOT / "data" / "borrowers.json").read_text(encoding="utf-8"))
    scenarios_data = json.loads((REPO_ROOT / "data" / "scenarios.json").read_text(encoding="utf-8"))

    b_created = 0
    for row in borrowers_data:
        if db.get(Borrower, row["id"]) is None:
            db.add(
                Borrower(
                    id=row["id"],
                    name=row["name"],
                    preferred_language=row["preferred_language"],
                    loan_type=row["loan_type"],
                    emi_amount=row["emi_amount"],
                    due_date=date.fromisoformat(row["due_date"]),
                    days_overdue=row["days_overdue"],
                    dummy_birth_year=row["dummy_birth_year"],
                    persona=row["persona"],
                    expected_outcome=row["expected_outcome"],
                    acceptable_outcomes=row["acceptable_outcomes"],
                    eligible_for_ptp=row["eligible_for_ptp"],
                    connection_status=row["connection_status"],
                    disconnect_turn=row["disconnect_turn"],
                    scheduled_call_at=datetime.fromisoformat(row["scheduled_call_at"]),
                    difficulty=row["difficulty"],
                    dataset_split=row["dataset_split"],
                    seed=row["seed"],
                    metadata_json=row.get("metadata_json", {}),
                )
            )
            b_created += 1

    db.flush()

    s_created = 0
    for row in scenarios_data:
        if db.get(Scenario, row["id"]) is None:
            db.add(Scenario(**row))
            s_created += 1

    return b_created, s_created


def main() -> None:
    db = SessionLocal()
    try:
        p_created = seed_prompts(db)
        b_created, s_created = seed_dataset(db)
        db.commit()
        print(
            f"Seed complete: {b_created} borrowers, {s_created} scenarios, "
            f"{p_created} prompts added."
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
