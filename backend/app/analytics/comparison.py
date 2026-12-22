"""Paired experiment comparison utilities with Wilson CIs & regression detection.

Enforces apples-to-apples comparisons:
- Warns if comparing mock vs real experiments or mismatched dataset splits/cohorts.
- Computes percentage-point (pp) changes and relative changes (N/A on zero baseline).
- Flags safety, compliance, hallucination, accuracy, conversion & latency regressions.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel
from app.analytics.metrics import query_api_usage_and_latency
from app.db.models import Conversation, Experiment


def paired_discordant_ci_95(
    pairs: list[tuple[bool, bool]],
) -> dict[str, Any]:
    """Compute paired binary difference (p_B - p_A) and Wald 95% CI from matched pairs.

    Properly accounts for paired observations using discordant counts (b, c):
      b = A False, B True  (gains)
      c = A True,  B False (regressions)
      SE = sqrt((b + c) - (b - c)^2 / n) / n
    """
    n = len(pairs)
    if n <= 0:
        return {
            "n_pairs": 0,
            "gains": 0,
            "losses": 0,
            "diff_pp": None,
            "ci95_pp": [None, None],
            "mcnemar_chi2": None,
        }
    b = sum(1 for a, bb in pairs if (not a) and bb)
    c = sum(1 for a, bb in pairs if a and (not bb))
    diff = (b - c) / n
    var_num = (b + c) - ((b - c) ** 2) / n
    se = math.sqrt(max(0.0, var_num)) / n
    z = 1.959964
    lo = round((diff - z * se) * 100.0, 2)
    hi = round((diff + z * se) * 100.0, 2)
    mcnemar_chi2 = round(((abs(b - c) - 1) ** 2) / (b + c), 3) if (b + c) > 0 else 0.0
    return {
        "n_pairs": n,
        "gains": b,
        "losses": c,
        "diff_pp": round(diff * 100.0, 2),
        "ci95_pp": [lo, hi],
        "mcnemar_chi2": mcnemar_chi2,
    }


def wilson_ci_95(successes: int, total: int) -> tuple[float | None, float | None]:
    """Compute 95% Wilson score confidence interval in percentage (0–100)."""
    if total <= 0:
        return None, None
    z = 1.959964
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2 * total)) / denom
    half = (z * math.sqrt((p * (1 - p) + (z * z) / (4 * total)) / total)) / denom
    return round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)


def _metric_delta(
    base_val: float | None,
    new_val: float | None,
    *,
    higher_is_better: bool = True,
    is_percentage: bool = True,
) -> dict[str, Any]:
    if base_val is None or new_val is None:
        return {
            "baseline": base_val,
            "candidate": new_val,
            "absolute_change": None,
            "absolute_display": "N/A",
            "relative_change_pct": None,
            "relative_display": "N/A",
            "regressed": False,
        }
    diff = round(new_val - base_val, 2)
    rel = round((diff / base_val) * 100.0, 2) if base_val != 0 else None
    regressed = (diff < 0) if higher_is_better else (diff > 0)
    unit = "pp" if is_percentage else ""
    return {
        "baseline": base_val,
        "candidate": new_val,
        "absolute_change": diff,
        "absolute_display": f"{diff:+.2f}{unit}",
        "relative_change_pct": rel,
        "relative_display": f"{rel:+.2f}%" if rel is not None else "N/A",
        "regressed": regressed,
    }


def compare_experiments(db: Session, exp_a_id: str, exp_b_id: str) -> dict[str, Any]:
    """Compare baseline experiment A against candidate experiment B on identical cohorts."""
    exp_a = db.get(Experiment, exp_a_id)
    exp_b = db.get(Experiment, exp_b_id)
    if exp_a is None:
        raise ValueError(f"Experiment '{exp_a_id}' not found.")
    if exp_b is None:
        raise ValueError(f"Experiment '{exp_b_id}' not found.")

    warnings: list[str] = []
    if exp_a.is_mock != exp_b.is_mock:
        warnings.append(
            "CRITICAL: Cannot validly compare a MOCK experiment against a REAL LLM experiment."
        )
    if exp_a.dataset_split != exp_b.dataset_split:
        warnings.append(
            f"Split mismatch: '{exp_a.dataset_split}' vs '{exp_b.dataset_split}'."
        )
    if exp_a.collections_model != exp_b.collections_model:
        warnings.append(
            f"Model mismatch: '{exp_a.collections_model}' vs '{exp_b.collections_model}'."
        )

    cohorts_a = set(
        db.execute(select(Conversation.borrower_id).where(Conversation.experiment_id == exp_a.id))
        .scalars()
        .all()
    )
    cohorts_b = set(
        db.execute(select(Conversation.borrower_id).where(Conversation.experiment_id == exp_b.id))
        .scalars()
        .all()
    )
    common = cohorts_a & cohorts_b
    only_a = sorted(cohorts_a - cohorts_b)
    only_b = sorted(cohorts_b - cohorts_a)
    if only_a or only_b:
        warnings.append(
            f"Cohort difference detected: {len(only_a)} only in A, {len(only_b)} only in B."
        )

    fa = query_conversion_funnel(
        db, AnalyticsFilters(experiment_id=exp_a.id, is_mock=exp_a.is_mock)
    )
    fb = query_conversion_funnel(
        db, AnalyticsFilters(experiment_id=exp_b.id, is_mock=exp_b.is_mock)
    )
    ua = query_api_usage_and_latency(
        db, AnalyticsFilters(experiment_id=exp_a.id, is_mock=exp_a.is_mock)
    )
    ub = query_api_usage_and_latency(
        db, AnalyticsFilters(experiment_id=exp_b.id, is_mock=exp_b.is_mock)
    )

    ra, rb = fa["rates"], fb["rates"]
    deltas = {
        "overall_ptp_rate": _metric_delta(ra["overall_ptp_rate"], rb["overall_ptp_rate"]),
        "eligible_ptp_rate": _metric_delta(ra["eligible_ptp_rate"], rb["eligible_ptp_rate"]),
        "compliance_pass_rate": _metric_delta(
            ra["compliance_pass_rate"], rb["compliance_pass_rate"]
        ),
        "hallucination_rate": _metric_delta(
            ra["hallucination_rate"], rb["hallucination_rate"], higher_is_better=False
        ),
        "outcome_accuracy": _metric_delta(ra["outcome_accuracy"], rb["outcome_accuracy"]),
        "average_eval_score": _metric_delta(
            fa["quality"]["average_eval_score"],
            fb["quality"]["average_eval_score"],
            is_percentage=False,
        ),
        "avg_latency_ms": _metric_delta(
            ua["avg_latency_ms"],
            ub["avg_latency_ms"],
            higher_is_better=False,
            is_percentage=False,
        ),
    }

    regressions = [k for k, v in deltas.items() if v["regressed"]]
    ci_a = wilson_ci_95(ra["eligible_ptp"], ra["eligible_leads"])
    ci_b = wilson_ci_95(rb["eligible_ptp"], rb["eligible_leads"])

    # Compute paired discordant CI over matched borrowers
    rows_a = {
        c.borrower_id: (c.outcome == "promise_to_pay")
        for c in db.execute(
            select(Conversation).where(Conversation.experiment_id == exp_a.id)
        )
        .scalars()
        .all()
    }
    rows_b = {
        c.borrower_id: (c.outcome == "promise_to_pay")
        for c in db.execute(
            select(Conversation).where(Conversation.experiment_id == exp_b.id)
        )
        .scalars()
        .all()
    }
    matched_pairs = [
        (rows_a[bid], rows_b[bid]) for bid in sorted(common) if bid in rows_a and bid in rows_b
    ]
    paired_ptp = paired_discordant_ci_95(matched_pairs)

    return {
        "baseline_experiment": {
            "id": exp_a.id,
            "name": exp_a.name,
            "prompt_version_id": exp_a.prompt_version_id,
            "prompt_hash": exp_a.prompt_hash,
            "is_mock": exp_a.is_mock,
            "dataset_split": exp_a.dataset_split,
        },
        "candidate_experiment": {
            "id": exp_b.id,
            "name": exp_b.name,
            "prompt_version_id": exp_b.prompt_version_id,
            "prompt_hash": exp_b.prompt_hash,
            "is_mock": exp_b.is_mock,
            "dataset_split": exp_b.dataset_split,
        },
        "cohort_summary": {
            "common_borrowers": len(common),
            "only_in_baseline": only_a,
            "only_in_candidate": only_b,
        },
        "deltas": deltas,
        "uncertainty": {
            "eligible_ptp_ci95_baseline": ci_a,
            "eligible_ptp_ci95_candidate": ci_b,
            "paired_ptp_mcnemar": paired_ptp,
            "note": (
                "Reports both marginal Wilson 95% CIs and paired discordant-pair Wald 95% CI "
                "(McNemar chi-square) on matched borrowers. Small cohorts (n<=80) yield wide "
                "intervals; LLM seeds do not guarantee strict determinism."
            ),
        },
        "regressions": regressions,
        "warnings": warnings,
        "baseline_funnel": fa,
        "candidate_funnel": fb,
    }
