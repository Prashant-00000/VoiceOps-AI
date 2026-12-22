"""Reproducible paired experiment helpers & API budget/cost estimator."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Borrower
from app.services.llm_client import estimate_llm_cost_usd


def compute_dataset_hash(borrowers: list[Borrower]) -> str:
    """Compute deterministic SHA-256 hash over the borrower cohort and call conditions."""
    canonical = [
        {
            "id": b.id,
            "language": b.preferred_language,
            "loan_type": b.loan_type,
            "emi_amount": b.emi_amount,
            "due_date": b.due_date.isoformat(),
            "persona": b.persona,
            "eligible_for_ptp": b.eligible_for_ptp,
            "connection_status": b.connection_status,
            "disconnect_turn": b.disconnect_turn,
            "scheduled_call_at": b.scheduled_call_at.isoformat(),
            "dataset_split": b.dataset_split,
        }
        for b in sorted(borrowers, key=lambda x: x.id)
    ]
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def estimate_experiment_budget(
    db: Session,
    *,
    dataset_split: str = "dev",
    sample_size: int | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Estimate Groq API requests, token consumption, cost, and rate-limit footprint.

    Assumptions are explicitly printed and labeled as rough planning estimates.
    """
    cfg = settings or get_settings()
    stmt = select(Borrower).where(Borrower.dataset_split == dataset_split).order_by(Borrower.id)
    borrowers = list(db.execute(stmt).scalars().all())
    if sample_size is not None and sample_size > 0:
        borrowers = borrowers[:sample_size]

    connected = sum(1 for b in borrowers if b.connection_status == "connected")
    # Conservative per-connected-call averages:
    # - Collections agent: ~3 LLM calls (450 in + 90 out tokens each)
    # - Borrower simulator: ~3 LLM calls (250 in + 45 out tokens each)
    # - LLM Judge evaluator: 1 LLM call (950 in + 220 out tokens)
    agent_reqs = connected * 3
    borrower_reqs = connected * 3
    judge_reqs = connected * 1
    total_reqs = agent_reqs + borrower_reqs + judge_reqs

    agent_in, agent_out = agent_reqs * 450, agent_reqs * 90
    borr_in, borr_out = borrower_reqs * 250, borrower_reqs * 45
    judge_in, judge_out = judge_reqs * 950, judge_reqs * 220

    agent_cost, agent_note = estimate_llm_cost_usd(cfg.llm_model, agent_in, agent_out)
    borr_cost, _ = estimate_llm_cost_usd(cfg.borrower_model, borr_in, borr_out)
    judge_cost, judge_note = estimate_llm_cost_usd(cfg.evaluator_model, judge_in, judge_out)

    total_cost: float | None = None
    if None not in (agent_cost, borr_cost, judge_cost):
        total_cost = round((agent_cost or 0) + (borr_cost or 0) + (judge_cost or 0), 4)

    return {
        "dataset_split": dataset_split,
        "dataset_hash": compute_dataset_hash(borrowers),
        "total_scenarios": len(borrowers),
        "connected_scenarios": connected,
        "models": {
            "collections": cfg.llm_model,
            "borrower": cfg.borrower_model,
            "evaluator": cfg.evaluator_model,
        },
        "estimated_requests": {
            "collections_agent": agent_reqs,
            "borrower_simulator": borrower_reqs,
            "llm_judge": judge_reqs,
            "total": total_reqs,
        },
        "estimated_tokens": {
            "input": agent_in + borr_in + judge_in,
            "output": agent_out + borr_out + judge_out,
            "total": agent_in + borr_in + judge_in + agent_out + borr_out + judge_out,
        },
        "estimated_cost_usd": total_cost,
        "pricing_note": agent_note if total_cost is not None else f"N/A ({judge_note})",
        "rate_limit_note": (
            "Groq Developer Plan limits: ~1K RPM / ~250K TPM on gpt-oss-120b. "
            "Recommended MAX_CONCURRENT_CALLS=2–3 with exponential backoff + jitter."
        ),
        "limitation_note": (
            "Estimates assume ~3 borrower/agent turns per connected call; actual usage "
            "varies by scenario length and retries."
        ),
    }
