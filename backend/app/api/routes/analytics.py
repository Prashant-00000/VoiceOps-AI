"""REST API endpoints for SQL conversion funnel, dimensional breakdowns, comparison & CSV."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.analytics.comparison import compare_experiments
from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel
from app.analytics.metrics import export_conversations_csv, query_all_breakdowns
from app.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["SQL Analytics"])


def _build_filters(
    *,
    prompt_version_id: str | None = None,
    experiment_id: str | None = None,
    dataset_split: str | None = None,
    language: str | None = None,
    persona: str | None = None,
    outcome: str | None = None,
    evaluation_status: str | None = None,
    failure_category: str | None = None,
    is_mock: bool | None = True,
    date_from: str | None = None,
    date_to: str | None = None,
) -> AnalyticsFilters:
    return AnalyticsFilters(
        prompt_version_id=prompt_version_id,
        experiment_id=experiment_id,
        dataset_split=dataset_split,
        language=language,
        persona=persona,
        outcome=outcome,
        evaluation_status=evaluation_status,
        failure_category=failure_category,
        is_mock=is_mock,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/funnel")
def get_funnel(
    prompt_version_id: str | None = None,
    experiment_id: str | None = None,
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    language: str | None = Query(default=None, pattern="^(hinglish|hindi|english)$"),
    persona: str | None = None,
    outcome: str | None = None,
    evaluation_status: str | None = Query(default=None, pattern="^(passed|failed|unevaluated)$"),
    failure_category: str | None = None,
    is_mock: bool | None = Query(default=True),
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict:
    filters = _build_filters(
        prompt_version_id=prompt_version_id,
        experiment_id=experiment_id,
        dataset_split=dataset_split,
        language=language,
        persona=persona,
        outcome=outcome,
        evaluation_status=evaluation_status,
        failure_category=failure_category,
        is_mock=is_mock,
        date_from=date_from,
        date_to=date_to,
    )
    return query_conversion_funnel(db, filters)


@router.get("/metrics")
def get_metrics(
    prompt_version_id: str | None = None,
    experiment_id: str | None = None,
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    language: str | None = Query(default=None, pattern="^(hinglish|hindi|english)$"),
    persona: str | None = None,
    outcome: str | None = None,
    evaluation_status: str | None = Query(default=None, pattern="^(passed|failed|unevaluated)$"),
    failure_category: str | None = None,
    is_mock: bool | None = Query(default=True),
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
) -> dict:
    filters = _build_filters(
        prompt_version_id=prompt_version_id,
        experiment_id=experiment_id,
        dataset_split=dataset_split,
        language=language,
        persona=persona,
        outcome=outcome,
        evaluation_status=evaluation_status,
        failure_category=failure_category,
        is_mock=is_mock,
        date_from=date_from,
        date_to=date_to,
    )
    return {
        "funnel": query_conversion_funnel(db, filters),
        "breakdowns": query_all_breakdowns(db, filters),
    }


@router.get("/comparison")
def get_comparison(
    exp_a: str = Query(..., description="Baseline experiment ID"),
    exp_b: str = Query(..., description="Candidate experiment ID"),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return compare_experiments(db, exp_a, exp_b)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/export/csv")
def export_csv(
    prompt_version_id: str | None = None,
    experiment_id: str | None = None,
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    language: str | None = Query(default=None, pattern="^(hinglish|hindi|english)$"),
    is_mock: bool | None = Query(default=True),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    filters = _build_filters(
        prompt_version_id=prompt_version_id,
        experiment_id=experiment_id,
        dataset_split=dataset_split,
        language=language,
        is_mock=is_mock,
    )
    csv_body = export_conversations_csv(db, filters)
    return PlainTextResponse(
        content=csv_body,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=voiceops_analytics.csv"},
    )
