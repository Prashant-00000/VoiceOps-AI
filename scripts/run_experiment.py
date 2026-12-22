"""CLI to estimate Groq budget or run baseline V1 dev experiment & print SQL analytics."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'voiceops_dev.db'}")

from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel  # noqa: E402
from app.analytics.metrics import query_all_breakdowns  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.experiments.runner import estimate_experiment_budget  # noqa: E402
from app.workers.job_runner import create_experiment, run_experiment_batch  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="VoiceOps AI experiment runner & estimator.")
    parser.add_argument("--estimate-only", action="store_true", help="Print Groq API estimate.")
    parser.add_argument("--split", choices=["dev", "holdout"], default="dev")
    parser.add_argument("--prompt", default="v1")
    parser.add_argument("--sample-size", type=int, default=None)
    parser.add_argument("--mock", action="store_true", help="Run explicitly in MOCK_LLM mode.")
    parser.add_argument("--name", default="Baseline V1 — Dev Cohort (80 Borrowers)")
    args = parser.parse_args()

    settings = get_settings()
    db = SessionLocal()
    try:
        if args.estimate_only:
            est = estimate_experiment_budget(
                db,
                dataset_split=args.split,
                sample_size=args.sample_size,
                settings=settings,
            )
            print("=== Groq API Budget Estimate ===")
            print(json.dumps(est, indent=2))
            return

        if not args.mock and not settings.groq_api_key.strip():
            raise SystemExit(
                "ERROR: GROQ_API_KEY is not configured. Use --mock for a clearly labeled mock run "
                "or configure GROQ_API_KEY in .env after approving the --estimate-only budget."
            )

        mode_label = "MOCK (NOT REAL LLM)" if args.mock else "REAL GROQ LLM"
        print(f"=== Running Experiment [{mode_label}] ===")
        exp = create_experiment(
            db,
            name=f"{args.name} [{mode_label}]",
            prompt_version_id=args.prompt,
            dataset_split=args.split,
            sample_size=args.sample_size,
            mock_mode=args.mock,
            run_evaluation=True,
            settings=settings,
        )
        exp = run_experiment_batch(db, exp.id, dispatch_mode="local_sync", settings=settings)

        filters = AnalyticsFilters(
            experiment_id=exp.id,
            dataset_split=args.split,
            is_mock=exp.is_mock,
        )
        funnel = query_conversion_funnel(db, filters)
        breakdowns = query_all_breakdowns(db, filters)

        print(f"\nExperiment ID: {exp.id} | Status: {exp.status} | Mode: {mode_label}")
        print(f"Dataset Hash: {exp.config_json.get('dataset_hash', '')[:16]}...")
        print(
            f"Completed={exp.completed_scenarios} | PolicyBlocked="
            f"{exp.config_json.get('policy_blocked_scenarios')} | InfraErrors="
            f"{exp.config_json.get('infrastructure_error_scenarios')} | Unevaluated="
            f"{funnel['execution_counts']['unevaluated_calls']}"
        )
        print("\n--- SQL Conversion Funnel ---")
        for st in funnel["stages"]:
            print(
                f"  {st['label']:<20} count={st['count']:>3} | "
                f"conv_prev={st['conversion_from_prev_display']:>7} | "
                f"drop={st['drop_off_count']:>2} ({st['drop_off_rate_display']})"
            )
        r = funnel["rates"]
        print(
            f"\nEligible PTP Rate: {r['eligible_ptp_rate_display']} "
            f"({r['eligible_ptp']}/{r['eligible_leads']})"
        )
        print(
            f"Overall PTP Rate:  {r['overall_ptp_rate_display']} | "
            f"Compliance Pass: {r['compliance_pass_rate_display']} | "
            f"Hallucination: {r['hallucination_rate_display']} | "
            f"Outcome Acc: {r['outcome_accuracy_display']}"
        )
        print(f"Avg Eval Score:    {funnel['quality']['average_eval_score']}/5.0")

        print("\n--- Outcome Distribution ---")
        for row in breakdowns["outcomes"]:
            print(f"  {row['outcome']:<24} count={row['count']:>3} ({row['share_percent']}%)")

        print("\n--- Root Cause Distribution ---")
        for rc in breakdowns["root_causes"]:
            print(
                f"  [{rc['category']}/{rc['subcategory']}] count={rc['count']} "
                f"(confirmed={rc['confirmed_count']}, unconfirmed="
                f"{rc['pending_or_unconfirmed_count']}, preventable={rc['preventable_count']})"
            )

        print("\n--- Language-Wise Performance ---")
        for lang in breakdowns["by_language"]:
            print(
                f"  {lang['language']:<10} total={lang['total']:>2} leads={lang['leads']:>2} "
                f"ptp={lang['promise_to_pay']:>2} ({lang['ptp_rate']}%) "
                f"elig_ptp={lang['eligible_ptp_rate']}% comp={lang['compliance_pass_rate']}%"
            )

        u = breakdowns["usage_and_latency"]
        print("\n--- API Usage & Latency ---")
        print(
            f"  Requests={u['request_count']} | Tokens={u['total_tokens']} | "
            f"AvgLat={u['avg_latency_ms']}ms | P50={u['p50_latency_ms']}ms | "
            f"P95={u['p95_latency_ms']}ms | EstCost={u['cost_display']}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
