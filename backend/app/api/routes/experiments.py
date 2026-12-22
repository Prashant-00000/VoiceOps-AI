"""REST & SSE API routes for experiments, background jobs, and worker health."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import enforce_rate_limit, require_api_key
from app.db.models import Experiment, ExperimentRun
from app.db.session import SessionLocal, get_db
from app.experiments.runner import estimate_experiment_budget
from app.schemas.experiments import (
    ExperimentCreateRequest,
    ExperimentDetailOut,
    ExperimentRunOut,
    ExperimentStartRequest,
    ExperimentSummaryOut,
    JobStatusOut,
)
from app.workers.celery_app import inspect_worker_health
from app.workers.job_runner import (
    create_experiment,
    execute_single_run,
    prepare_resume,
    queue_retry_for_run,
    request_cancellation,
    run_experiment_batch,
)
from app.workers.tasks import retry_experiment_run_task, run_experiment_task

router = APIRouter(tags=["Experiments & Background Jobs"])


def _build_job_status(exp: Experiment) -> JobStatusOut:
    total = max(0, exp.total_scenarios)
    done = exp.completed_scenarios + exp.failed_scenarios
    pct = round((done / total) * 100, 1) if total > 0 else 0.0
    duration: float | None = None
    if exp.started_at and exp.completed_at:
        s = exp.started_at if exp.started_at.tzinfo else exp.started_at.replace(tzinfo=UTC)
        e = exp.completed_at if exp.completed_at.tzinfo else exp.completed_at.replace(tzinfo=UTC)
        duration = round(max(0.0, (e - s).total_seconds()), 2)
    cfg = exp.config_json or {}
    return JobStatusOut(
        job_id=exp.job_id or exp.id,
        experiment_id=exp.id,
        status=exp.status,
        dispatch_mode=str(cfg.get("dispatch_mode", "pending")),
        is_mock=exp.is_mock,
        progress_percent=pct,
        total_scenarios=exp.total_scenarios,
        completed_scenarios=exp.completed_scenarios,
        failed_scenarios=exp.failed_scenarios,
        retry_count=exp.retry_count,
        requests_used=int(cfg.get("requests_used", 0)),
        tokens_used=int(cfg.get("tokens_used", 0)),
        error_details=exp.error_details,
        started_at=exp.started_at,
        completed_at=exp.completed_at,
        duration_seconds=duration,
    )


@router.get("/workers/health")
def worker_health() -> dict:
    """Return Redis broker connectivity and Celery worker ping health honestly."""
    return inspect_worker_health()


@router.post(
    "/experiments",
    response_model=ExperimentSummaryOut,
    status_code=201,
    dependencies=[Depends(require_api_key)],
)
def create_experiment_route(
    payload: ExperimentCreateRequest, db: Session = Depends(get_db)
) -> ExperimentSummaryOut:
    try:
        exp = create_experiment(
            db,
            name=payload.name,
            description=payload.description,
            prompt_version_id=payload.prompt_version_id,
            dataset_split=payload.dataset_split,
            personas=payload.personas,
            languages=payload.languages,
            sample_size=payload.sample_size,
            seed=payload.seed,
            temperature=payload.temperature,
            max_turns=payload.max_turns,
            mock_mode=payload.mock_mode,
            max_api_requests=payload.max_api_requests,
            max_tokens=payload.max_tokens,
            run_evaluation=payload.run_evaluation,
        )
        return ExperimentSummaryOut.from_orm_with_progress(exp)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/experiments/estimate")
def estimate_budget_route(
    dataset_split: str = Query(default="dev", pattern="^(dev|holdout)$"),
    sample_size: int | None = Query(default=None, ge=1, le=120),
    db: Session = Depends(get_db),
) -> dict:
    return estimate_experiment_budget(db, dataset_split=dataset_split, sample_size=sample_size)


@router.get("/experiments", response_model=list[ExperimentSummaryOut])
def list_experiments(
    is_mock: bool | None = None,
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[ExperimentSummaryOut]:
    stmt = select(Experiment)
    if is_mock is not None:
        stmt = stmt.where(Experiment.is_mock == is_mock)
    if dataset_split:
        stmt = stmt.where(Experiment.dataset_split == dataset_split)
    if status:
        stmt = stmt.where(Experiment.status == status)
    items = db.execute(stmt.order_by(Experiment.created_at.desc())).scalars().all()
    return [ExperimentSummaryOut.from_orm_with_progress(item) for item in items]


@router.get("/experiments/{experiment_id}", response_model=ExperimentDetailOut)
def get_experiment(experiment_id: str, db: Session = Depends(get_db)) -> ExperimentDetailOut:
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found.")
    runs = (
        db.execute(
            select(ExperimentRun)
            .where(ExperimentRun.experiment_id == experiment_id)
            .order_by(ExperimentRun.borrower_id, ExperimentRun.attempt_number)
        )
        .scalars()
        .all()
    )
    base = ExperimentSummaryOut.from_orm_with_progress(exp)
    return ExperimentDetailOut(
        **base.model_dump(),
        runs=[ExperimentRunOut.model_validate(r) for r in runs],
    )


@router.post(
    "/experiments/{experiment_id}/start",
    response_model=JobStatusOut,
    dependencies=[Depends(require_api_key)],
)
def start_experiment(
    request: Request,
    experiment_id: str,
    payload: ExperimentStartRequest | None = None,
    db: Session = Depends(get_db),
) -> JobStatusOut:
    enforce_rate_limit(request, scope="experiment_start", max_requests=20, window_seconds=60)
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found.")
    if exp.status == "completed":
        return _build_job_status(exp)

    mode = payload.dispatch_mode if payload else "celery"
    if mode == "celery":
        health = inspect_worker_health()
        if not health["distributed_ready"]:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Distributed Celery execution unavailable: "
                    f"{health['workers']['error'] or health['redis']['error']}"
                ),
            )
        task = run_experiment_task.delay(exp.id)
        exp.job_id = task.id
        exp.status = "queued"
        cfg_json = dict(exp.config_json or {})
        cfg_json["dispatch_mode"] = "celery"
        exp.config_json = cfg_json
        db.commit()
        db.refresh(exp)
        return _build_job_status(exp)

    # Explicit non-distributed local synchronous execution (never disguised as Celery)
    exp = run_experiment_batch(db, exp.id, dispatch_mode="local_sync")
    return _build_job_status(exp)


@router.post("/experiments/{experiment_id}/cancel", response_model=JobStatusOut)
def cancel_experiment(experiment_id: str, db: Session = Depends(get_db)) -> JobStatusOut:
    try:
        exp = request_cancellation(db, experiment_id)
        return _build_job_status(exp)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/experiments/{experiment_id}/resume", response_model=JobStatusOut)
def resume_experiment(
    experiment_id: str,
    payload: ExperimentStartRequest | None = None,
    db: Session = Depends(get_db),
) -> JobStatusOut:
    try:
        exp = prepare_resume(db, experiment_id, stale_after_seconds=0)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    mode = payload.dispatch_mode if payload else "celery"
    if mode == "celery":
        health = inspect_worker_health()
        if not health["distributed_ready"]:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Experiment prepared for resume, but Celery worker is unavailable: "
                    f"{health['workers']['error'] or health['redis']['error']}"
                ),
            )
        task = run_experiment_task.delay(exp.id)
        exp.job_id = task.id
        cfg_json = dict(exp.config_json or {})
        cfg_json["dispatch_mode"] = "celery"
        exp.config_json = cfg_json
        db.commit()
        db.refresh(exp)
        return _build_job_status(exp)

    exp = run_experiment_batch(db, exp.id, dispatch_mode="local_sync")
    return _build_job_status(exp)


@router.post("/experiments/{experiment_id}/runs/{run_id}/retry", response_model=ExperimentRunOut)
def retry_failed_run(
    experiment_id: str,
    run_id: int,
    dispatch_mode: str = Query(default="celery", pattern="^(celery|local_sync)$"),
    db: Session = Depends(get_db),
) -> ExperimentRunOut:
    try:
        new_run = queue_retry_for_run(db, experiment_id, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if dispatch_mode == "celery":
        health = inspect_worker_health()
        if not health["distributed_ready"]:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Retry attempt queued in DB, but Celery worker is unavailable: "
                    f"{health['workers']['error'] or health['redis']['error']}"
                ),
            )
        retry_experiment_run_task.delay(experiment_id, new_run.id)
        return ExperimentRunOut.model_validate(new_run)

    done = execute_single_run(db, new_run.id)
    return ExperimentRunOut.model_validate(done)


@router.get("/jobs/{job_id}", response_model=JobStatusOut)
def get_job_status(job_id: str, db: Session = Depends(get_db)) -> JobStatusOut:
    exp = db.execute(
        select(Experiment).where((Experiment.job_id == job_id) | (Experiment.id == job_id))
    ).scalar_one_or_none()
    if exp is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return _build_job_status(exp)


@router.get("/jobs/{job_id}/events")
async def stream_job_events(
    job_id: str,
    max_events: int = Query(default=30, ge=1, le=200),
    poll_interval_ms: int = Query(default=500, ge=100, le=5000),
) -> StreamingResponse:
    """Server-Sent Events endpoint streaming live job progress from DB."""

    async def event_generator():
        terminal_statuses = {
            "completed",
            "completed_with_errors",
            "failed",
            "cancelled",
            "budget_exhausted",
            "interrupted",
        }
        for _ in range(max_events):
            db = SessionLocal()
            try:
                exp = db.execute(
                    select(Experiment).where(
                        (Experiment.job_id == job_id) | (Experiment.id == job_id)
                    )
                ).scalar_one_or_none()
                if exp is None:
                    yield f"event: error\ndata: {json.dumps({'detail': 'Job not found'})}\n\n"
                    return
                payload = _build_job_status(exp).model_dump(mode="json")
                yield f"data: {json.dumps(payload)}\n\n"
                if exp.status in terminal_statuses:
                    return
            finally:
                db.close()
            await asyncio.sleep(poll_interval_ms / 1000.0)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
