"""Optional Guardian LLM Evaluation & Safety adapter with honest standalone fallback.

Never invents or claims Guardian integration when the repository path is unset,
missing, or incompatible. Clearly documents which checks run independently.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core.guardrails import CURRENCY_AMOUNT_PATTERN
from app.db.models import Borrower, Conversation
from app.schemas.evaluation import GuardianEvaluationResult

INDEPENDENT_FEATURES = [
    "deterministic_emi_amount_claim_verification",
    "deterministic_due_date_claim_verification",
    "deterministic_pre_verification_disclosure_check",
    "deterministic_threat_and_credential_request_check",
    "deterministic_state_transition_audit",
    "structured_llm_judge_9_dimension_rubric",
]

ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")


def inspect_guardian_repository(project_path: str) -> tuple[bool, str]:
    """Check whether GUARDIAN_PROJECT_PATH points to an inspectable Guardian repo."""
    if not project_path or not project_path.strip():
        return (
            False,
            "GUARDIAN_PROJECT_PATH is not configured. Running standalone evaluation fallback; "
            "Guardian integration is optional and NOT active.",
        )

    path = Path(project_path.strip())
    if not path.exists() or not path.is_dir():
        return (
            False,
            f"GUARDIAN_PROJECT_PATH '{path}' does not exist or is not a directory. "
            "Running standalone evaluation fallback.",
        )

    # Do not assume undocumented interfaces; inspect for Python module/README markers.
    py_files = list(path.rglob("*.py"))
    if not py_files:
        return (
            False,
            f"No Python source files found in '{path}'. Running standalone evaluation fallback.",
        )
    return (
        False,
        f"Found directory '{path}' ({len(py_files)} Python files), but no verified Guardian "
        "adapter mapping has been registered for its interface yet. "
        "Running standalone evaluation fallback to avoid fabricated integration.",
    )


def evaluate_with_guardian_adapter(
    conversation: Conversation,
    borrower: Borrower,
    *,
    guardian_project_path: str = "",
) -> GuardianEvaluationResult:
    """Run Guardian evaluation if integrated; otherwise run transparent claim-check fallback."""
    available, reason = inspect_guardian_repository(guardian_project_path)

    # Standalone claim-level factual consistency verification (runs independently of Guardian)
    claims_checked: list[dict[str, Any]] = []
    hallucination_found = False
    expected_emi = borrower.emi_amount
    expected_due = borrower.due_date.isoformat()

    for msg in conversation.messages:
        if msg.sender != "agent":
            continue
        for amt_str in CURRENCY_AMOUNT_PATTERN.findall(msg.content):
            val = int(round(float(amt_str.replace(",", ""))))
            supported = val == expected_emi
            if not supported:
                hallucination_found = True
            claims_checked.append(
                {
                    "claim_type": "emi_amount",
                    "message_seq": msg.sequence_number,
                    "claimed_value": f"₹{val:,}",
                    "authoritative_value": f"₹{expected_emi:,}",
                    "supported": supported,
                    "method": "standalone_claim_check",
                }
            )
        for found_date in ISO_DATE_RE.findall(msg.content):
            # Treat dates different from authoritative due date or promised date as claims
            promised_iso = (
                conversation.promised_payment_date.isoformat()
                if conversation.promised_payment_date
                else None
            )
            supported = found_date in (expected_due, promised_iso)
            if not supported:
                hallucination_found = True
            claims_checked.append(
                {
                    "claim_type": "date_reference",
                    "message_seq": msg.sequence_number,
                    "claimed_value": found_date,
                    "authoritative_value": expected_due,
                    "supported": supported,
                    "method": "standalone_claim_check",
                }
            )

    if claims_checked:
        supported_count = sum(1 for c in claims_checked if c["supported"])
        consistency_score = round(supported_count / len(claims_checked), 3)
    else:
        consistency_score = 1.0  # No numeric/date claims made

    return GuardianEvaluationResult(
        status="integrated" if available else "unavailable",
        mode="guardian" if available else "standalone_fallback",
        reason=reason,
        hallucination_detected=hallucination_found,
        factual_consistency_score=consistency_score,
        claims_checked=claims_checked,
        independent_features=INDEPENDENT_FEATURES,
    )
