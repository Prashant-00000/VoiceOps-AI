"""REST API endpoints for hybrid evaluation and root cause analysis / human review."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import LLMProviderError
from app.db.models import Conversation, Evaluation, RootCause
from app.db.session import get_db
from app.evaluation.evaluator import EvaluationEngine
from app.schemas.evaluation import (
    EvaluateRequest,
    EvaluationOut,
    RootCauseOut,
    RootCauseReviewRequest,
)

router = APIRouter(tags=["Evaluation & Root Cause"])


@router.post("/conversations/{conversation_id}/evaluate", response_model=EvaluationOut)
def evaluate_conversation(
    conversation_id: str,
    payload: EvaluateRequest | None = None,
    db: Session = Depends(get_db),
) -> EvaluationOut:
    engine = EvaluationEngine()
    try:
        evaluation, _ = engine.evaluate_conversation(
            db,
            conversation_id,
            mock_mode=payload.mock_mode if payload else None,
        )
        return EvaluationOut.model_validate(evaluation)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LLMProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/conversations/{conversation_id}/evaluation", response_model=EvaluationOut)
def get_evaluation(conversation_id: str, db: Session = Depends(get_db)) -> EvaluationOut:
    ev = db.execute(
        select(Evaluation).where(Evaluation.conversation_id == conversation_id)
    ).scalar_one_or_none()
    if ev is None:
        raise HTTPException(
            status_code=404,
            detail=f"No evaluation found for conversation '{conversation_id}'.",
        )
    return EvaluationOut.model_validate(ev)


@router.get("/conversations/{conversation_id}/root-cause", response_model=list[RootCauseOut])
def get_root_causes(conversation_id: str, db: Session = Depends(get_db)) -> list[RootCauseOut]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"Conversation '{conversation_id}' not found.")
    rows = (
        db.execute(
            select(RootCause)
            .where(RootCause.conversation_id == conversation_id)
            .order_by(RootCause.id)
        )
        .scalars()
        .all()
    )
    return [RootCauseOut.from_orm_honest(r) for r in rows]


@router.patch("/root-causes/{root_cause_id}", response_model=RootCauseOut)
def review_root_cause(
    root_cause_id: int,
    payload: RootCauseReviewRequest,
    db: Session = Depends(get_db),
) -> RootCauseOut:
    row = db.get(RootCause, root_cause_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Root cause '{root_cause_id}' not found.")
    # Preserve original automated classification while saving human review fields.
    row.review_status = payload.review_status
    if payload.reviewed_category is not None:
        row.reviewed_category = payload.reviewed_category
    if payload.reviewed_subcategory is not None:
        row.reviewed_subcategory = payload.reviewed_subcategory
    if payload.reviewed_action is not None:
        row.reviewed_action = payload.reviewed_action
    if payload.reviewer_notes is not None:
        row.reviewer_notes = payload.reviewer_notes
    row.reviewed_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return RootCauseOut.from_orm_honest(row)
