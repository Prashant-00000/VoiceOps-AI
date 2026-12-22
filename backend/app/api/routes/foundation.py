"""Phase 1 read endpoints for borrowers, scenarios, and prompt registry."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import require_admin_access
from app.db.models import Borrower
from app.db.repositories import list_borrowers, list_scenarios
from app.db.session import get_db
from app.schemas.common import BorrowerOut, PaginatedResponse, ScenarioOut

router = APIRouter(tags=["Foundation"])


@router.get("/borrowers")
def get_borrowers(
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    persona: str | None = None,
    language: str | None = Query(default=None, pattern="^(hinglish|hindi|english)$"),
    difficulty: str | None = Query(default=None, pattern="^(easy|medium|hard)$"),
    include_hidden: bool = Query(
        default=False,
        description=(
            "Sensitive labels (persona, expected_outcome, dummy_birth_year) are redacted "
            "by default; pass include_hidden=true only for authorized evaluation/admin views."
        ),
    ),
    redact_hidden: bool = Query(
        default=False,
        description="Deprecated alias; redaction is now enforced by default.",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    is_admin: bool = Depends(require_admin_access),
    db: Session = Depends(get_db),
) -> dict:
    items, total = list_borrowers(
        db,
        dataset_split=dataset_split,
        persona=persona,
        language=language,
        difficulty=difficulty,
        limit=limit,
        offset=offset,
    )
    should_redact = redact_hidden or (not include_hidden) or (not is_admin)
    out_items = []
    for item in items:
        dto = BorrowerOut.model_validate(item).model_dump(mode="json")
        if should_redact:
            dto["persona"] = "hidden"
            dto["expected_outcome"] = "hidden"
            dto["acceptable_outcomes"] = []
            dto["dummy_birth_year"] = None
        out_items.append(dto)
    return {"items": out_items, "total": total, "limit": limit, "offset": offset}


@router.get("/borrowers/{borrower_id}")
def get_borrower(
    borrower_id: str,
    include_hidden: bool = Query(default=False),
    is_admin: bool = Depends(require_admin_access),
    db: Session = Depends(get_db),
) -> dict:
    borrower = db.get(Borrower, borrower_id)
    if not borrower:
        raise HTTPException(status_code=404, detail=f"Borrower '{borrower_id}' not found.")
    dto = BorrowerOut.model_validate(borrower).model_dump(mode="json")
    if not (include_hidden and is_admin):
        dto["persona"] = "hidden"
        dto["expected_outcome"] = "hidden"
        dto["acceptable_outcomes"] = []
        dto["dummy_birth_year"] = None
    return dto


@router.get("/scenarios", response_model=PaginatedResponse[ScenarioOut])
def get_scenarios(
    dataset_split: str | None = Query(default=None, pattern="^(dev|holdout)$"),
    persona: str | None = None,
    language: str | None = Query(default=None, pattern="^(hinglish|hindi|english)$"),
    include_holdout_details: bool = Query(
        default=False,
        description="Must be explicitly true to view holdout scenario instructions.",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    is_admin: bool = Depends(require_admin_access),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ScenarioOut]:
    items, total = list_scenarios(
        db,
        dataset_split=dataset_split,
        persona=persona,
        language=language,
        limit=limit,
        offset=offset,
    )
    result: list[ScenarioOut] = []
    for item in items:
        dto = ScenarioOut.model_validate(item)
        # Protect holdout scenario details from accidental leakage during prompt dev
        # and require admin authorization in production.
        if item.dataset_split == "holdout" and not (include_holdout_details and is_admin):
            dto.borrower_instructions = "[REDACTED — holdout scenario protected]"
            dto.expected_behavior = "[REDACTED — holdout scenario protected]"
        result.append(dto)
    return PaginatedResponse(items=result, total=total, limit=limit, offset=offset)
