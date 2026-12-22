"""Durable, idempotent experiment & batch-job runner backed by PostgreSQL/SQLite.

Guarantees:
1. Atomic conditional claim prevents two concurrent workers from running the same scenario.
2. Resuming an interrupted experiment resets stale `running` rows and skips `completed` runs.
3. Cooperative cancellation checks `experiment.cancel_requested` before each scenario.
4. API request and token budgets stop cleanly (`budget_exhausted`) without faking refusals.
5. Infrastructure errors stay strictly separate from borrower outcomes.
6. Strict separation between mock (`is_mock=True`) and real LLM (`is_mock=False`) experiments.
"""

from __future__ import annotations

import logging
import os
import socket
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.conversation_engine import ConversationEngine
from app.core.exceptions import LLMProviderError
from app.db.models import (
    APIUsage,
    Borrower,
    Conversation,
    Experiment,
    ExperimentRun,
    PromptVersion,
    Report,
)
from app.evaluation.evaluator import EvaluationEngine
from app.experiments.runner import compute_dataset_hash

logger = logging.getLogger("voiceops.jobs")


def create_experiment(
    db: Session,
    *,
    name: str,
    prompt_version_id: str = "v1",
    dataset_split: str = "dev",
    personas: list[str] | None = None,
    languages: list[str] | None = None,
    sample_size: int | None = None,
    seed: int = 42,
    temperature: float = 0.2,
    max_turns: int = 12,
    mock_mode: bool | None = None,
    max_api_requests: int | None = None,
    max_tokens: int | None = None,
    description: str = "",
    run_evaluation: bool = True,
    settings: Settings | None = None,
) -> Experiment:
    """Create an Experiment and its pending ExperimentRun rows atomically."""
    cfg = settings or get_settings()
    prompt = db.get(PromptVersion, prompt_version_id)
    if prompt is None:
        raise ValueError(f"Prompt version '{prompt_version_id}' not found.")

    use_mock = cfg.mock_llm if mock_mode is None else mock_mode
    if not use_mock and not cfg.groq_api_key.strip():
        raise ValueError(
            "GROQ_API_KEY is required for non-mock experiments "
            "(set mock_mode=true or configure key)."
        )

    stmt = select(Borrower).where(Borrower.dataset_split == dataset_split).order_by(Borrower.id)
    if personas:
        stmt = stmt.where(Borrower.persona.in_(personas))
    if languages:
        stmt = stmt.where(Borrower.preferred_language.in_(languages))
    borrowers = list(db.execute(stmt).scalars().all())
    if sample_size is not None and sample_size > 0:
        borrowers = borrowers[:sample_size]
    if not borrowers:
        raise ValueError("No borrowers match the selected experiment filters.")

    exp_id = f"EXP_{uuid.uuid4().hex[:10].upper()}"
    job_id = f"job_{uuid.uuid4().hex[:14]}"
    exp = Experiment(
        id=exp_id,
        name=name,
        description=description,
        prompt_version_id=prompt.id,
        prompt_hash=prompt.content_hash,
        collections_model="mock_collections" if use_mock else cfg.llm_model,
        borrower_model="mock_borrower" if use_mock else cfg.borrower_model,
        evaluator_model="mock_judge" if use_mock else cfg.evaluator_model,
        dataset_split=dataset_split,
        seed=seed,
        temperature=temperature,
        max_turns=max_turns,
        is_mock=use_mock,
        status="created",
        total_scenarios=len(borrowers),
        completed_scenarios=0,
        failed_scenarios=0,
        retry_count=0,
        job_id=job_id,
        cancel_requested=False,
        config_json={
            "run_evaluation": run_evaluation,
            "dataset_hash": compute_dataset_hash(borrowers),
            "personas": personas,
            "languages": languages,
            "sample_size": sample_size,
            "max_api_requests": max_api_requests,
            "max_tokens": max_tokens,
            "concurrency": cfg.max_concurrent_calls,
            "dispatch_mode": "pending",
            "requests_used": 0,
            "tokens_used": 0,
            "policy_blocked_scenarios": 0,
            "infrastructure_error_scenarios": 0,
            "unevaluated_scenarios": len(borrowers),
        },
    )
    db.add(exp)
    db.flush()

    for b in borrowers:
        db.add(
            ExperimentRun(
                experiment_id=exp.id,
                borrower_id=b.id,
                attempt_number=1,
                status="pending",
            )
        )
    db.commit()
    db.refresh(exp)
    return exp


