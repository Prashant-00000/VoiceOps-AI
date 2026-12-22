"""Conversation API routes for manual and automated simulations."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.conversation_engine import ConversationEngine
from app.core.exceptions import CallWindowViolationError, LLMProviderError
from app.db.models import APIUsage, Conversation
from app.db.session import get_db
from app.schemas.agent import (
    APIUsageOut,
    ConversationCreateRequest,
    ConversationDetailOut,
    ConversationSummaryOut,
    ManualMessageRequest,
)
from app.schemas.common import PaginatedResponse

router = APIRouter(prefix="/conversations", tags=["Conversations"])


def _to_detail(db: Session, conv: Conversation) -> ConversationDetailOut:
    usage_rows = (
        db.execute(
            select(APIUsage)
            .where(APIUsage.conversation_id == conv.id)
            .order_by(APIUsage.id)
        )
        .scalars()
        .all()
    )
    dto = ConversationDetailOut.model_validate(
        {
            **{c.name: getattr(conv, c.name) for c in conv.__table__.columns},
            "messages": conv.messages,
            "state_transitions": conv.state_transitions,
            "api_usage": [APIUsageOut.model_validate(u) for u in usage_rows],
        }
    )
    return dto


@router.post("", response_model=ConversationDetailOut, status_code=201)
def create_conversation(
    payload: ConversationCreateRequest, db: Session = Depends(get_db)
) -> ConversationDetailOut:
    settings = get_settings()
    if payload.ignore_call_window and settings.app_env.lower() not in ("test", "testing"):
        raise HTTPException(
            status_code=403,
            detail=(
                "ignore_call_window is forbidden during normal application execution "
                "(allowed only in APP_ENV=test adversarial fixtures)."
            ),
        )
    engine = ConversationEngine(settings)
    try:
        if payload.mode == "automated":
            conv = engine.run_automated_conversation(
                db,
                borrower_id=payload.borrower_id,
                prompt_version_id=payload.prompt_version_id,
                mock_mode=payload.mock_mode,
                max_turns=payload.max_turns,
                ignore_call_window=payload.ignore_call_window,
            )
        else:
            conv = engine.start_conversation(
                db,
                borrower_id=payload.borrower_id,
                prompt_version_id=payload.prompt_version_id,
                mode="manual",
                mock_mode=payload.mock_mode,
                max_turns=payload.max_turns,
                ignore_call_window=payload.ignore_call_window,
            )
        return _to_detail(db, conv)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CallWindowViolationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("", response_model=PaginatedResponse[ConversationSummaryOut])
def list_conversations(
    outcome: str | None = None,
    language: str | None = None,
    prompt_version_id: str | None = None,
    experiment_id: str | None = None,
    dataset_split: str | None = None,
    failure_category: str | None = None,
    search: str | None = None,
    is_mock: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ConversationSummaryOut]:
    stmt = select(Conversation)
    count_stmt = select(func.count(Conversation.id))
    for col, val in (
        (Conversation.outcome, outcome),
        (Conversation.language, language),
        (Conversation.prompt_version_id, prompt_version_id),
        (Conversation.experiment_id, experiment_id),
        (Conversation.dataset_split, dataset_split),
        (Conversation.failure_category, failure_category),
        (Conversation.is_mock, is_mock),
    ):
        if val is not None and val != "":
            stmt = stmt.where(col == val)
            count_stmt = count_stmt.where(col == val)
    if search and search.strip():
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            (Conversation.id.ilike(pat)) | (Conversation.borrower_id.ilike(pat))
        )
        count_stmt = count_stmt.where(
            (Conversation.id.ilike(pat)) | (Conversation.borrower_id.ilike(pat))
        )

    total = db.execute(count_stmt).scalar_one()
    items = (
        db.execute(stmt.order_by(Conversation.started_at.desc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[ConversationSummaryOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: str, db: Session = Depends(get_db)
) -> ConversationDetailOut:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"Conversation '{conversation_id}' not found.")
    return _to_detail(db, conv)


@router.post("/{conversation_id}/messages", response_model=ConversationDetailOut)
def send_manual_message(
    conversation_id: str,
    payload: ManualMessageRequest,
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    engine = ConversationEngine()
    try:
        conv = engine.process_user_turn(
            db, conversation_id=conversation_id, user_text=payload.message
        )
        return _to_detail(db, conv)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
