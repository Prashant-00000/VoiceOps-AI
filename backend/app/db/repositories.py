"""Repository helpers for core VoiceOps AI persistence operations."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Borrower, PromptVersion, Scenario


def compute_content_hash(content: str) -> str:
    """Compute SHA-256 hash of normalized prompt text."""
    return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()


def list_borrowers(
    db: Session,
    *,
    dataset_split: str | None = None,
    persona: str | None = None,
    language: str | None = None,
    difficulty: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[Sequence[Borrower], int]:
    """Return paginated borrowers and total count matching filters."""
    stmt = select(Borrower)
    count_stmt = select(func.count(Borrower.id))
    if dataset_split:
        stmt = stmt.where(Borrower.dataset_split == dataset_split)
        count_stmt = count_stmt.where(Borrower.dataset_split == dataset_split)
    if persona:
        stmt = stmt.where(Borrower.persona == persona)
        count_stmt = count_stmt.where(Borrower.persona == persona)
    if language:
        stmt = stmt.where(Borrower.preferred_language == language)
        count_stmt = count_stmt.where(Borrower.preferred_language == language)
    if difficulty:
        stmt = stmt.where(Borrower.difficulty == difficulty)
        count_stmt = count_stmt.where(Borrower.difficulty == difficulty)

    total = db.execute(count_stmt).scalar_one()
    items = db.execute(stmt.order_by(Borrower.id).limit(limit).offset(offset)).scalars().all()
    return items, total


def list_scenarios(
    db: Session,
    *,
    dataset_split: str | None = None,
    persona: str | None = None,
    language: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[Sequence[Scenario], int]:
    """Return paginated scenarios and total count matching filters."""
    stmt = select(Scenario)
    count_stmt = select(func.count(Scenario.id))
    if dataset_split:
        stmt = stmt.where(Scenario.dataset_split == dataset_split)
        count_stmt = count_stmt.where(Scenario.dataset_split == dataset_split)
    if persona:
        stmt = stmt.where(Scenario.persona == persona)
        count_stmt = count_stmt.where(Scenario.persona == persona)
    if language:
        stmt = stmt.where(Scenario.language == language)
        count_stmt = count_stmt.where(Scenario.language == language)

    total = db.execute(count_stmt).scalar_one()
    items = db.execute(stmt.order_by(Scenario.id).limit(limit).offset(offset)).scalars().all()
    return items, total


def list_prompt_versions(db: Session, *, prompt_type: str | None = None) -> Sequence[PromptVersion]:
    """List prompt versions ordered newest first."""
    stmt = select(PromptVersion)
    if prompt_type:
        stmt = stmt.where(PromptVersion.prompt_type == prompt_type)
    return db.execute(stmt.order_by(PromptVersion.created_at.desc())).scalars().all()