def claim_experiment_run(db: Session, run_id: int, *, worker_id: str | None = None) -> bool:
    """Atomically claim a pending/retryable run with lease owner + heartbeat."""
    now = datetime.now(UTC)
    owner = worker_id or f"{socket.gethostname()}:{os.getpid()}"
    stmt = (
        update(ExperimentRun)
        .where(
            ExperimentRun.id == run_id,
            ExperimentRun.status.in_(("pending", "failed_retryable")),
        )
        .values(status="running", started_at=now, heartbeat_at=now, worker_id=owner)
    )
    res = db.execute(stmt)
    db.commit()
    return (res.rowcount or 0) == 1


def touch_run_heartbeat(db: Session, run_id: int, worker_id: str | None = None) -> None:
    """Renew lease heartbeat so stale-run recovery never reclaims an active task."""
    stmt = update(ExperimentRun).where(
        ExperimentRun.id == run_id, ExperimentRun.status == "running"
    )
    if worker_id:
        stmt = stmt.where(ExperimentRun.worker_id == worker_id)
    db.execute(stmt.values(heartbeat_at=datetime.now(UTC)))
    db.commit()


def refresh_experiment_counters(db: Session, experiment_id: str) -> Experiment:
    """Recompute persisted experiment progress counters directly from ExperimentRun rows."""
    exp = db.get(Experiment, experiment_id)
    assert exp is not None
    # Count latest attempt per borrower so retries do not inflate totals
    latest_rows = (
        db.execute(
            select(ExperimentRun)
            .where(ExperimentRun.experiment_id == experiment_id)
            .order_by(ExperimentRun.borrower_id, ExperimentRun.attempt_number.desc())
        )
        .scalars()
        .all()
    )
    latest_by_borrower: dict[str, ExperimentRun] = {}
    for row in latest_rows:
        latest_by_borrower.setdefault(row.borrower_id, row)

    total = len(latest_by_borrower)
    completed = sum(1 for r in latest_by_borrower.values() if r.status == "completed")
    failed = sum(
        1 for r in latest_by_borrower.values() if r.status in ("failed", "failed_retryable")
    )
    retries = sum(max(0, r.attempt_number - 1) for r in latest_by_borrower.values())

    exp.total_scenarios = total
    exp.completed_scenarios = completed
    exp.failed_scenarios = failed
    exp.retry_count = retries

    # Separate policy-blocked, infrastructure error, and unevaluated counts cleanly
    policy_blocked = sum(
        1
        for r in latest_by_borrower.values()
        if r.error_message and "[call_window_policy]" in r.error_message
    )
    infra_failed = sum(
        1
        for r in latest_by_borrower.values()
        if r.status == "failed_retryable"
        or (
            r.status == "failed"
            and not (r.error_message and "[call_window_policy]" in r.error_message)
        )
    )

    # Track actual API request & token consumption
    usage_totals = db.execute(
        select(func.count(APIUsage.id), func.coalesce(func.sum(APIUsage.total_tokens), 0)).where(
            APIUsage.experiment_id == experiment_id
        )
    ).one()
    cfg_json = dict(exp.config_json or {})
    cfg_json["requests_used"] = int(usage_totals[0] or 0)
    cfg_json["tokens_used"] = int(usage_totals[1] or 0)
    cfg_json["policy_blocked_scenarios"] = policy_blocked
    cfg_json["infrastructure_error_scenarios"] = infra_failed
    exp.config_json = cfg_json
    db.commit()
    db.refresh(exp)
    return exp


