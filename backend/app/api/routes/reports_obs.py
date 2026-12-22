"""REST API routes for Client Reports (Markdown, PDF) and System Observability."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.analytics.funnel import AnalyticsFilters
from app.analytics.metrics import query_api_usage_and_latency
from app.config import get_settings
from app.core.security import require_api_key
from app.db.models import APIUsage, Experiment, Report
from app.db.session import check_database_connection, get_db
from app.reporting.generator import generate_client_report
from app.workers.celery_app import inspect_worker_health

router = APIRouter(tags=["Reports & Observability"])


class ReportCreateRequest(BaseModel):
    experiment_id: str
    comparison_experiment_id: str | None = None
    title: str | None = None


def _report_dto(r: Report) -> dict[str, Any]:
    return {
        "id": r.id,
        "title": r.title,
        "experiment_id": r.experiment_id,
        "comparison_experiment_id": r.comparison_experiment_id,
        "markdown_content": r.markdown_content,
        "metrics_snapshot_json": r.metrics_snapshot_json,
        "has_pdf": bool(r.pdf_path and Path(r.pdf_path).exists()),
        "created_at": r.created_at.isoformat(),
    }


@router.get("/reports")
def list_reports(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(select(Report).order_by(desc(Report.created_at))).scalars().all()
    return [_report_dto(r) for r in rows]


@router.post("/reports", status_code=201, dependencies=[Depends(require_api_key)])
def create_report(payload: ReportCreateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        r = generate_client_report(
            db,
            experiment_id=payload.experiment_id,
            comparison_experiment_id=payload.comparison_experiment_id,
            title=payload.title,
        )
        return _report_dto(r)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/reports/{report_id}")
def get_report(report_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(status_code=404, detail=f"Report '{report_id}' not found.")
    return _report_dto(r)


@router.get("/reports/{report_id}/markdown")
def download_report_markdown(report_id: str, db: Session = Depends(get_db)) -> PlainTextResponse:
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(status_code=404, detail=f"Report '{report_id}' not found.")
    return PlainTextResponse(
        content=r.markdown_content,
        media_type="text/markdown",
        headers={"Content-Disposition": f"attachment; filename={r.id}.md"},
    )


@router.get("/reports/{report_id}/pdf")
def download_report_pdf(report_id: str, db: Session = Depends(get_db)) -> FileResponse:
    r = db.get(Report, report_id)
    if r is None or not r.pdf_path or not Path(r.pdf_path).exists():
        raise HTTPException(status_code=404, detail=f"PDF not available for report '{report_id}'.")
    return FileResponse(
        path=r.pdf_path,
        media_type="application/pdf",
        filename=f"{r.id}.pdf",
    )


@router.get("/observability")
def get_observability(
    is_mock: bool | None = Query(default=None),
    experiment_id: str | None = None,
    recent_limit: int = Query(default=30, ge=5, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    db_ok, db_err = check_database_connection()
    worker_info = inspect_worker_health(timeout=0.75)

    filters = AnalyticsFilters(is_mock=is_mock, experiment_id=experiment_id)
    usage = query_api_usage_and_latency(db, filters)

    # Recent system/API usage events
    stmt = select(APIUsage).order_by(desc(APIUsage.created_at)).limit(recent_limit)
    if experiment_id:
        stmt = stmt.where(APIUsage.experiment_id == experiment_id)
    if is_mock is True:
        stmt = stmt.where(APIUsage.provider == "mock")
    elif is_mock is False:
        stmt = stmt.where(APIUsage.provider != "mock")
    recent_events = db.execute(stmt).scalars().all()

    failed_jobs = (
        db.execute(
            select(Experiment)
            .where(Experiment.status.in_(("failed", "completed_with_errors", "budget_exhausted")))
            .order_by(desc(Experiment.created_at))
            .limit(10)
        )
        .scalars()
        .all()
    )

    # Voice pipeline telemetry (STT + TTS separated from LLM)
    voice_stmt = select(APIUsage).where(APIUsage.service.in_(("stt", "tts")))
    if experiment_id:
        voice_stmt = voice_stmt.where(APIUsage.experiment_id == experiment_id)
    if is_mock is True:
        voice_stmt = voice_stmt.where(APIUsage.provider == "mock")
    elif is_mock is False:
        voice_stmt = voice_stmt.where(APIUsage.provider != "mock")
    voice_rows = db.execute(voice_stmt).scalars().all()

    def _summarize_service(svc: str) -> dict[str, Any]:
        subset = [r for r in voice_rows if r.service == svc]
        lats = sorted(float(r.latency_ms or 0.0) for r in subset if r.status == "success")
        errs = sum(1 for r in subset if r.status != "success")
        costs = [r.estimated_cost_usd for r in subset if r.estimated_cost_usd is not None]
        durs = [float(r.audio_seconds) for r in subset if r.audio_seconds is not None]
        return {
            "request_count": len(subset),
            "error_count": errs,
            "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
            "p95_latency_ms": round(lats[int(0.95 * (len(lats) - 1))], 2) if lats else None,
            "total_audio_seconds": round(sum(durs), 2) if durs else None,
            "estimated_cost_usd": round(sum(costs), 6) if costs else None,
        }

    return {
        "health": {
            "database": {
                "status": "up" if db_ok else "down",
                "dialect": "sqlite" if settings.is_sqlite else "postgresql",
                "error": db_err,
            },
            "redis": worker_info["redis"],
            "workers": worker_info["workers"],
            "distributed_ready": worker_info["distributed_ready"],
            "mock_llm_default": settings.mock_llm,
            "groq_configured": bool(settings.groq_api_key.strip()),
            "guardian_configured": bool(settings.guardian_project_path.strip()),
        },
        "usage": usage,
        "voice": {
            "stt": _summarize_service("stt"),
            "tts": _summarize_service("tts"),
            "stt_model": settings.stt_model,
            "tts_provider": settings.tts_provider,
        },
        "failed_or_partial_experiments": [
            {
                "id": e.id,
                "name": e.name,
                "status": e.status,
                "is_mock": e.is_mock,
                "completed_scenarios": e.completed_scenarios,
                "failed_scenarios": e.failed_scenarios,
                "error_details": e.error_details,
                "created_at": e.created_at.isoformat(),
            }
            for e in failed_jobs
        ],
        "recent_events": [
            {
                "id": ev.id,
                "request_id": ev.request_id,
                "conversation_id": ev.conversation_id,
                "experiment_id": ev.experiment_id,
                "service": ev.service,
                "provider": ev.provider,
                "model_name": ev.model_name,
                "total_tokens": ev.total_tokens,
                "latency_ms": ev.latency_ms,
                "status": ev.status,
                "retry_count": ev.retry_count,
                "error_message": ev.error_message,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in recent_events
        ],
    }
