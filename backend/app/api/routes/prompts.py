"""Prompt registry CRUD, immutability checks, diffing, activation, and rollback routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import PromptVersion
from app.db.repositories import list_prompt_versions
from app.db.session import get_db
from app.experiments.prompt_registry import (
    PromptImmutabilityError,
    activate_prompt_version,
    create_prompt_version,
    diff_prompt_versions,
    is_prompt_locked,
    update_prompt_version,
)
from app.schemas.common import PromptVersionOut

router = APIRouter(prefix="/prompts", tags=["Prompt Registry"])


class PromptCreateRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=2, max_length=100)
    prompt_type: Literal["collections", "borrower", "evaluator"] = "collections"
    content: str = Field(..., min_length=10)
    change_description: str = Field(default="", max_length=1000)
    parent_version_id: str | None = None
    activate: bool = False


class PromptUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    content: str | None = Field(default=None, min_length=10)
    change_description: str | None = Field(default=None, max_length=1000)


@router.get("/diff")
def get_prompt_diff(
    base: str = Query(..., description="Base prompt version ID"),
    target: str = Query(..., description="Target prompt version ID"),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return diff_prompt_versions(db, base, target)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=list[PromptVersionOut])
def get_prompts(
    prompt_type: str | None = Query(default=None, pattern="^(collections|borrower|evaluator)$"),
    db: Session = Depends(get_db),
) -> list[PromptVersionOut]:
    items = list_prompt_versions(db, prompt_type=prompt_type)
    return [PromptVersionOut.model_validate(item) for item in items]


@router.get("/{prompt_id}")
def get_prompt(prompt_id: str, db: Session = Depends(get_db)) -> dict:
    prompt = db.get(PromptVersion, prompt_id)
    if prompt is None:
        raise HTTPException(status_code=404, detail=f"Prompt version '{prompt_id}' not found.")
    data = PromptVersionOut.model_validate(prompt).model_dump(mode="json")
    data["locked"] = is_prompt_locked(db, prompt_id)
    return data


@router.post("", response_model=PromptVersionOut, status_code=201)
def create_prompt(payload: PromptCreateRequest, db: Session = Depends(get_db)) -> PromptVersionOut:
    try:
        p = create_prompt_version(
            db,
            prompt_id=payload.id,
            name=payload.name,
            content=payload.content,
            prompt_type=payload.prompt_type,
            change_description=payload.change_description,
            parent_version_id=payload.parent_version_id,
            activate=payload.activate,
        )
        return PromptVersionOut.model_validate(p)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{prompt_id}", response_model=PromptVersionOut)
def edit_prompt(
    prompt_id: str, payload: PromptUpdateRequest, db: Session = Depends(get_db)
) -> PromptVersionOut:
    try:
        p = update_prompt_version(
            db,
            prompt_id=prompt_id,
            name=payload.name,
            content=payload.content,
            change_description=payload.change_description,
        )
        return PromptVersionOut.model_validate(p)
    except PromptImmutabilityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{prompt_id}/activate", response_model=PromptVersionOut)
def activate_prompt(prompt_id: str, db: Session = Depends(get_db)) -> PromptVersionOut:
    try:
        p = activate_prompt_version(db, prompt_id)
        return PromptVersionOut.model_validate(p)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{prompt_id}/rollback", response_model=PromptVersionOut)
def rollback_prompt(prompt_id: str, db: Session = Depends(get_db)) -> PromptVersionOut:
    try:
        p = activate_prompt_version(db, prompt_id)
        return PromptVersionOut.model_validate(p)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