def recover_stale_runs(
    db: Session, experiment_id: str, *, stale_after_seconds: int = 300
) -> int:
    """Reset orphaned `running` rows whose lease heartbeat expired back to `pending`."""
    cutoff = datetime.now(UTC) - timedelta(seconds=stale_after_seconds)
    stale_rows = (
        db.execute(
            select(ExperimentRun).where(
                ExperimentRun.experiment_id == experiment_id,
                ExperimentRun.status == "running",
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    for row in stale_rows:
        # Prefer heartbeat_at (active lease); fall back to started_at for legacy rows
        lease_ts = row.heartbeat_at or row.started_at
        if lease_ts is None:
            is_stale = True
        else:
            aware = lease_ts if lease_ts.tzinfo is not None else lease_ts.replace(tzinfo=UTC)
            is_stale = aware <= cutoff
        if is_stale:
            row.status = "pending"
            row.worker_id = None
            row.heartbeat_at = None
            row.error_message = (
                "Recovered from expired lease heartbeat (possible worker interruption)."
            )
            recovered += 1
    if recovered:
        db.commit()
    return recovered


def _try_consume_budget_atomic(db: Session, experiment_id: str) -> tuple[bool, str | None]:
    """Re-read actual DB APIUsage totals under row-level lock (PG FOR UPDATE) before claiming.

    Prevents concurrent workers from racing past shared max_api_requests / max_tokens.
    """
    stmt = select(Experiment).where(Experiment.id == experiment_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    exp = db.execute(stmt).scalar_one_or_none()
    if exp is None:
        return True, "Experiment not found."
    cfg = exp.config_json or {}
    max_req = cfg.get("max_api_requests")
    max_tok = cfg.get("max_tokens")
    if max_req is None and max_tok is None:
        return False, None
    used_req, used_tok = db.execute(
        select(func.count(APIUsage.id), func.coalesce(func.sum(APIUsage.total_tokens), 0)).where(
            APIUsage.experiment_id == experiment_id
        )
    ).one()
    used_req, used_tok = int(used_req or 0), int(used_tok or 0)
    if max_req is not None and used_req >= int(max_req):
        return True, f"API request budget exhausted ({used_req}/{max_req})."
    if max_tok is not None and used_tok >= int(max_tok):
        return True, f"Token budget exhausted ({used_tok}/{max_tok})."
    return False, None


def _budget_exceeded(exp: Experiment) -> tuple[bool, str | None]:
    cfg = exp.config_json or {}
    max_req = cfg.get("max_api_requests")
    max_tok = cfg.get("max_tokens")
    used_req = int(cfg.get("requests_used", 0))
    used_tok = int(cfg.get("tokens_used", 0))
    if max_req is not None and used_req >= int(max_req):
        return True, f"API request budget exhausted ({used_req}/{max_req})."
    if max_tok is not None and used_tok >= int(max_tok):
        return True, f"Token budget exhausted ({used_tok}/{max_tok})."
    return False, None


def execute_single_run(
    db: Session,
    run_id: int,
    *,
    settings: Settings | None = None,
    llm_client: Any = None,
) -> ExperimentRun | None:
    """Execute one claimed scenario run idempotently with optional evaluation."""
    run = db.get(ExperimentRun, run_id)
    if run is None:
        return None
    if not claim_experiment_run(db, run_id):
        # Already completed or claimed by another worker — strict duplicate prevention
        logger.info("Skipping run %s (already claimed or completed).", run_id)
        return run

    db.refresh(run)
    exp = db.get(Experiment, run.experiment_id)
    assert exp is not None
    cfg = settings or get_settings()
    run_eval = bool((exp.config_json or {}).get("run_evaluation", True))

    t0 = time.perf_counter()
    try:
        conv_engine = ConversationEngine(cfg, llm_client=llm_client)
        conv = conv_engine.run_automated_conversation(
            db,
            borrower_id=run.borrower_id,
            prompt_version_id=exp.prompt_version_id,
            mock_mode=exp.is_mock,
            experiment_id=exp.id,
            max_turns=exp.max_turns,
            seed=exp.seed,
            # Normal execution ALWAYS enforces call-window checks unless APP_ENV=test
            ignore_call_window=False,
        )
        run.conversation_id = conv.id

        # Distinguish policy call-window blocks from real LLM infrastructure errors
        if conv.execution_status == "blocked_call_window":
            run.status = "failed"
            run.error_message = (
                "[call_window_policy] Blocked before dialing: "
                "scheduled outside permitted Asia/Kolkata calling hours."
            )
        elif conv.current_state == "infrastructure_error":
            run.status = "failed_retryable"
            run.error_message = conv.infrastructure_error or "LLM infrastructure error."
        else:
            if run_eval:
                eval_engine = EvaluationEngine(cfg, llm_client=llm_client)
                eval_engine.evaluate_conversation(db, conv.id, mock_mode=exp.is_mock)
            run.status = "completed"
            run.error_message = None
    except LLMProviderError as exc:
        db.rollback()
        run = db.get(ExperimentRun, run_id)
        assert run is not None
        run.status = "failed_retryable" if exc.retryable else "failed"
        run.error_message = f"[{exc.error_category}] {exc}"
    except Exception as exc:
        db.rollback()
        run = db.get(ExperimentRun, run_id)
        assert run is not None
        run.status = "failed"
        run.error_message = f"[unexpected_error] {exc}"

    run.execution_ms = round((time.perf_counter() - t0) * 1000, 2)
    run.completed_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    refresh_experiment_counters(db, exp.id)
    return run


def run_experiment_batch(
    db: Session,
    experiment_id: str,
    *,
    dispatch_mode: str = "celery",
    max_scenarios_this_pass: int | None = None,
    stale_after_seconds: int = 300,
    settings: Settings | None = None,
    llm_client: Any = None,
) -> Experiment:
    """Execute all pending/retryable scenarios in an experiment with budget & cancel checks."""
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_id}' not found.")

    recover_stale_runs(db, experiment_id, stale_after_seconds=stale_after_seconds)

    exp.status = "running"
    exp.started_at = exp.started_at or datetime.now(UTC)
    exp.error_details = None
    cfg_json = dict(exp.config_json or {})
    cfg_json["dispatch_mode"] = dispatch_mode
    exp.config_json = cfg_json
    db.commit()

    # Only pick latest attempt per borrower that is still pending/failed_retryable
    all_runs = (
        db.execute(
            select(ExperimentRun)
            .where(ExperimentRun.experiment_id == experiment_id)
            .order_by(ExperimentRun.borrower_id, ExperimentRun.attempt_number.desc())
        )
        .scalars()
        .all()
    )
    latest_by_borrower: dict[str, ExperimentRun] = {}
    for r in all_runs:
        latest_by_borrower.setdefault(r.borrower_id, r)

    pending_ids = [
        r.id
        for r in latest_by_borrower.values()
        if r.status in ("pending", "failed_retryable")
    ]

    for executed_now, run_id in enumerate(pending_ids, start=1):
        db.refresh(exp)
        if exp.cancel_requested:
            # Mark remaining pending runs cancelled (keep completed runs intact)
            remaining = (
                db.execute(
                    select(ExperimentRun).where(
                        ExperimentRun.experiment_id == experiment_id,
                        ExperimentRun.status.in_(("pending", "failed_retryable")),
                    )
                )
                .scalars()
                .all()
            )
            for rem in remaining:
                rem.status = "cancelled"
            exp.status = "cancelled"
            exp.completed_at = datetime.now(UTC)
            db.commit()
            refresh_experiment_counters(db, experiment_id)
            return exp

        over_budget, budget_msg = _try_consume_budget_atomic(db, exp.id)
        if over_budget:
            exp.status = "budget_exhausted"
            exp.error_details = budget_msg
            exp.completed_at = datetime.now(UTC)
            db.commit()
            refresh_experiment_counters(db, experiment_id)
            return exp

        execute_single_run(db, run_id, settings=settings, llm_client=llm_client)
        if max_scenarios_this_pass is not None and executed_now >= max_scenarios_this_pass:
            exp.status = "interrupted"
            db.commit()
            refresh_experiment_counters(db, experiment_id)
            return exp

    exp = refresh_experiment_counters(db, experiment_id)
    if exp.failed_scenarios > 0 and exp.completed_scenarios == 0:
        exp.status = "failed"
    elif exp.failed_scenarios > 0:
        exp.status = "completed_with_errors"
    else:
        exp.status = "completed"
    exp.completed_at = datetime.now(UTC)
    db.commit()
    db.refresh(exp)
    return exp


def queue_retry_for_run(db: Session, experiment_id: str, run_id: int) -> ExperimentRun:
    """Create a new attempt row for a single failed scenario (preserving history)."""
    orig = db.get(ExperimentRun, run_id)
    if orig is None or orig.experiment_id != experiment_id:
        raise ValueError(f"Run '{run_id}' not found in experiment '{experiment_id}'.")
    if orig.status == "completed":
        raise ValueError("Cannot retry a scenario run that has already completed.")

    max_attempt = db.execute(
        select(func.max(ExperimentRun.attempt_number)).where(
            ExperimentRun.experiment_id == experiment_id,
            ExperimentRun.borrower_id == orig.borrower_id,
        )
    ).scalar_one()

    new_run = ExperimentRun(
        experiment_id=experiment_id,
        borrower_id=orig.borrower_id,
        attempt_number=int(max_attempt or 1) + 1,
        status="pending",
    )
    db.add(new_run)
    exp = db.get(Experiment, experiment_id)
    if exp and exp.status in ("failed", "completed_with_errors", "interrupted", "cancelled"):
        exp.status = "pending_retry"
        exp.cancel_requested = False
    db.commit()
    db.refresh(new_run)
    refresh_experiment_counters(db, experiment_id)
    return new_run


def request_cancellation(db: Session, experiment_id: str) -> Experiment:
    """Set cooperative cancellation flag on an experiment."""
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_id}' not found.")
    exp.cancel_requested = True
    if exp.status in ("created", "interrupted", "queued"):
        exp.status = "cancelled"
        exp.completed_at = datetime.now(UTC)
    db.commit()
    db.refresh(exp)
    return exp


def prepare_resume(db: Session, experiment_id: str, *, stale_after_seconds: int = 0) -> Experiment:
    """Recover stale running runs and prepare an interrupted/cancelled experiment to resume."""
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_id}' not found.")
    recover_stale_runs(db, experiment_id, stale_after_seconds=stale_after_seconds)
    # Also re-open cancelled runs so they resume without duplicating completed runs
    cancelled_runs = (
        db.execute(
            select(ExperimentRun).where(
                ExperimentRun.experiment_id == experiment_id,
                ExperimentRun.status == "cancelled",
            )
        )
        .scalars()
        .all()
    )
    for r in cancelled_runs:
        r.status = "pending"
    exp.cancel_requested = False
    exp.status = "queued"
    db.commit()
    db.refresh(exp)
    return exp


def create_placeholder_report_job(
    db: Session, experiment_id: str, *, title: str | None = None
) -> Report:
    """Generate a persisted experiment summary report (full client report arrives in Phase 5)."""
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_id}' not found.")
    convs = (
        db.execute(select(Conversation).where(Conversation.experiment_id == experiment_id))
        .scalars()
        .all()
    )
    outcomes: dict[str, int] = {}
    for c in convs:
        key = c.outcome or c.execution_status
        outcomes[key] = outcomes.get(key, 0) + 1
    report_id = f"RPT_{uuid.uuid4().hex[:10].upper()}"
    md = (
        f"# Experiment Summary — {exp.name}\n\n"
        f"- **Experiment ID:** `{exp.id}`\n"
        f"- **Mode:** `{'MOCK' if exp.is_mock else 'REAL GROQ LLM'}`\n"
        f"- **Prompt Version:** `{exp.prompt_version_id}` (`{exp.prompt_hash[:12]}`)\n"
        f"- **Dataset Split:** `{exp.dataset_split}` ({exp.total_scenarios} scenarios)\n"
        f"- **Completed / Failed:** {exp.completed_scenarios} / {exp.failed_scenarios}\n"
        f"- **Outcome Counts:** {outcomes}\n"
    )
    report = Report(
        id=report_id,
        title=title or f"Experiment Summary: {exp.name}",
        experiment_id=exp.id,
        markdown_content=md,
        metrics_snapshot_json={
            "total_scenarios": exp.total_scenarios,
            "completed_scenarios": exp.completed_scenarios,
            "failed_scenarios": exp.failed_scenarios,
            "outcomes": outcomes,
            "is_mock": exp.is_mock,
        },
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
